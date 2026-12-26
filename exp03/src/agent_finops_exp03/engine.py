"""Reconciliation core: sets S (local started), C (local completed), L (ledger), by call and by task.

Pure functions over normalized records. No file access, no clock, no randomness; the result does not
depend on record order.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .sources import Rec

NONE_LABEL = "(none)"
KINDS = ("S", "C", "L")

# status of a call, from which of the three sources hold it
STATUS = {
    (True, True, True): "matched_all",
    (True, False, True): "ledger_without_completion",
    (False, False, True): "ledger_only_local_telemetry_missing",
    (False, True, True): "ledger_with_completion_no_start",
    (True, False, False): "started_unmatched_pending",
    (False, True, False): "completed_without_ledger_or_start",
    (True, True, False): "started_completed_without_ledger",
}


@dataclass
class CallRow:
    exp: str
    variant: str
    snapshot: str
    call_id: str
    in_S: bool = False
    in_C: bool = False
    in_L: bool = False
    task_S: Optional[str] = None
    task_C: Optional[str] = None
    task_L: Optional[str] = None
    run_id: Optional[str] = None
    run_finished: str = ""  # yes / no / unknown: did the run that issued the call log run_finished
    vt: Optional[float] = None
    status: str = ""
    attribution: str = ""  # attributed | unassigned | not_in_ledger | quarantined
    attributed_task: Optional[str] = None
    reason: str = ""
    flags: List[str] = field(default_factory=list)
    actual_cost: Any = None
    cost_basis: Optional[str] = None
    label_conflict: bool = False
    quarantined: bool = False
    dup: Dict[str, int] = field(default_factory=lambda: {"S": 0, "C": 0, "L": 0})
    conflict_kinds: List[str] = field(default_factory=list)


@dataclass
class GroupResult:
    exp: str
    variant: str
    snapshot: str  # "final" or the snapshot time
    snapshot_time: Optional[float]
    window: Optional[Tuple[float, float]]
    calls: List[CallRow]
    out_of_window: List[str]
    S: List[str]
    C: List[str]
    L: List[str]
    quarantined: List[str]
    per_task: List[Dict[str, Any]]
    stats: Dict[str, Any]

    def diff(self, a: str, b: str) -> List[str]:
        sa, sb = set(getattr(self, a)), set(getattr(self, b))
        return sorted(sa - sb)


def _visible(r: Rec, snap: Optional[float]) -> bool:
    return snap is None or r.arrival is None or r.arrival <= snap


def _differing_fields(identities: Sequence[str]) -> List[str]:
    objs = [json.loads(i) for i in identities]
    keys = sorted(set().union(*[o.keys() for o in objs]))
    return [k for k in keys if len({json.dumps(o.get(k), sort_keys=True) for o in objs}) > 1]


def _rep(recs: List[Rec]) -> Rec:
    return sorted(recs, key=lambda r: (r.arrival is not None, r.arrival or 0, r.identity))[0]


def reconcile_group(
    exp: str,
    variant: str,
    recs: Iterable[Rec],
    finished_runs: Set[str],
    started_runs: Set[str],
    snapshot: Optional[float] = None,
    window: Optional[Tuple[float, float]] = None,
) -> GroupResult:
    snap_label = "final" if snapshot is None else _fmt(snapshot)
    by_key: Dict[str, Dict[str, List[Rec]]] = defaultdict(lambda: {"S": [], "C": [], "L": []})
    for r in recs:
        if _visible(r, snapshot):
            by_key[r.call_id][r.kind].append(r)

    rows: List[CallRow] = []
    out_of_window: List[str] = []
    for cid in sorted(by_key):
        kinds = by_key[cid]
        vts = [r.vt for lst in kinds.values() for r in lst if r.vt is not None]
        occ = min(vts) if vts else None
        if window is not None and occ is not None and not (window[0] <= occ <= window[1]):
            out_of_window.append(cid)
            continue
        row = CallRow(exp, variant, snap_label, cid, vt=occ)
        row.in_S, row.in_C, row.in_L = (bool(kinds["S"]), bool(kinds["C"]), bool(kinds["L"]))
        reps: Dict[str, Rec] = {}
        for k in KINDS:
            lst = kinds[k]
            if not lst:
                continue
            ids = sorted({r.identity for r in lst})
            row.dup[k] = len(lst) - len(ids)
            if len(ids) > 1:
                row.conflict_kinds.append(k)
                row.reason = (row.reason + "; " if row.reason else "") + (
                    f"same-key conflict in {k}: records differ in {','.join(_differing_fields(ids))}"
                )
            else:
                reps[k] = _rep(lst)
            if row.dup[k]:
                row.flags.append(f"exact_duplicate_{k}x{row.dup[k]}")
        if row.conflict_kinds:
            row.quarantined = True
            row.status = "quarantined_same_key_conflict"
            row.attribution = "quarantined"
            row.flags.append("same_key_conflict_needs_review")
            row.run_finished = ""
            rows.append(row)
            continue

        row.task_S = reps["S"].task_id if "S" in reps else None
        row.task_C = reps["C"].task_id if "C" in reps else None
        row.task_L = reps["L"].task_id if "L" in reps else None
        row.status = STATUS[(row.in_S, row.in_C, row.in_L)]
        row.run_id = next((reps[k].run_id for k in ("S", "L", "C") if k in reps and reps[k].run_id), None)
        if row.run_id is None:
            row.run_finished = "unknown"
        elif row.run_id in finished_runs:
            row.run_finished = "yes"
        else:
            row.run_finished = "no" if row.run_id in started_runs else "unknown"
        if row.status in ("ledger_without_completion", "started_unmatched_pending") and row.run_finished == "no":
            row.flags.append("issuing_run_has_no_run_finished")
        if "L" in reps:
            row.actual_cost = reps["L"].actual_cost
            row.cost_basis = reps["L"].cost_basis
        labels = {t for t in (row.task_S, row.task_C, row.task_L) if t is not None}
        row.label_conflict = len(labels) > 1
        if row.label_conflict:
            row.flags.append("task_label_conflict")
        _attribute(row, labels)
        rows.append(row)

    return _summarize(exp, variant, snap_label, snapshot, window, rows, out_of_window)


def _attribute(row: CallRow, labels: Set[str]) -> None:
    if not row.in_L:
        row.attribution = "not_in_ledger"
        if row.status == "started_unmatched_pending":
            row.reason = ("local start only; no ledger record visible at this snapshot. Cannot tell a call that "
                          "never left from a ledger record that has not arrived. Listed as pending, not counted")
        else:
            row.reason = "no ledger record visible: ledger incomplete or call not executed; not counted"
        return
    if row.label_conflict:
        row.attribution = "unassigned"
        row.reason = "task_label_conflict: sources name different tasks (" + ",".join(sorted(labels)) + "); not guessed"
        return
    if row.task_L is not None:
        row.attribution = "attributed"
        row.attributed_task = row.task_L
        row.reason = "ledger task_id" + (" agrees with local records" if (row.task_S or row.task_C) else "")
        return
    local = {t for t in (row.task_S, row.task_C) if t is not None}
    if len(local) == 1:
        row.attribution = "attributed"
        row.attributed_task = next(iter(local))
        row.reason = "ledger has no task_id; task_id taken from the local record with the same model_call_id"
        row.flags.append("attributed_via_local_call_id_join")
    else:
        row.attribution = "unassigned"
        row.reason = "ledger has no task_id and no local record carries one; no guess from time, prompt or order"


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def _summarize(exp, variant, snap_label, snapshot, window, rows, out_of_window) -> GroupResult:
    live = [r for r in rows if not r.quarantined]
    S = sorted(r.call_id for r in live if r.in_S)
    C = sorted(r.call_id for r in live if r.in_C)
    L = sorted(r.call_id for r in live if r.in_L)
    quarantined = sorted(r.call_id for r in rows if r.quarantined)

    per: Dict[str, Dict[str, Any]] = {}

    def slot(t: Optional[str]) -> Dict[str, Any]:
        t = t or NONE_LABEL
        return per.setdefault(t, {"task_id": t, "S": 0, "C": 0, "L": 0, "attributed_L": 0, "unassigned_L": 0})

    for r in live:
        if r.in_S:
            slot(r.task_S)["S"] += 1
        if r.in_C:
            slot(r.task_C)["C"] += 1
        if r.in_L:
            slot(r.task_L)["L"] += 1
            if r.attribution == "attributed":
                slot(r.attributed_task)["attributed_L"] += 1
            else:
                slot(r.task_L)["unassigned_L"] += 1
    per_task = []
    for t in sorted(per):
        d = per[t]
        d["S_minus_L"] = d["S"] - d["L"]
        d["C_minus_L"] = d["C"] - d["L"]
        d["S_minus_C"] = d["S"] - d["C"]
        per_task.append(d)

    attributed = sum(1 for r in live if r.in_L and r.attribution == "attributed")
    unassigned = sum(1 for r in live if r.in_L and r.attribution == "unassigned")
    stats = {
        "S": len(S), "C": len(C), "L": len(L),
        "S_minus_L": len(set(S) - set(L)), "L_minus_S": len(set(L) - set(S)),
        "L_minus_C": len(set(L) - set(C)), "S_minus_C": len(set(S) - set(C)),
        "attributed": attributed, "unassigned": unassigned,
        "pending_unmatched_start": sum(1 for r in live if r.status == "started_unmatched_pending"),
        "completed_without_ledger": sum(1 for r in live if r.in_C and not r.in_L),
        "quarantined_keys": len(quarantined),
        "exact_duplicates_S": sum(r.dup["S"] for r in rows),
        "exact_duplicates_C": sum(r.dup["C"] for r in rows),
        "exact_duplicates_L": sum(r.dup["L"] for r in rows),
        "task_label_conflicts": sum(1 for r in live if r.label_conflict),
        "out_of_window": len(out_of_window),
    }
    stats["invariant_attributed_plus_unassigned_eq_ledger"] = (attributed + unassigned == len(L))
    stats["needs_review"] = bool(quarantined or stats["task_label_conflicts"] or not stats["invariant_attributed_plus_unassigned_eq_ledger"])
    return GroupResult(exp, variant, snap_label, snapshot, window, rows, out_of_window, S, C, L, quarantined, per_task, stats)
