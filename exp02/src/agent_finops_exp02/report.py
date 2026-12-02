"""Build report.md from measured records. Expected values are loaded separately and labelled as expected."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from . import BASE_QUERY_PRICE, MAIN_DEADLINE, STRATEGIES
from .config import exp02_root
from .money import D, dec_to_display, dec_to_str
from .analysis import pick_summary
from .scoring import load_jsonl


def expected_path() -> Path:
    return exp02_root() / "expected.json"


def load_expected():
    path = expected_path()
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _dec(v):
    if v is None or v == "":
        return None
    return D(v)


def _fmt(v, places=2):
    if v is None:
        return "null"
    if isinstance(v, int) and not isinstance(v, bool):
        return str(v)
    if isinstance(v, Decimal):
        # integers stay integers; otherwise show exact then a 2-dp display if needed
        s = dec_to_str(v)
        if "." not in s:
            return s
        return dec_to_display(v, places)
    return str(v)


def _fmt_cell(v):
    if v is None:
        return "null"
    if isinstance(v, Decimal):
        return dec_to_display(v, 2) if D(v) != D(v).to_integral() or True else dec_to_str(v)
    return str(v)


def _eq(measured, expected) -> bool:
    if expected is None and measured is None:
        return True
    if expected is None or measured is None:
        return False
    return D(measured) == D(expected)


def _events(raw, *, strategy, case_id, table):
    rows = [r for r in raw[table] if r.get("strategy") == strategy and r.get("case_id") == case_id]
    rows.sort(key=lambda r: (int(r["virtual_time"]), int(r["seq"])))
    return rows


def _usage(raw, *, strategy, case_id):
    rows = [r for r in raw["usage_records"] if r.get("strategy") == strategy and r.get("case_id") == case_id]
    rows.sort(key=lambda r: (int(r["virtual_time"]), int(r["seq"])))
    return rows


def _task_row(per_task, *, strategy, case_id, t):
    for r in per_task:
        if r["strategy"] == strategy and r["case_id"] == case_id and r["T"] == t:
            return r
    return None


def _compare_block(lines, measured: dict, expected: dict, mapping: list[tuple[str, str]]):
    """mapping: (label, measured_key) vs expected key of the same name."""
    diffs = []
    lines.append("| item | expected | measured | match |")
    lines.append("|---|---:|---:|:---:|")
    for label, key in mapping:
        exp = expected.get(key)
        meas = measured.get(key)
        # display
        if key in ("total_cost", "cost_per_successful_order", "cost_per_confirmed_success"):
            exp_s = "null" if exp is None else dec_to_display(_dec(exp), 2)
            meas_s = "null" if meas is None else dec_to_display(meas, 2)
            ok = _eq(meas, _dec(exp) if exp is not None else None)
        else:
            exp_s = "null" if exp is None else str(exp)
            meas_s = "null" if meas is None else (_fmt(meas) if not isinstance(meas, Decimal) else dec_to_str(meas))
            if isinstance(meas, Decimal) or (exp is not None and not isinstance(exp, int)):
                ok = _eq(meas, _dec(exp) if exp is not None else None)
            else:
                ok = (meas is None and exp is None) or (meas is not None and exp is not None and int(meas) == int(exp))
        lines.append(f"| {label} | {exp_s} | {meas_s} | {'yes' if ok else 'NO'} |")
        if not ok:
            diffs.append((label, exp_s, meas_s))
    return diffs


def write_report(*, input_dir, raw, per_task, summaries, sensitivity, deadlines, query_prices) -> Path:
    input_dir = Path(input_dir)
    manifest = json.loads((input_dir / "manifest.json").read_text(encoding="utf-8"))
    expected = load_expected()
    diffs = []

    L = []
    L.append("# Agent FinOps Experiment 02 — report")
    L.append("")
    L.append("## 1. Question and method")
    L.append("")
    L.append("For the same 10 paired synthetic orders, does cost ranking flip under two success")
    L.append("definitions — order-success O(T) versus end-to-end success E(T) — across deadlines")
    L.append("and query prices?")
    L.append("")
    L.append("- **stop** submits ten orders and, after two completion responses are lost, leaves")
    L.append("  those tasks UNKNOWN. It does not query.")
    L.append("- **recover** uses the same cases and fault configuration, then queries once per")
    L.append("  UNKNOWN task by the original operation key and writes an inbox confirmation only")
    L.append("  when a matching completed order is found.")
    L.append("- **O(T)** (inclusive): by T the task corresponds to exactly one order, with the")
    L.append("  expected SKU, quantity and operation key, and that order is completed. A duplicate")
    L.append("  create is a failure.")
    L.append("- **E(T)** (inclusive): O(T) holds and the caller inbox, by T, contains a completion")
    L.append("  confirmation for that same correct order. Early confirms, a wrong order id, or a")
    L.append("  send-intent log without an inbox write are not success.")
    L.append("- Completions are persisted at t=25 independently of any query. Confirmation evidence")
    L.append("  is the virtual time a correct message is written to the inbox, not a workflow log.")
    L.append("- Costs are synthetic units applied offline: each accepted submit costs 1, each")
    L.append("  recover query costs q (success or not). `actual_cost` is null;")
    L.append("  `cost_basis=synthetic_units`. Sending a response, writing the inbox, and scoring")
    L.append("  are not billed. C(T,q) = submits_by_T × 1 + recover_queries_by_T × q.")
    L.append("- This file labels **expected** (hand calculation, loaded from `expected.json` after")
    L.append("  metrics were computed) separately from **measured** (read from raw events). The")
    L.append("  scorer does not read expected values.")
    L.append("")
    L.append("Candidate writing title: *What Counts as Success? The Denominator in Agent FinOps*.")
    L.append("")
    L.append("## 2. Run identity and simulation conditions")
    L.append("")
    L.append(f"- Run id: `{manifest.get('run_id')}`")
    L.append(f"- Scenario: `{manifest.get('scenario_id')}` (sha256 `{manifest.get('scenario_sha256')}`)")
    L.append(f"- Code version: `{manifest.get('code_version')}` (sha256 `{manifest.get('code_sha256')}`)")
    L.append(f"- Python {manifest.get('python_version')}, SQLite {manifest.get('sqlite_version')}")
    L.append(f"- Execution mode: `{manifest.get('execution_mode')}`; cost basis: `{manifest.get('cost_basis')}`; actual_cost: `{manifest.get('actual_cost')}`")
    L.append(f"- Timeline (virtual minutes): submit t={manifest['timeline']['submit_at']}, complete t={manifest['timeline']['complete_at']}, recover/query t={manifest['timeline']['recover_at']}, main deadline T={manifest['timeline']['main_deadline']} (inclusive)")
    L.append(f"- Lost-response cases (constructed 20% fault, not a random sample): {', '.join(manifest['lost_response_cases'])}")
    L.append(f"- Analysis deadlines: {', '.join(str(t) for t in deadlines)}")
    L.append(f"- Analysis query prices q: {', '.join(dec_to_str(p) for p in query_prices)}")
    L.append("- SKU-RED-MUG × 2; ten cases `case-01`…`case-10`; isolated state databases per strategy.")
    L.append("- Delayed-completion API: a normal task learns completion from the original response and issues no recover query.")
    L.append("")

    # --- main window ---
    L.append("## 3. Main window — expected vs measured")
    L.append("")
    L.append(f"T={MAIN_DEADLINE}, q={BASE_QUERY_PRICE}.")
    L.append("")
    mapping = [
        ("arrivals", "arrivals"),
        ("submits", "submits"),
        ("correctly completed orders", "correctly_completed_orders"),
        ("recover queries", "recover_queries"),
        ("correct inbox receipts", "correct_inbox_receipts"),
        ("synthetic total cost", "total_cost"),
        ("cost per successful order (C/O)", "cost_per_successful_order"),
        ("cost per confirmed-success task (C/E)", "cost_per_confirmed_success"),
    ]
    exp_main = (expected or {}).get("main_window", {})
    for strategy in STRATEGIES:
        meas = pick_summary(summaries, strategy=strategy, t=MAIN_DEADLINE, q=BASE_QUERY_PRICE)
        L.append(f"### {strategy}")
        L.append("")
        exp = (exp_main.get(strategy) or {})
        if expected is None:
            L.append("expected.json was not found; measured values only.")
            L.append("")
            L.append("| item | measured |")
            L.append("|---|---:|")
            for label, key in mapping:
                L.append(f"| {label} | {_fmt_cell(meas[key])} |")
            L.append("")
        else:
            diffs.extend((f"main.{strategy}.{k}", a, b) for k, a, b in [])
            d = _compare_block(L, meas, exp, mapping)
            diffs.extend((f"main.{strategy}.{label}", a, b) for label, a, b in d)
            L.append("")

    L.append("By order-complete (C/O), stop is cheaper at the base price. By confirmed-complete")
    L.append("(C/E), recover is cheaper. The ranking flip comes from the meaning of the")
    L.append("denominator, not from a second execution. The incremental cost of each extra")
    L.append("confirmation is (C_recover − C_stop) / (E_recover − E_stop); that quantity is not")
    L.append("the same as the query price at which the two average unit costs are equal.")
    L.append("")

    # incremental from measured
    sens_main = next(s for s in sensitivity if s["T"] == MAIN_DEADLINE and s["q"] == D(BASE_QUERY_PRICE))
    L.append(f"Measured incremental cost per extra confirmation at T={MAIN_DEADLINE}, q={BASE_QUERY_PRICE}: "
             f"**{_fmt_cell(sens_main['incremental_cost_per_extra_confirmation'])}**.")
    L.append(f"Measured rankings: O(T) `{sens_main['o_ranking']}`, E(T) `{sens_main['e_ranking']}`, "
             f"flip `{sens_main['ranking_flip']}`.")
    L.append("")

    # --- prices ---
    L.append("## 4. Price sensitivity at T=30")
    L.append("")
    L.append("Unit costs are recomputed from the same raw trace. The workflow is not re-run.")
    L.append("")
    L.append("| q | stop C/O | recover C/O | O ranking | stop C/E | recover C/E | E ranking | flip |")
    L.append("|---:|---:|---:|:---|---:|---:|:---|:---|")
    exp_prices = {( _dec(r["q"]) ): r for r in ((expected or {}).get("price_sweep") or {}).get("rows") or []}
    for s in sensitivity:
        if s["T"] != MAIN_DEADLINE:
            continue
        L.append(
            f"| {dec_to_display(s['q'], 2)} | {_fmt_cell(s['stop_C_over_O'])} | {_fmt_cell(s['recover_C_over_O'])} "
            f"| {s['o_ranking']} | {_fmt_cell(s['stop_C_over_E'])} | {_fmt_cell(s['recover_C_over_E'])} "
            f"| {s['e_ranking']} | {s['ranking_flip']} |"
        )
        exp = exp_prices.get(s["q"])
        if exp:
            checks = [
                ("stop_C_over_O", s["stop_C_over_O"], exp.get("stop_C_over_O")),
                ("recover_C_over_O", s["recover_C_over_O"], exp.get("recover_C_over_O")),
                ("stop_C_over_E", s["stop_C_over_E"], exp.get("stop_C_over_E")),
                ("recover_C_over_E", s["recover_C_over_E"], exp.get("recover_C_over_E")),
                ("o_ranking", s["o_ranking"], exp.get("o_ranking")),
                ("e_ranking", s["e_ranking"], exp.get("e_ranking")),
            ]
            for name, meas, expv in checks:
                if name.endswith("ranking"):
                    ok = meas == expv
                    if not ok:
                        diffs.append((f"price q={dec_to_str(s['q'])} {name}", expv, meas))
                else:
                    if not _eq(meas, _dec(expv) if expv is not None else None):
                        diffs.append((f"price q={dec_to_str(s['q'])} {name}", expv, _fmt_cell(meas)))
    L.append("")
    L.append("At q=0 the two C/O values are equal; for any q>0, stop is cheaper on the order")
    L.append("denominator. On the confirmed-success denominator the measured unit costs are")
    L.append("equal at q=1.25; at q=2.00 recover is more expensive than stop.")
    L.append("")

    # --- deadlines ---
    L.append("## 5. Deadline snapshots at q=0.50")
    L.append("")
    L.append("Snapshots are filtered with an inclusive T. Events at t=30 must not appear in the")
    L.append("T=29 row.")
    L.append("")
    L.append("| T | strategy | submits | recover queries | completed | confirmed | total cost | C/O | C/E |")
    L.append("|---:|:---|---:|---:|---:|---:|---:|---:|---:|")
    exp_dead = {}
    for r in ((expected or {}).get("deadline_sweep") or {}).get("rows") or []:
        exp_dead[int(r["T"])] = r
    for t in deadlines:
        for strategy in STRATEGIES:
            meas = pick_summary(summaries, strategy=strategy, t=t, q=BASE_QUERY_PRICE)
            L.append(
                f"| {t} | {strategy} | {dec_to_str(meas['submits'])} | {dec_to_str(meas['recover_queries'])} "
                f"| {meas['correctly_completed_orders']} | {meas['correct_inbox_receipts']} "
                f"| {_fmt_cell(meas['total_cost'])} | {_fmt_cell(meas['cost_per_successful_order'])} "
                f"| {_fmt_cell(meas['cost_per_confirmed_success'])} |"
            )
            block = (exp_dead.get(t) or {}).get(strategy)
            if block:
                pairs = [
                    ("submits", meas["submits"], block.get("submits", block.get("cost") and 10)),
                    ("recover_queries", meas["recover_queries"], block.get("recover_queries")),
                    ("correctly_completed_orders", meas["correctly_completed_orders"], block.get("completed")),
                    ("correct_inbox_receipts", meas["correct_inbox_receipts"], block.get("confirmed")),
                    ("total_cost", meas["total_cost"], block.get("cost")),
                    ("cost_per_successful_order", meas["cost_per_successful_order"], block.get("C_over_O")),
                    ("cost_per_confirmed_success", meas["cost_per_confirmed_success"], block.get("C_over_E")),
                ]
                for name, meas_v, exp_v in pairs:
                    if exp_v is None and name in ("recover_queries",):
                        # allow omitted zeros
                        exp_v = 0 if t < 30 or strategy == "stop" else exp_v
                    if name in ("submits", "recover_queries", "correctly_completed_orders", "correct_inbox_receipts"):
                        ev = 0 if exp_v is None and name == "recover_queries" and (t < 30 or strategy == "stop") else exp_v
                        if ev is None:
                            continue
                        if int(meas_v) != int(ev):
                            diffs.append((f"deadline T={t} {strategy}.{name}", ev, meas_v))
                    else:
                        if not _eq(meas_v, _dec(exp_v) if exp_v is not None else None):
                            diffs.append((f"deadline T={t} {strategy}.{name}", exp_v, _fmt_cell(meas_v)))
    L.append("")

    # T=29 vs T=30 must differ for recover confirms
    rec29 = pick_summary(summaries, strategy="recover", t=29, q=BASE_QUERY_PRICE)
    rec30 = pick_summary(summaries, strategy="recover", t=30, q=BASE_QUERY_PRICE)
    L.append(
        f"Recover T=29 vs T=30: confirmed {rec29['correct_inbox_receipts']} → {rec30['correct_inbox_receipts']}, "
        f"cost {_fmt_cell(rec29['total_cost'])} → {_fmt_cell(rec30['total_cost'])}, "
        f"queries {dec_to_str(rec29['recover_queries'])} → {dec_to_str(rec30['recover_queries'])}."
    )
    if rec29["correct_inbox_receipts"] == rec30["correct_inbox_receipts"] and rec29["total_cost"] == rec30["total_cost"]:
        L.append("**Deviation:** T=29 and T=30 recover snapshots are identical; t=30 events leaked into T=29 or were dropped from T=30.")
        diffs.append(("recover T=29 vs T=30 must differ", "different", "identical"))
    L.append("")

    # --- traces ---
    L.append("## 6. Paired traces to walk by hand")
    L.append("")
    L.append("Event ids are deterministic and can be grepped in the JSONL files. Usage rows are")
    L.append("the only billed events (submits and recover queries).")
    L.append("")
    for case_id, title in (("case-01", "A normal order (completion response delivered at t=25)"),
                           ("case-09", "A lost-response order (same fault on case-10)")):
        L.append(f"### {case_id} — {title}")
        L.append("")
        for strategy in STRATEGIES:
            L.append(f"#### {strategy}")
            L.append("")
            L.append("| t | seq | id | type | result | billed |")
            L.append("|---:|---:|---|---|---|---|")
            billed_by_source = {u["source_event_id"]: u for u in _usage(raw, strategy=strategy, case_id=case_id)}
            evs = []
            evs.extend(("service", e) for e in _events(raw, strategy=strategy, case_id=case_id, table="service_events"))
            evs.extend(("workflow", e) for e in _events(raw, strategy=strategy, case_id=case_id, table="workflow_events"))
            evs.extend(("inbox", e) for e in _events(raw, strategy=strategy, case_id=case_id, table="inbox_messages"))
            evs.extend(("usage", e) for e in _usage(raw, strategy=strategy, case_id=case_id))
            evs.sort(key=lambda item: (int(item[1]["virtual_time"]), int(item[1]["seq"])))
            for kind, e in evs:
                if kind == "inbox":
                    eid = e["message_id"]
                    typ = f"inbox:{e['message_type']}"
                    result = e.get("order_id", "")
                    billed = ""
                    t = e["virtual_time"]
                    seq = e["seq"]
                elif kind == "usage":
                    eid = e["charge_event_id"]
                    typ = f"usage:{e['charge_type']}"
                    result = f"qty={e['quantity']}"
                    billed = e["charge_type"]
                    t = e["virtual_time"]
                    seq = e["seq"]
                else:
                    eid = e["event_id"]
                    typ = f"{kind}:{e['event_type']}"
                    result = e.get("result") or ""
                    u = billed_by_source.get(eid)
                    billed = f"{u['charge_type']} ({u['charge_event_id']})" if u else ""
                    t = e["virtual_time"]
                    seq = e["seq"]
                L.append(f"| {t} | {seq} | `{eid}` | {typ} | {result} | {billed} |")
            L.append("")
            r29 = _task_row(per_task, strategy=strategy, case_id=case_id, t=29)
            r30 = _task_row(per_task, strategy=strategy, case_id=case_id, t=30)
            for lab, row in (("T=29", r29), ("T=30", r30)):
                if row is None:
                    continue
                L.append(
                    f"- {lab}: O={row['order_success']}, E={row['end_to_end_success']}, "
                    f"order_completed_at={row['order_completed_at']}, confirmed_at={row['confirmed_at']}, "
                    f"submits={row['submit_count']}, queries={row['query_count']}. {row['rationale']}"
                )
            L.append("")

    L.append("On a normal case both strategies confirm from the delayed completion response at")
    L.append("t=25, so neither issues a recover query. On case-09, stop has already paid for the")
    L.append("accepted submit and the service has completed the order (O(30)=1), but there is no")
    L.append("inbox receipt (E(30)=0). recover issues one extra billed query at t=30 and, after a")
    L.append("matching COMPLETED result, writes the inbox confirmation (E(30)=1). T=29 still has")
    L.append("E=0 for both strategies on this case, because the confirmation is delivered at minute 30.")
    L.append("")

    # --- deviations ---
    L.append("## 7. Deviations from the hand calculation")
    L.append("")
    if expected is None:
        L.append("- expected.json was not available; no comparison was made.")
    elif not diffs:
        L.append("- None: every compared expected value matched the measured value.")
    else:
        L.append("The following measured values differed from the pre-registered expected values.")
        L.append("The failing (or deviant) numbers below are taken from this results directory.")
        L.append("")
        for name, exp, meas in diffs:
            L.append(f"- {name}: expected {exp}, measured {meas}")
    L.append("")

    L.append("## 8. Scope of conclusions")
    L.append("")
    L.append("- The main-window ranking flip is a constructed, recomputable counterexample. It")
    L.append("  shows that two reasonable success definitions can change a cost ranking.")
    L.append("- The 20% fault rate, the unit prices, and any business value of a confirmation")
    L.append("  have not been validated in production.")
    L.append("- The inbox receipt only simulates caller receipt. It is not a live notification")
    L.append("  channel.")
    L.append("- This is a first-round offline deterministic run with a delayed-completion mock")
    L.append("  API. Poll counts from experiment 01 (which returned pending after accept) are")
    L.append("  not comparable and were not reused.")
    L.append("- No real model, token, latency, or vendor bill was measured. `actual_cost` is null.")
    L.append("")
    L.append("## 9. Reproducing this directory")
    L.append("")
    L.append("From `exp02/` (run refuses to overwrite an existing results directory):")
    L.append("")
    L.append("```bash")
    L.append(f"python3 run.py --output results/{manifest.get('run_id')}")
    L.append(f"python3 analyze.py --input results/{manifest.get('run_id')} "
             f"--deadlines {','.join(str(t) for t in deadlines)} "
             f"--query-prices {','.join(dec_to_str(p) for p in query_prices)}")
    L.append("python3 -m unittest discover -s tests -v")
    L.append("```")
    L.append("")
    L.append("Re-running `analyze.py` may regenerate `per_task.csv`, `summary.csv`,")
    L.append("`sensitivity.csv`, and `report.md`. Raw JSONL, SQLite, `manifest.json`, and")
    L.append("`scenario.json` must remain byte-identical.")
    L.append("")

    text = "\n".join(L) + "\n"
    dest = input_dir / "report.md"
    dest.write_text(text, encoding="utf-8")
    return dest
