"""Independent scorers O(T) and E(T).

Filter events by inclusive deadline T first, then score from the filtered raw
records. These functions never load expected.json or any hand-calculated value.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from . import CHARGE_RECOVER_QUERY, CHARGE_SUBMIT, MESSAGE_COMPLETION
from .money import D


class DuplicateChargeEventId(ValueError):
    pass


def load_jsonl(path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    if not text:
        return []
    return [__import__("json").loads(line) for line in text.splitlines() if line]


def load_raw(input_dir) -> dict:
    """Load the four raw evidence types (plus service ground truth) from JSONL."""
    from pathlib import Path
    input_dir = Path(input_dir)
    required = (
        "tasks.jsonl",
        "service_requests.jsonl",
        "service_events.jsonl",
        "workflow_events.jsonl",
        "inbox_messages.jsonl",
        "usage_records.jsonl",
    )
    missing = [n for n in required if not (input_dir / n).is_file()]
    if missing:
        raise FileNotFoundError(f"raw records missing in {input_dir}: {missing}")
    data = {n[:-6]: load_jsonl(input_dir / n) for n in required}
    _assert_unique_charge_ids(data["usage_records"])
    return data


def _assert_unique_charge_ids(records: list[dict]) -> None:
    seen = {}
    for r in records:
        cid = r["charge_event_id"]
        if cid in seen:
            raise DuplicateChargeEventId(
                f"duplicate charge_event_id {cid!r} (first source {seen[cid]}, "
                f"second source {r.get('source_event_id')})"
            )
        seen[cid] = r.get("source_event_id")


def _at_or_before(row: dict, t: int, time_key: str = "virtual_time") -> bool:
    v = row.get(time_key)
    return v is not None and int(v) <= t


def orders_for_task(requests: list[dict], task: dict, t: int) -> list[dict]:
    """Service requests for this task accepted at or before T (strategy-scoped)."""
    out = []
    for r in requests:
        if r.get("strategy") != task["strategy"]:
            continue
        if r.get("operation_key") != task["operation_key"] and r.get("task_id") != task["task_id"]:
            continue
        if r.get("operation_key") != task["operation_key"]:
            # A request tied to the task by task_id with a different key still counts
            # as a corresponding order (duplicate-create negative case).
            if r.get("task_id") != task["task_id"]:
                continue
        if r.get("task_id") == task["task_id"] or r.get("operation_key") == task["operation_key"]:
            if _at_or_before(r, t, "accepted_at"):
                out.append(r)
    # Dedup by identity of the dict or by order_id
    uniq = []
    seen = set()
    for r in out:
        oid = r.get("order_id")
        if oid in seen:
            continue
        seen.add(oid)
        uniq.append(r)
    return uniq


def _params_match(order: dict, task: dict) -> bool:
    return (
        order.get("sku") == task["expected_sku"]
        and int(order.get("quantity")) == int(task["expected_qty"])
        and order.get("operation_key") == task["operation_key"]
    )


def _completed_by(order: dict, t: int) -> bool:
    completed_at = order.get("completed_at")
    if completed_at is None:
        return False
    if int(completed_at) > t:
        return False
    status = order.get("service_status")
    return status == "COMPLETED"


def valid_confirmations(messages: list[dict], task: dict, order: dict, t: int) -> list[dict]:
    """Inbox completion receipts for this exact order, written by T, and not early."""
    completed_at = int(order["completed_at"])
    out = []
    for m in messages:
        if m.get("strategy") != task["strategy"]:
            continue
        if int(m["virtual_time"]) > t:
            continue
        if m.get("message_type") != MESSAGE_COMPLETION:
            continue
        if m.get("order_id") != order.get("order_id"):
            continue
        if m.get("task_id") != task["task_id"]:
            continue
        if m.get("operation_key") != task["operation_key"]:
            continue
        # Early confirm (written before the order completed) is not evidence of success.
        if int(m["virtual_time"]) < completed_at:
            continue
        out.append(m)
    out.sort(key=lambda m: (int(m["virtual_time"]), int(m["seq"])))
    return out


def score_task(*, task: dict, service_requests: list[dict], inbox_messages: list[dict],
               usage_records: list[dict], t: int) -> dict:
    """Return one scored row for (task, T). Does not apply prices."""
    orders = orders_for_task(service_requests, task, t)
    rationale_parts = []
    order_success = 0
    end_to_end = 0
    chosen = None
    completed_at = None
    confirmed_at = None

    if len(orders) != 1:
        rationale_parts.append(f"expected exactly one order for the task, found {len(orders)}")
        order_success = 0
    else:
        chosen = orders[0]
        if not _params_match(chosen, task):
            rationale_parts.append(
                "order sku/quantity/operation_key do not match the task expectation"
            )
            order_success = 0
        elif not _completed_by(chosen, t):
            rationale_parts.append(
                f"order exists but is not COMPLETED by T={t} "
                f"(completed_at={chosen.get('completed_at')}, status={chosen.get('service_status')})"
            )
            order_success = 0
        else:
            order_success = 1
            completed_at = int(chosen["completed_at"])
            rationale_parts.append(
                f"exactly one correct completed order {chosen['order_id']} at t={completed_at}"
            )

    if order_success == 1 and chosen is not None:
        receipts = valid_confirmations(inbox_messages, task, chosen, t)
        if not receipts:
            # Distinguish early / wrong-id / send-intent-only for the rationale.
            early = [
                m for m in inbox_messages
                if m.get("strategy") == task["strategy"]
                and m.get("task_id") == task["task_id"]
                and int(m["virtual_time"]) <= t
                and m.get("message_type") == MESSAGE_COMPLETION
                and chosen.get("completed_at") is not None
                and int(m["virtual_time"]) < int(chosen["completed_at"])
            ]
            wrong = [
                m for m in inbox_messages
                if m.get("strategy") == task["strategy"]
                and m.get("task_id") == task["task_id"]
                and int(m["virtual_time"]) <= t
                and m.get("message_type") == MESSAGE_COMPLETION
                and m.get("order_id") != chosen.get("order_id")
            ]
            if early:
                rationale_parts.append("inbox has an early confirmation (written before order completion); not counted")
            elif wrong:
                rationale_parts.append(
                    f"inbox confirmation order_id {wrong[0].get('order_id')} does not match {chosen.get('order_id')}"
                )
            else:
                rationale_parts.append(
                    "O(T) holds but no inbox completion confirmation for this order by T "
                    "(service COMPLETED is not sufficient)"
                )
            end_to_end = 0
        else:
            end_to_end = 1
            confirmed_at = int(receipts[0]["virtual_time"])
            rationale_parts.append(
                f"inbox confirmation {receipts[0]['message_id']} for the same order at t={confirmed_at}"
            )

    submits, queries = usage_counts(usage_records, strategy=task["strategy"],
                                    task_id=task["task_id"], t=t)
    return {
        "strategy": task["strategy"],
        "case_id": task["case_id"],
        "task_id": task["task_id"],
        "operation_key": task["operation_key"],
        "T": t,
        "order_success": order_success,
        "end_to_end_success": end_to_end,
        "rationale": "; ".join(rationale_parts),
        "order_completed_at": completed_at,
        "confirmed_at": confirmed_at,
        "submit_count": submits,
        "query_count": queries,
        "order_id": None if chosen is None or order_success == 0 else chosen.get("order_id"),
    }


def usage_counts(usage_records: list[dict], *, strategy: str, t: int,
                 task_id: Optional[str] = None) -> tuple[Decimal, Decimal]:
    submits = D(0)
    queries = D(0)
    for r in usage_records:
        if r.get("strategy") != strategy:
            continue
        if int(r["virtual_time"]) > t:
            continue
        if task_id is not None and r.get("task_id") != task_id:
            continue
        qty = D(r["quantity"])
        if r["charge_type"] == CHARGE_SUBMIT:
            submits += qty
        elif r["charge_type"] == CHARGE_RECOVER_QUERY:
            queries += qty
        else:
            raise ValueError(f"unknown charge_type {r['charge_type']!r}")
    return submits, queries


def total_cost(submits: Decimal, queries: Decimal, q: Decimal) -> Decimal:
    return submits * D(1) + queries * D(q)


def unit_cost(total: Decimal, successes: int) -> Optional[Decimal]:
    if successes == 0:
        return None
    return total / D(successes)
