"""Analysis: export JSONL from SQLite (read-only), reconcile ledgers vs workflow events, summarise.

Re-running analysis is idempotent: databases are opened read-only and all outputs are derived
deterministically from their contents (no wall-clock "generated at" fields in summary/report).
"""
from __future__ import annotations

import json
from collections import OrderedDict
from pathlib import Path

from . import COST_BASIS, EXECUTION_MODE, TIME_UNIT, config
from .storage import SERVICE_DB, WORKFLOW_DB, connect_ro

METRICS = ["workflow_runs", "model_calls", "tool_status_checks", "order_submit_attempts", "actual_orders",
           "successful_tasks", "business_completed_at", "task_confirmed_at", "final_task_state",
           "crashed_runs", "skipped_terminal_runs"]


def _rows(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _jsonl(path: Path, rows) -> str:
    text = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)
    path.write_text(text, encoding="utf-8")
    return text


def evaluate_success(*, task, requests, task_input, deadline, horizon) -> dict:
    """The single success rule used for BOTH variants (HANDOFF §4).

    1. order service completed the expected order (by the analysis horizon)
    2. exactly one order exists for the business operation
    3. sku/quantity match the input
    4. workflow reached an explicit CONFIRMED status with a confirmation, at or before the deadline
    """
    req = requests[0] if len(requests) == 1 else None
    checks = OrderedDict()
    checks["order_completed"] = bool(req and req["final_outcome"] == "COMPLETED"
                                     and req["scheduled_completion_at"] <= horizon)
    checks["exactly_one_order"] = len(requests) == 1
    checks["params_match_input"] = bool(req and json.loads(req["request_parameters"]) == task_input)
    checks["workflow_confirmed_by_deadline"] = bool(
        task and task["workflow_status"] == "CONFIRMED" and task["task_confirmed_at"] is not None
        and task["task_confirmed_at"] <= deadline and task["confirmation_json"])
    return {"success": all(checks.values()), "checks": checks}


def _final_task_state(task, business_completed_at):
    if task is None:
        return "NO_TASK"
    if task["workflow_status"] in ("CONFIRMED", "FAILED"):
        return task["workflow_status"]
    if business_completed_at is not None:
        return "AWAITING_CONFIRMATION"
    return "IN_PROGRESS:" + task["workflow_status"]


def _timeline(events, ledger_by_run, tools_by_run):
    runs = OrderedDict()
    for e in events:
        runs.setdefault(e["run_id"], []).append(e)
    timeline = []
    for run_id, evs in runs.items():
        d0 = json.loads(evs[0]["details_json"])
        steps, model_ids, obs_status, submitted, result, wall_ms, end_status = [], [], None, False, None, None, None
        model_reasons = []
        for e in evs:
            t = e["event_type"]
            det = json.loads(e["details_json"])
            if t == "model_call_started":
                model_reasons.append(det.get("reason"))
            elif t == "model_call_completed":
                steps.append("model")
                model_ids.append(e["model_call_id"])
            elif t == "tool_status_observed":
                obs_status = e["status"]
                steps.append(f"query({e['status']})")
            elif t == "order_submit_requested":
                steps.append("submit")
            elif t == "order_submit_accepted":
                submitted = True
                steps[-1] = "submit(ACCEPTED)"
            elif t == "workflow_waiting":
                if steps and steps[-1] != "wait":
                    steps.append("wait" if e["status"] == "WAITING" else "wait(UNKNOWN)")
            elif t == "task_confirmed":
                steps.append("confirm")
            elif t == "task_failed":
                steps.append(f"fail({det.get('reason')})")
            elif t == "run_finished":
                result = det.get("result")
                wall_ms = det.get("wall_elapsed_ms")
                end_status = e["status"]
        ledger_calls = ledger_by_run.get(run_id, [])
        tool_calls = tools_by_run.get(run_id, [])
        crashed = result is None
        if crashed:
            # Show what the external ledgers say happened after the local log stopped.
            for m in ledger_calls:
                if m["model_call_id"] not in model_ids:
                    steps.append("model[ledger-only]")
            for tc in tool_calls:
                if tc["tool_name"] == "submit_order" and "submit" in steps and not submitted:
                    steps[steps.index("submit")] = f"submit({tc['outcome']} at service; response lost)"
            steps.append("CRASH")
        if result == "skipped_terminal":
            steps.append("skip(terminal)")
        timeline.append({
            "run_id": run_id,
            "virtual_time": evs[0]["virtual_time"],
            "pid": d0.get("pid"),
            "trigger_reason": d0.get("trigger_reason"),
            "workflow_status_before": d0.get("workflow_status_before"),
            "actions": " -> ".join(steps),
            "model_called": len(ledger_calls) > 0,
            "model_call_ids": [m["model_call_id"] for m in ledger_calls],
            "model_call_reasons": model_reasons,
            "tool_status_checks": sum(1 for t in tool_calls if t["tool_name"] == "query_order_status"),
            "tool_status_observed": obs_status,
            "order_submit_attempts": sum(1 for t in tool_calls if t["tool_name"] == "submit_order"),
            "result": result if not crashed else "CRASHED (no run_finished)",
            "workflow_status_after": end_status,
            "run_wall_elapsed_ms": wall_ms,
        })
    return timeline


def _reconcile(events, ledger, tools, crashed_run_ids):
    started = {e["model_call_id"] for e in events if e["event_type"] == "model_call_started"}
    completed = {e["model_call_id"] for e in events if e["event_type"] == "model_call_completed"}
    ledger_ids = {m["model_call_id"] for m in ledger}
    ledger_run = {m["model_call_id"]: m["run_id"] for m in ledger}
    ledger_only = sorted(ledger_ids - completed)
    events_only = sorted(completed - ledger_ids)
    started_no_ledger = sorted(started - ledger_ids)
    explained = [m for m in ledger_only if ledger_run[m] in crashed_run_ids and m in started]
    unexplained = [m for m in ledger_only if m not in explained]

    def per_run(rows, key):
        out = {}
        for r in rows:
            out[r[key]] = out.get(r[key], 0) + 1
        return out

    ev_q = per_run([e for e in events if e["event_type"] == "tool_status_requested"], "run_id")
    led_q = per_run([t for t in tools if t["tool_name"] == "query_order_status"], "run_id")
    ev_s = per_run([e for e in events if e["event_type"] == "order_submit_requested"], "run_id")
    led_s = per_run([t for t in tools if t["tool_name"] == "submit_order"], "run_id")
    tool_mismatch = []
    for rid in sorted(set(ev_q) | set(led_q) | set(ev_s) | set(led_s)):
        a = (ev_q.get(rid, 0), led_q.get(rid, 0), ev_s.get(rid, 0), led_s.get(rid, 0))
        if a[0] != a[1] or a[2] != a[3]:
            tool_mismatch.append({"run_id": rid, "events_status_requested": a[0], "ledger_status_queries": a[1],
                                  "events_submit_requested": a[2], "ledger_submits": a[3]})
    ok = not unexplained and not events_only and not started_no_ledger and not tool_mismatch
    return {
        "status": "reconciled" if ok else "DISCREPANCY",
        "model_calls_in_ledger": len(ledger_ids),
        "model_call_started_events": len(started),
        "model_call_completed_events": len(completed),
        "ledger_calls_without_completed_event": ledger_only,
        "ledger_calls_without_completed_event_explained_by_crash": explained,
        "ledger_calls_without_completed_event_unexplained": unexplained,
        "completed_events_without_ledger_row": events_only,
        "started_events_without_ledger_row": started_no_ledger,
        "tool_call_count_mismatches": tool_mismatch,
        "crashed_runs": sorted(crashed_run_ids),
    }


def analyze_variant(vdir: Path, sc: dict, variant: str) -> dict:
    wf = connect_ro(vdir / WORKFLOW_DB)
    svc = connect_ro(vdir / SERVICE_DB)
    try:
        events = _rows(wf, "SELECT * FROM events ORDER BY seq")
        tasks = _rows(wf, "SELECT * FROM tasks ORDER BY task_id")
        meta = {r["key"]: r["value"] for r in _rows(wf, "SELECT key, value FROM meta")}
        ledger = _rows(svc, "SELECT * FROM model_call_ledger ORDER BY seq")
        tools = _rows(svc, "SELECT * FROM tool_call_ledger ORDER BY seq")
        requests = _rows(svc, "SELECT * FROM service_requests ORDER BY operation_key")
    finally:
        wf.close()
        svc.close()

    _jsonl(vdir / "events.jsonl", events)
    _jsonl(vdir / "model_calls.jsonl", ledger)
    _jsonl(vdir / "tool_calls.jsonl", tools)
    _jsonl(vdir / "service_requests.jsonl", requests)

    task_id = sc["task"]["task_id"]
    op_key = sc["task"]["operation_key"]
    task = next((t for t in tasks if t["task_id"] == task_id), None)
    reqs = [r for r in requests if r["operation_key"] == op_key]
    horizon = max(sc["trigger_times"])
    business_completed_at = None
    if len(reqs) == 1 and reqs[0]["final_outcome"] == "COMPLETED" and reqs[0]["scheduled_completion_at"] <= horizon:
        business_completed_at = reqs[0]["scheduled_completion_at"]

    run_ids = list(OrderedDict.fromkeys(e["run_id"] for e in events))
    finished = {e["run_id"]: json.loads(e["details_json"]) for e in events if e["event_type"] == "run_finished"}
    crashed = {r for r in run_ids if r not in finished}
    skipped = sum(1 for d in finished.values() if d.get("result") == "skipped_terminal")
    pids = [json.loads(e["details_json"]).get("pid") for e in events if e["event_type"] == "run_started"]

    succ = evaluate_success(task=task, requests=reqs, task_input=config.task_input(sc),
                            deadline=sc["deadline"], horizon=horizon)
    successful = 1 if succ["success"] else 0
    model_calls = len(ledger)
    measured = OrderedDict([
        ("workflow_runs", len(run_ids)),
        ("model_calls", model_calls),
        ("tool_status_checks", sum(1 for t in tools if t["tool_name"] == "query_order_status")),
        ("order_submit_attempts", sum(1 for t in tools if t["tool_name"] == "submit_order")),
        ("actual_orders", len(requests)),
        ("successful_tasks", successful),
        ("business_completed_at", business_completed_at),
        ("task_confirmed_at", task["task_confirmed_at"] if task else None),
        ("final_task_state", _final_task_state(task, business_completed_at)),
        ("crashed_runs", len(crashed)),
        ("skipped_terminal_runs", skipped),
    ])
    awaiting = None
    if business_completed_at is not None:
        end = measured["task_confirmed_at"] if measured["task_confirmed_at"] is not None else horizon
        awaiting = {"state": "AWAITING_CONFIRMATION", "from": business_completed_at, "to": end,
                    "minutes": end - business_completed_at,
                    "closed_by_confirmation": measured["task_confirmed_at"] is not None}

    ledger_by_run, tools_by_run = {}, {}
    for m in ledger:
        ledger_by_run.setdefault(m["run_id"], []).append(m)
    for t in tools:
        tools_by_run.setdefault(t["run_id"], []).append(t)

    expected = sc.get("expected", {}).get(variant, {})
    comparison = OrderedDict()
    for k in METRICS:
        if k in expected:
            comparison[k] = {"expected": expected[k], "measured": measured[k], "match": expected[k] == measured[k]}

    return {
        "variant": variant,
        "state_dir": str(vdir),
        "state_meta": meta,
        "measured": measured,
        "derived": {
            "model_calls_per_successful_task": (model_calls / successful) if successful else None,
            "awaiting_confirmation_window": awaiting,
        },
        "success_evaluation": succ,
        "cost": {"execution_mode": EXECUTION_MODE, "cost_basis": COST_BASIS, "actual_cost": None,
                 "ledger_cost_basis_values": sorted({m["cost_basis"] for m in ledger}),
                 "ledger_actual_cost_all_null": all(m["actual_cost"] is None for m in ledger)},
        "process_evidence": {"run_pids": pids, "distinct_pids": len(set(pids)),
                             "distinct_run_ids": len(run_ids)},
        "reconciliation": _reconcile(events, ledger, tools, crashed),
        "expected_vs_measured": comparison,
        "all_expected_match": all(c["match"] for c in comparison.values()) if comparison else None,
        "timeline": _timeline(events, ledger_by_run, tools_by_run),
        "row_counts": {"events": len(events), "model_call_ledger": len(ledger), "tool_call_ledger": len(tools),
                       "service_requests": len(requests)},
    }


def analyze(input_dir) -> dict:
    input_dir = Path(input_dir)
    manifest_path = input_dir / "manifest.json"
    if not manifest_path.exists():
        raise config.ConfigError(f"not a results directory (no manifest.json): {input_dir}")
    manifest = json.loads(manifest_path.read_text())
    sc = config.load_scenario(input_dir / "scenario.json")
    if sc["_sha256"] != manifest["scenario_sha256"]:
        raise config.ConfigError("scenario.json hash differs from manifest; results dir was modified")

    variants = OrderedDict((v, analyze_variant(input_dir / v, sc, v)) for v in config.VARIANTS)
    a, b = variants["A"]["measured"], variants["B"]["measured"]
    reduction = None
    if a["model_calls"]:
        reduction = round((a["model_calls"] - b["model_calls"]) / a["model_calls"], 6)

    harness_pid = manifest.get("harness_pid")
    all_pids = [p for v in variants.values() for p in v["process_evidence"]["run_pids"]]
    tick_count = len(manifest.get("ticks", []))
    checks = OrderedDict()
    checks["separate_state_dbs_per_variant"] = (
        (input_dir / "A" / WORKFLOW_DB).resolve() != (input_dir / "B" / WORKFLOW_DB).resolve()
        and all((input_dir / v / f).exists() for v in "AB" for f in (WORKFLOW_DB, SERVICE_DB)))
    checks["same_scenario_hash_both_variants"] = (
        variants["A"]["state_meta"].get("scenario_sha256") == variants["B"]["state_meta"].get("scenario_sha256")
        == manifest["scenario_sha256"])
    checks["every_tick_new_process"] = (
        len(all_pids) == tick_count and len(set(all_pids)) == len(all_pids) and harness_pid not in all_pids)
    checks["ledger_reconciles_with_events"] = all(v["reconciliation"]["status"] == "reconciled"
                                                  for v in variants.values())
    checks["one_actual_order_each_variant"] = all(v["measured"]["actual_orders"] == 1 for v in variants.values())
    checks["expected_values_match"] = all(v["all_expected_match"] is not False for v in variants.values())
    checks["mock_unpriced_null_cost"] = all(
        v["cost"]["ledger_actual_cost_all_null"] and v["cost"]["ledger_cost_basis_values"] in ([], ["unpriced"])
        for v in variants.values())

    summary = OrderedDict([
        ("experiment_id", manifest["experiment_id"]),
        ("scenario_id", sc["scenario_id"]),
        ("scenario_description", sc.get("description")),
        ("labels", {"execution_mode": EXECUTION_MODE, "cost_basis": COST_BASIS, "actual_cost": None,
                    "time_unit": TIME_UNIT, "result_kind": "simulation (mock model, simulated service)",
                    "expected_values_source": sc.get("expected_source")}),
        ("config", {
            "python_version": manifest["python_version"], "sqlite_version": manifest.get("sqlite_version"),
            "git": manifest["git"], "source_sha256": manifest["source_sha256"],
            "scenario_sha256": manifest["scenario_sha256"], "trigger_times": sc["trigger_times"],
            "deadline": sc["deadline"], "completion_delay_minutes": sc["service"]["completion_delay_minutes"],
            "final_outcome": sc["service"].get("final_outcome", "COMPLETED"),
            "faults": sc.get("faults", {}), "task": sc["task"], "case_id": sc["case_id"],
            "tick_order": manifest.get("tick_order"), "harness_status": manifest.get("status")}),
        ("variants", variants),
        ("comparison", {"model_calls_A": a["model_calls"], "model_calls_B": b["model_calls"],
                        "model_call_reduction_B_vs_A": reduction,
                        "note": "Ratio holds only for this constructed scenario (fixed pending time and trigger "
                                "interval). Mock calls; no tokens, latency, or price measured."}),
        ("auto_checks", checks),
        ("ticks", [{k: t[k] for k in ("variant", "at", "exit_code", "expected_exit_code", "simulated_crash")}
                   for t in manifest.get("ticks", [])]),
    ])
    text = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    (input_dir / "summary.json").write_text(text, encoding="utf-8")
    (input_dir / "report.md").write_text(render_report(summary, manifest), encoding="utf-8")
    return summary


def _fmt(v):
    return "null" if v is None else str(v)


def render_report(s: dict, manifest: dict) -> str:
    c = s["config"]
    L = []
    L.append(f"# Experiment report: `{s['experiment_id']}` ({s['scenario_id']})\n")
    L.append("> **Simulation only.** execution_mode=`mock`, cost_basis=`unpriced`, actual_cost=`null`. "
             "All times are **virtual minutes**; wall-clock timings are code runtime only.\n")
    if s.get("scenario_description"):
        L.append(f"Scenario: {s['scenario_description']}\n")
    L.append("## 1. Configuration\n")
    L.append(f"- Python {c['python_version']}, SQLite {c['sqlite_version']}")
    L.append(f"- git commit `{c['git'].get('commit')}` (src/scenarios dirty at run time: "
             f"{c['git'].get('src_or_scenarios_dirty')}); source sha256 `{c['source_sha256'][:16]}…`")
    L.append(f"- scenario sha256 `{c['scenario_sha256'][:16]}…` (copy in `scenario.json`)")
    L.append(f"- task `{c['task']['task_id']}` operation_key `{c['task']['operation_key']}` "
             f"input {c['task']['quantity']} x {c['task']['sku']}")
    L.append(f"- triggers t={c['trigger_times']}, deadline t={c['deadline']}, order completes "
             f"{c['completion_delay_minutes']} min after first accepted submit, final outcome {c['final_outcome']}")
    L.append(f"- faults: `{json.dumps(c['faults'])}`")
    L.append(f"- harness: {c['tick_order']}; harness status `{c['harness_status']}`")
    L.append(f"- expected values source: {s['labels'].get('expected_values_source')}\n")

    L.append("## 2. Measured results (A vs B)\n")
    L.append("| metric | A expected | A measured | B expected | B measured |")
    L.append("|---|---:|---:|---:|---:|")
    va, vb = s["variants"]["A"], s["variants"]["B"]
    for k in METRICS:
        ea = va["expected_vs_measured"].get(k, {}).get("expected", "—")
        eb = vb["expected_vs_measured"].get(k, {}).get("expected", "—")
        ma, mb = va["measured"][k], vb["measured"][k]
        fa = "" if k not in va["expected_vs_measured"] or va["expected_vs_measured"][k]["match"] else " ❌"
        fb = "" if k not in vb["expected_vs_measured"] or vb["expected_vs_measured"][k]["match"] else " ❌"
        L.append(f"| {k} | {_fmt(ea)} | {_fmt(ma)}{fa} | {_fmt(eb)} | {_fmt(mb)}{fb} |")
    L.append(f"| model_calls_per_successful_task | | {_fmt(va['derived']['model_calls_per_successful_task'])} | "
             f"| {_fmt(vb['derived']['model_calls_per_successful_task'])} |")
    cmp_ = s["comparison"]
    L.append(f"\nModel-call reduction B vs A: **{_fmt(cmp_['model_call_reduction_B_vs_A'])}** "
             f"({cmp_['model_calls_A']} → {cmp_['model_calls_B']}). {cmp_['note']}\n")
    for v in (va, vb):
        w = v["derived"]["awaiting_confirmation_window"]
        if w:
            L.append(f"- {v['variant']}: AWAITING_CONFIRMATION from t={w['from']} to t={w['to']} "
                     f"({w['minutes']} virtual min; closed by confirmation: {w['closed_by_confirmation']})")
    L.append("")

    L.append("## 3. Execution timelines\n")
    for v in (va, vb):
        L.append(f"### Variant {v['variant']}\n")
        L.append("| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | "
                 "result | status after |")
        L.append("|---:|---|---:|---|---|---|---|---|---:|---|---|")
        for r in v["timeline"]:
            mc = ", ".join(r["model_call_ids"]) if r["model_called"] else "no"
            L.append(f"| {r['virtual_time']} | `{r['run_id']}` | {r['pid']} | {r['trigger_reason']} | "
                     f"{r['workflow_status_before']} | {r['actions']} | {mc} | {_fmt(r['tool_status_observed'])} | "
                     f"{r['order_submit_attempts']} | {r['result']} | {_fmt(r['workflow_status_after'])} |")
        reasons = [(r["virtual_time"], x) for r in v["timeline"] for x in r["model_call_reasons"]]
        if reasons:
            L.append("\nWhy the model was called:")
            for t, x in reasons:
                L.append(f"- t={t}: {x}")
        L.append("")

    L.append("## 4. Reconciliation and checks\n")
    for v in (va, vb):
        r = v["reconciliation"]
        L.append(f"- {v['variant']}: **{r['status']}** — ledger model calls {r['model_calls_in_ledger']}, "
                 f"model_call_completed events {r['model_call_completed_events']}, ledger-only "
                 f"{len(r['ledger_calls_without_completed_event'])} (explained by crash: "
                 f"{len(r['ledger_calls_without_completed_event_explained_by_crash'])}), tool-count mismatches "
                 f"{len(r['tool_call_count_mismatches'])}, crashed runs {len(r['crashed_runs'])}")
    L.append("")
    for k, ok in s["auto_checks"].items():
        L.append(f"- [{'x' if ok else ' '}] {k}")
    L.append("")
    L.append("## 5. Deviations from expected\n")
    devs = [(v["variant"], k, c2) for v in (va, vb) for k, c2 in v["expected_vs_measured"].items() if not c2["match"]]
    if devs:
        for vv, k, c2 in devs:
            L.append(f"- {vv}.{k}: expected {c2['expected']}, measured {c2['measured']} — see PROGRESS.md / "
                     f"DECISIONS.md for investigation")
    else:
        L.append("- None: every expected metric matched the measured value.")
    L.append("")
    L.append("## 6. Conclusion boundary\n")
    L.append("- Supports (in this constructed, serial, mock scenario only): call-count differences between "
             "orderings, single-order outcome, confirmation time, cross-process state reuse via SQLite.")
    L.append("- Fixed by hand: trigger interval, completion delay, deadline, fault times, mock planner output.")
    L.append("- Not measured: tokens, price, latency of real models, output variance, SDK retries, concurrency/"
             "races, multi-operation tasks, production pending-time distributions. No P95 from n=1.")
    L.append("")
    return "\n".join(L)
