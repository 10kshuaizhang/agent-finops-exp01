#!/usr/bin/env python3
"""Write the hand-built SYNTHETIC fixtures under fixtures/synthetic/. Deterministic; no clock or randomness.

Everything here is invented test input (mock_mode: synthetic). None of it comes from experiment 01.
Each case directory holds case.json (title, role, window, snapshots) and <variant>/{events,model_calls}.jsonl.
Expected results are NOT stored here; they live in tests/.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent / "synthetic"

# Base design table (handoff section 2). call -> (task, run, vt, started, completed, ledger, fault)
BASE = [
    ("a", "T1", "run-r1", 0, True, False, False, "crash after the start event was written, before sending"),
    ("b", "T1", "run-r2", 10, True, True, True, "restart; call succeeded"),
    ("c", "T2", "run-r3", 0, False, False, True, "service executed; fault injection removed this call's local telemetry"),
    ("d", "T2", "run-r4", 10, True, True, True, "restart; call succeeded"),
]


def ev(case, seq, etype, call, task, run, vt, note="", variant="main"):
    return {
        "event_id": f"evt-{case}-{seq:03d}", "seq": seq, "event_type": etype, "experiment_id": case, "variant": variant,
        "run_id": run, "task_id": task, "model_call_id": call, "virtual_time": vt,
        "details_json": json.dumps({"mock_mode": "synthetic", "note": note}, sort_keys=True),
    }


def led(case, seq, call, task, run, vt, variant="main", **extra):
    d = {
        "seq": seq, "model_call_id": call, "experiment_id": case, "variant": variant, "task_id": task, "run_id": run,
        "virtual_time": vt, "model": "synthetic-mock", "execution_mode": "synthetic", "cost_basis": "unpriced",
        "actual_cost": None, "input_tokens": None, "output_tokens": None,
    }
    d.update(extra)
    return d


def base_records(case, calls, relabel_local=None):
    events, ledger = [], []
    seq = 0
    runs = {}
    for call, task, run, vt, s, c, l, note in BASE:
        if call not in calls:
            continue
        if run not in runs:
            seq += 1
            events.append(ev(case, seq, "run_started", None, task, run, vt))
            runs[run] = vt
        local_task = (relabel_local or {}).get(call, task)
        if s:
            seq += 1
            events.append(ev(case, seq, "model_call_started", call, local_task, run, vt, note))
        if c:
            seq += 1
            events.append(ev(case, seq, "model_call_completed", call, local_task, run, vt, note))
        if run != "run-r1":  # r1 crashed: no run_finished
            seq += 1
            events.append(ev(case, seq, "run_finished", None, task, run, vt))
        if l:
            ledger.append(led(case, len(ledger) + 1, call, task, run, vt))
    return events, ledger


def write(case, cfg, events, ledger, variant="main"):
    d = OUT / case / variant
    d.mkdir(parents=True, exist_ok=True)
    (OUT / case / "case.json").write_text(json.dumps(cfg, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, rows in (("events.jsonl", events), ("model_calls.jsonl", ledger)):
        (d / name).write_text("".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def build():
    # 1. counterexample: S and L both 3, T1 over-counted, T2 under-counted
    ev1, l1 = base_records("counterexample-main", {"a", "b", "c", "d"})
    write("counterexample-main", {
        "title": "Equal totals, wrong per-task attribution (4-row counterexample)", "role": "counterexample",
        "mock_mode": "synthetic",
        "description": "Rows a,b (task T1) and c,d (task T2). a: start only (crash before send). c: ledger only (local telemetry removed by fault injection). Built from the handoff design table; the reconciler rebuilds all outputs from these raw records."},
        ev1, l1)

    # 2. clean control
    ev2, l2 = base_records("control-clean", {"b", "d"})
    write("control-clean", {"title": "Clean control: b and d fully recorded", "role": "control", "mock_mode": "synthetic",
                            "description": "Only b and d; start, completion and ledger all present."}, ev2, l2)

    # 3. label mismatch: local b labelled T2, ledger still T1
    ev3, l3 = base_records("label-mismatch", {"b", "d"}, relabel_local={"b": "T2"})
    write("label-mismatch", {"title": "Same call IDs everywhere, local b labelled T2, ledger says T1", "role": "label_mismatch",
                             "mock_mode": "synthetic",
                             "description": "Clean control with the task_id of local b started/completed changed to T2. The ledger keeps T1."}, ev3, l3)

    # 4. late arrival: ledger c arrives at 40; window [0,30]
    ev4, l4 = base_records("late-arrival", {"a", "b", "c", "d"})
    for r in l4:
        if r["model_call_id"] == "c":
            r["arrival_virtual_time"] = 40
    write("late-arrival", {"title": "Ledger record c occurred at 0 but arrived at 40", "role": "late_arrival", "mock_mode": "synthetic",
                           "window": [0, 30], "snapshots": [30, 40],
                           "description": "Counterexample with ledger c carrying arrival_virtual_time=40. Occurrence window fixed at [0,30]; reconciled on data visible at 30 and at 40."},
          ev4, l4)

    # 5. unattributable: c's ledger row has no task_id / run_id, and arrives late
    ev5, l5 = base_records("unattributable-ledger", {"a", "b", "c", "d"})
    for r in l5:
        if r["model_call_id"] == "c":
            r["arrival_virtual_time"] = 40
            r["task_id"] = None
            r["run_id"] = None
    write("unattributable-ledger", {"title": "Ledger c lost its task_id and run_id (call ID kept)", "role": "unattributable",
                                    "mock_mode": "synthetic", "window": [0, 30], "snapshots": [30, 40],
                                    "description": "Late-arrival fixture where the ledger row for c has task_id and run_id removed. No local record for c exists."},
          ev5, l5)

    # 6. duplicate imports: identical copies of a ledger row, a start event and a completion event
    ev6, l6 = base_records("duplicate-import", {"a", "b", "c", "d"})
    l6 = l6 + [dict(r) for r in l6 if r["model_call_id"] == "b"]
    l6 += [dict(r, arrival_virtual_time=35) for r in l6 if r["model_call_id"] == "d"][:1]
    dup_events = [dict(e) for e in ev6 if e["event_type"] in ("model_call_started", "model_call_completed") and e["model_call_id"] in ("b", "d")]
    write("duplicate-import", {"title": "Exact duplicate imports must not change counts", "role": "duplicate_import", "mock_mode": "synthetic",
                               "description": "Counterexample plus exact copies of ledger b, ledger d (later arrival), and the start/completion events of b and d."},
          ev6 + dup_events, l6)

    # 7. same-key conflicts
    ev7, l7 = base_records("same-key-conflict", {"a", "b", "c", "d"})
    l7 = l7 + [dict(r, task_id="T9") for r in l7 if r["model_call_id"] == "b"]           # ledger b: two versions
    ev7 = ev7 + [dict(e, run_id="run-other", event_id=e["event_id"] + "-dup") for e in ev7
                 if e["event_type"] == "model_call_started" and e["model_call_id"] == "d"]  # start d: two versions
    write("same-key-conflict", {"title": "Same-key records with conflicting content are isolated", "role": "same_key_conflict",
                                "mock_mode": "synthetic",
                                "description": "Counterexample plus a second ledger row for b with a different task_id, and a second start event for d with a different run_id/event_id. Both keys must be quarantined and flagged, not merged."},
          ev7, l7)


if __name__ == "__main__":
    build()
    print(f"wrote synthetic fixtures under {OUT}", file=sys.stderr)
