"""Read-only analysis: score raw records, write derived tables. Never fills metrics from expected values."""

from __future__ import annotations

import csv
import hashlib
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Optional

from . import BASE_QUERY_PRICE, STRATEGIES
from .money import D, dec_to_display, dec_to_str
from .scoring import load_raw, score_task, total_cost, unit_cost, usage_counts


DERIVED_FILES = ("per_task.csv", "summary.csv", "sensitivity.csv", "report.md")
RAW_FILES = (
    "manifest.json",
    "scenario.json",
    "stop.sqlite",
    "recover.sqlite",
    "tasks.jsonl",
    "service_requests.jsonl",
    "service_events.jsonl",
    "workflow_events.jsonl",
    "inbox_messages.jsonl",
    "usage_records.jsonl",
)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def raw_fingerprints(input_dir: Path) -> dict[str, str]:
    out = {}
    for name in RAW_FILES:
        p = input_dir / name
        if p.is_file():
            out[name] = file_sha256(p)
    return out


def score_all(raw: dict, deadlines: list[int]) -> list[dict]:
    rows = []
    tasks = sorted(raw["tasks"], key=lambda t: (t["strategy"], t["case_id"]))
    for t in deadlines:
        for task in tasks:
            rows.append(score_task(
                task=task,
                service_requests=raw["service_requests"],
                inbox_messages=raw["inbox_messages"],
                usage_records=raw["usage_records"],
                t=t,
            ))
    return rows


def _rate(successes: int, n: int) -> Optional[Decimal]:
    if n == 0:
        return None
    return D(successes) / D(n)


def summarize(raw: dict, per_task: list[dict], deadlines: list[int], prices: list[Decimal]) -> list[dict]:
    # arrivals are tasks per strategy (independent of T)
    n_by_strategy = {}
    for task in raw["tasks"]:
        n_by_strategy.setdefault(task["strategy"], 0)
        n_by_strategy[task["strategy"]] += 1

    index = defaultdict(list)
    for row in per_task:
        index[(row["strategy"], row["T"])].append(row)

    summaries = []
    for t in deadlines:
        for q in prices:
            for strategy in STRATEGIES:
                rows = index[(strategy, t)]
                n = n_by_strategy.get(strategy, 0)
                o = sum(r["order_success"] for r in rows)
                e = sum(r["end_to_end_success"] for r in rows)
                submits, queries = usage_counts(raw["usage_records"], strategy=strategy, t=t)
                # correctly completed orders / receipts from the scored rows
                completed = sum(1 for r in rows if r["order_completed_at"] is not None and r["order_success"] == 1)
                receipts = sum(1 for r in rows if r["confirmed_at"] is not None and r["end_to_end_success"] == 1)
                c = total_cost(submits, queries, q)
                summaries.append({
                    "strategy": strategy,
                    "T": t,
                    "q": q,
                    "n": n,
                    "arrivals": n,
                    "submits": submits,
                    "recover_queries": queries,
                    "correctly_completed_orders": completed,
                    "correct_inbox_receipts": receipts,
                    "order_successes": o,
                    "end_to_end_successes": e,
                    "total_cost": c,
                    "cost_per_successful_order": unit_cost(c, o),
                    "cost_per_confirmed_success": unit_cost(c, e),
                    "order_success_rate": _rate(o, n),
                    "end_to_end_success_rate": _rate(e, n),
                })
    return summaries


def sensitivity_rows(summaries: list[dict], deadlines: list[int], prices: list[Decimal]) -> list[dict]:
    by = {(s["strategy"], s["T"], s["q"]): s for s in summaries}
    out = []
    for t in deadlines:
        for q in prices:
            stop = by[("stop", t, q)]
            rec = by[("recover", t, q)]
            out.append({
                "T": t,
                "q": q,
                "stop_total_cost": stop["total_cost"],
                "recover_total_cost": rec["total_cost"],
                "stop_order_successes": stop["order_successes"],
                "recover_order_successes": rec["order_successes"],
                "stop_end_to_end_successes": stop["end_to_end_successes"],
                "recover_end_to_end_successes": rec["end_to_end_successes"],
                "stop_C_over_O": stop["cost_per_successful_order"],
                "recover_C_over_O": rec["cost_per_successful_order"],
                "stop_C_over_E": stop["cost_per_confirmed_success"],
                "recover_C_over_E": rec["cost_per_confirmed_success"],
                "o_ranking": _rank(stop["cost_per_successful_order"], rec["cost_per_successful_order"]),
                "e_ranking": _rank(stop["cost_per_confirmed_success"], rec["cost_per_confirmed_success"]),
                "ranking_flip": _flip(
                    stop["cost_per_successful_order"], rec["cost_per_successful_order"],
                    stop["cost_per_confirmed_success"], rec["cost_per_confirmed_success"],
                ),
                "incremental_cost_per_extra_confirmation": _incremental(
                    stop["total_cost"], rec["total_cost"],
                    stop["end_to_end_successes"], rec["end_to_end_successes"],
                ),
            })
    return out


def _rank(stop_unit: Optional[Decimal], recover_unit: Optional[Decimal]) -> str:
    if stop_unit is None or recover_unit is None:
        return "undefined"
    if stop_unit < recover_unit:
        return "stop_cheaper"
    if recover_unit < stop_unit:
        return "recover_cheaper"
    return "tie"


def _flip(s_o, r_o, s_e, r_e) -> str:
    ro = _rank(s_o, r_o)
    re = _rank(s_e, r_e)
    if ro == "undefined" or re == "undefined":
        return "undefined"
    if ro == "tie" or re == "tie":
        return "no_flip"
    return "flip" if ro != re else "no_flip"


def _incremental(c_stop, c_rec, e_stop, e_rec) -> Optional[Decimal]:
    denom = D(e_rec) - D(e_stop)
    if denom == 0:
        return None
    return (D(c_rec) - D(c_stop)) / denom


def _csv_cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return dec_to_str(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for row in rows:
            w.writerow({k: _csv_cell(row.get(k)) for k in fieldnames})


PER_TASK_FIELDS = [
    "strategy", "case_id", "task_id", "operation_key", "T",
    "order_success", "end_to_end_success", "rationale",
    "order_completed_at", "confirmed_at", "submit_count", "query_count",
]

SUMMARY_FIELDS = [
    "strategy", "T", "q", "n", "arrivals", "submits", "recover_queries",
    "correctly_completed_orders", "correct_inbox_receipts",
    "order_successes", "end_to_end_successes", "total_cost",
    "cost_per_successful_order", "cost_per_confirmed_success",
    "order_success_rate", "end_to_end_success_rate",
]

SENSITIVITY_FIELDS = [
    "T", "q",
    "stop_total_cost", "recover_total_cost",
    "stop_order_successes", "recover_order_successes",
    "stop_end_to_end_successes", "recover_end_to_end_successes",
    "stop_C_over_O", "recover_C_over_O", "stop_C_over_E", "recover_C_over_E",
    "o_ranking", "e_ranking", "ranking_flip",
    "incremental_cost_per_extra_confirmation",
]


def analyze(input_dir, deadlines: list[int], query_prices: list[Decimal]) -> dict:
    input_dir = Path(input_dir)
    if not input_dir.is_dir():
        raise FileNotFoundError(f"results directory not found: {input_dir}")
    before = raw_fingerprints(input_dir)
    raw = load_raw(input_dir)
    per_task = score_all(raw, deadlines)
    summaries = summarize(raw, per_task, deadlines, query_prices)
    sens = sensitivity_rows(summaries, deadlines, query_prices)

    write_csv(input_dir / "per_task.csv", per_task, PER_TASK_FIELDS)
    write_csv(input_dir / "summary.csv", summaries, SUMMARY_FIELDS)
    write_csv(input_dir / "sensitivity.csv", sens, SENSITIVITY_FIELDS)

    from .report import write_report
    write_report(
        input_dir=input_dir,
        raw=raw,
        per_task=per_task,
        summaries=summaries,
        sensitivity=sens,
        deadlines=deadlines,
        query_prices=query_prices,
    )

    after = raw_fingerprints(input_dir)
    if after != before:
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        raise RuntimeError(f"analyze mutated raw records: {changed}")

    return {
        "input": str(input_dir),
        "deadlines": deadlines,
        "query_prices": [dec_to_str(p) for p in query_prices],
        "per_task": per_task,
        "summary": summaries,
        "sensitivity": sens,
        "raw": raw,
    }


def pick_summary(summaries, *, strategy, t, q):
    q = D(q)
    for s in summaries:
        if s["strategy"] == strategy and s["T"] == t and s["q"] == q:
            return s
    raise KeyError(f"no summary for {strategy} T={t} q={q}")
