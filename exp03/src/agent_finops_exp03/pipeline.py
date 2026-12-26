"""Orchestration: load archive + synthetic fixtures, reconcile each group per snapshot, write outputs."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import __version__
from .engine import GroupResult, reconcile_group
from .sources import LoadResult, load_archive, load_synthetic_case, sha256_file
from .report import build_report

ARCHIVED = "archived_mock"
SYNTHETIC = "synthetic"

BY_CALL_COLUMNS = [
    "source", "experiment_id", "variant", "snapshot", "model_call_id",
    "in_S", "in_C", "in_L", "task_id_S", "task_id_C", "task_id_L",
    "run_id", "run_finished", "virtual_time", "status", "attribution", "attributed_task_id",
    "reason", "flags", "actual_cost", "cost_basis",
]
BY_TASK_COLUMNS = [
    "source", "experiment_id", "variant", "snapshot", "task_id",
    "S", "C", "L", "S_minus_L", "C_minus_L", "S_minus_C", "attributed_L", "unassigned_L",
]
SNAPSHOT_COLUMNS = [
    "source", "experiment_id", "variant", "snapshot", "window",
    "S", "C", "L", "S_minus_L", "L_minus_S", "L_minus_C", "S_minus_C",
    "attributed", "unassigned", "pending_unmatched_start", "completed_without_ledger",
    "quarantined_keys", "exact_duplicates_S", "exact_duplicates_C", "exact_duplicates_L",
    "task_label_conflicts", "out_of_window", "invariant_attributed_plus_unassigned_eq_ledger", "needs_review",
]


@dataclass
class Unit:
    """One reconciled group (experiment_id, variant), possibly at several snapshots."""

    source: str
    exp: str
    variant: str
    config: Dict[str, Any]
    results: List[GroupResult]
    ledger_ids_sqlite: Optional[List[str]] = None


@dataclass
class Run:
    units: List[Unit] = field(default_factory=list)
    archive_status: str = "not_requested"
    archive_input: Optional[str] = None
    archive: Optional[LoadResult] = None
    synthetic_loads: Dict[str, LoadResult] = field(default_factory=dict)
    fixtures_dir: Optional[str] = None
    missing: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def _group_units(source: str, load: LoadResult, cfg: Dict[str, Any]) -> List[Unit]:
    units = []
    snaps = cfg.get("snapshots") or [None]
    window = tuple(cfg["window"]) if cfg.get("window") else None
    for (exp, variant), g in sorted(load.groups.items()):
        results = [
            reconcile_group(exp, variant, g.recs, g.finished_runs, g.started_runs, snapshot=s, window=window)
            for s in snaps
        ]
        units.append(Unit(source, exp, variant, cfg, results, g.ledger_ids_sqlite))
    return units


def execute(input_path: Optional[Path], fixtures_dir: Optional[Path]) -> Run:
    run = Run(archive_input=str(input_path) if input_path else None)
    if input_path is not None:
        load = load_archive(input_path)
        run.archive = load
        run.missing += load.missing
        run.warnings += load.warnings
        if load.missing:
            run.archive_status = "missing_or_incomplete"
        else:
            run.archive_status = "ok"
        if load.groups:
            run.units += _group_units(ARCHIVED, load, {"title": "archived experiment 01 trace"})
    if fixtures_dir is not None:
        run.fixtures_dir = str(fixtures_dir)
        if not fixtures_dir.is_dir():
            run.missing.append(str(fixtures_dir))
        else:
            for case_dir in sorted(p for p in fixtures_dir.iterdir() if p.is_dir()):
                load, cfg = load_synthetic_case(case_dir)
                run.synthetic_loads[case_dir.name] = load
                run.missing += load.missing
                run.warnings += load.warnings
                run.units += _group_units(SYNTHETIC, load, cfg)
    return run


def _v(x: Any) -> str:
    if x is None:
        return ""
    if isinstance(x, bool):
        return "1" if x else "0"
    return str(x)


def _csv(columns: List[str], rows: List[List[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows:
        w.writerow([_v(c) for c in r])
    return buf.getvalue()


def _num(x: Optional[float]) -> str:
    if x is None:
        return ""
    return str(int(x)) if float(x).is_integer() else str(x)


def by_call_csv(run: Run) -> str:
    rows = []
    for u in run.units:
        for gr in u.results:
            for c in gr.calls:
                cost = "null" if c.actual_cost is None else str(c.actual_cost)
                rows.append([
                    u.source, u.exp, u.variant, gr.snapshot, c.call_id,
                    c.in_S, c.in_C, c.in_L, c.task_S, c.task_C, c.task_L,
                    c.run_id, c.run_finished, _num(c.vt), c.status, c.attribution, c.attributed_task,
                    c.reason, ";".join(sorted(c.flags)), cost if c.in_L else "null", c.cost_basis,
                ])
    rows.sort(key=lambda r: (r[0], r[1], r[2], r[3], r[4]))
    return _csv(BY_CALL_COLUMNS, rows)


def by_task_csv(run: Run) -> str:
    rows = []
    for u in run.units:
        for gr in u.results:
            for t in gr.per_task:
                rows.append([u.source, u.exp, u.variant, gr.snapshot, t["task_id"], t["S"], t["C"], t["L"],
                             t["S_minus_L"], t["C_minus_L"], t["S_minus_C"], t["attributed_L"], t["unassigned_L"]])
    rows.sort(key=lambda r: tuple(str(x) for x in r[:5]))
    return _csv(BY_TASK_COLUMNS, rows)


def snapshots_csv(run: Run) -> str:
    rows = []
    for u in run.units:
        for gr in u.results:
            s = gr.stats
            win = "" if gr.window is None else f"[{_num(gr.window[0])},{_num(gr.window[1])}]"
            rows.append([u.source, u.exp, u.variant, gr.snapshot, win] + [s[c] for c in SNAPSHOT_COLUMNS[5:]])
    rows.sort(key=lambda r: tuple(str(x) for x in r[:4]))
    return _csv(SNAPSHOT_COLUMNS, rows)


def manifest(run: Run, outputs: Dict[str, str], argv_note: str) -> Dict[str, Any]:
    arch = run.archive
    files_used: Dict[str, str] = {}
    cost_nonnull = 0
    ledger_rows = 0
    if arch:
        files_used.update({f"{ARCHIVED}:{k}": v for k, v in arch.files_used.items()})
        cost_nonnull += arch.cost_nonnull
        ledger_rows += arch.ledger_rows
    for case, load in run.synthetic_loads.items():
        files_used.update({f"{SYNTHETIC}:{k}": v for k, v in load.files_used.items()})
        cost_nonnull += load.cost_nonnull
        ledger_rows += load.ledger_rows
    cross = {}
    for u in run.units:
        if u.source == ARCHIVED and u.ledger_ids_sqlite is not None:
            jl = sorted({c.call_id for c in u.results[0].calls if c.in_L})
            cross[f"{u.exp}/{u.variant}"] = (jl == sorted(set(u.ledger_ids_sqlite)))
    in_path = run.archive_input
    in_sha = None
    if in_path and Path(in_path).is_file():
        in_sha = sha256_file(Path(in_path))
    return {
        "tool": "agent-finops-exp03 reconcile",
        "version": __version__,
        "execution_mode": "offline_deterministic",
        "cost_fields": "null (actual_cost, input_tokens, output_tokens never populated; no pricing applied)",
        "archive_input": {"path": in_path, "status": run.archive_status, "sha256_if_file": in_sha},
        "fixtures_dir": run.fixtures_dir,
        "groups_reconciled": {
            ARCHIVED: sum(1 for u in run.units if u.source == ARCHIVED),
            SYNTHETIC: sum(1 for u in run.units if u.source == SYNTHETIC),
        },
        "ledger_rows_read": ledger_rows,
        "ledger_rows_with_nonnull_cost_or_tokens": cost_nonnull,
        "ledger_jsonl_vs_service_sqlite_ids_equal": cross,
        "missing_inputs": sorted(run.missing),
        "input_warnings": sorted(run.warnings),
        "input_files_sha256": dict(sorted(files_used.items())),
        "output_files_sha256": dict(sorted(outputs.items())),
        "command_note": argv_note,
    }


def write_outputs(run: Run, out: Path, argv_note: str) -> Dict[str, str]:
    out.mkdir(parents=True, exist_ok=True)
    texts = {
        "by_call.csv": by_call_csv(run),
        "by_task.csv": by_task_csv(run),
        "snapshots.csv": snapshots_csv(run),
        "report.md": build_report(run),
    }
    hashes = {}
    for name, text in texts.items():
        (out / name).write_text(text, encoding="utf-8")
        hashes[name] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    m = manifest(run, hashes, argv_note)
    (out / "manifest.json").write_text(json.dumps(m, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return hashes
