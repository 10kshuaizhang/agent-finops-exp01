"""Deterministic event-driven simulation for stop and recover.

Service completion is a clock event at t=25 and is persisted before any completion
response is generated. Completions do not depend on a later query, so stop's
unqueried orders are still COMPLETED in the service database.

The workflow may learn an order's completion only from a delivered completion
response or from an explicit query-by-operation-key (available at t>=30).
A workflow log is not an inbox receipt.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import (
    CHARGE_RECOVER_QUERY,
    CHARGE_SUBMIT,
    COMPLETE_AT,
    COST_BASIS,
    EXECUTION_MODE,
    MESSAGE_COMPLETION,
    QUERY_AVAILABLE_AT,
    RECOVER_AT,
    STRATEGIES,
    SUBMIT_AT,
    TIME_UNIT,
    __version__,
)
from .config import ConfigError, build_cases, default_scenario_path, exp02_root, load_scenario
from .storage import StrategyStore, canonical_json, combine_exports


class OutputExists(RuntimeError):
    pass


class OrderService:
    """Isolated simulated order service. One instance per strategy store."""

    def __init__(self, store: StrategyStore):
        self.store = store
        self.conn = store.conn

    def submit(self, case: dict) -> dict:
        """Accept a legal create. A second create for the same operation_key is refused."""
        key = case["operation_key"]
        existing = self.conn.execute(
            "SELECT * FROM service_requests WHERE operation_key=?", (key,)
        ).fetchone()
        if existing is not None:
            ev, _ = self.store.add_service_event(
                event_type="submit_rejected",
                result="DUPLICATE",
                case_id=case["case_id"],
                task_id=case["task_id"],
                operation_key=key,
                order_id=existing["order_id"],
                details={"reason": "second_order_forbidden", "existing_order_id": existing["order_id"]},
            )
            raise RuntimeError(f"second order forbidden for {key} (event {ev})")
        order_id = f"ord-{self.store.strategy}-{case['case_id']}"
        params = {"sku": case["expected_sku"], "quantity": case["expected_qty"]}
        with self.conn:
            self.conn.execute(
                """INSERT INTO service_requests(operation_key, order_id, task_id, case_id,
                                                sku, quantity, accepted_at, completed_at, service_status)
                   VALUES(?,?,?,?,?,?,?,NULL,'ACCEPTED')""",
                (key, order_id, case["task_id"], case["case_id"],
                 case["expected_sku"], case["expected_qty"], self.store.time),
            )
        result = {
            "status": "ACCEPTED",
            "order_id": order_id,
            "operation_key": key,
            "accepted_at": self.store.time,
            "sku": case["expected_sku"],
            "quantity": case["expected_qty"],
        }
        ev, _ = self.store.add_service_event(
            event_type="submit_accepted",
            result="ACCEPTED",
            case_id=case["case_id"],
            task_id=case["task_id"],
            operation_key=key,
            order_id=order_id,
            details=result,
        )
        result["event_id"] = ev
        result["request_parameters"] = params
        return result

    def complete_all_due(self, cases: list[dict]) -> list[dict]:
        """Persist COMPLETED for every accepted order. Must run before responses are generated."""
        completed = []
        for case in cases:
            row = self.conn.execute(
                "SELECT * FROM service_requests WHERE operation_key=?",
                (case["operation_key"],),
            ).fetchone()
            if row is None:
                raise RuntimeError(f"no service request for {case['operation_key']}")
            with self.conn:
                self.conn.execute(
                    "UPDATE service_requests SET service_status=?, completed_at=? WHERE operation_key=?",
                    ("COMPLETED", self.store.time, case["operation_key"]),
                )
            ev, _ = self.store.add_service_event(
                event_type="order_completed",
                result="COMPLETED",
                case_id=case["case_id"],
                task_id=case["task_id"],
                operation_key=case["operation_key"],
                order_id=row["order_id"],
                details={
                    "order_id": row["order_id"],
                    "completed_at": self.store.time,
                    "sku": row["sku"],
                    "quantity": row["quantity"],
                    "persisted_independently_of_query": True,
                },
            )
            completed.append({
                "case": case,
                "order_id": row["order_id"],
                "sku": row["sku"],
                "quantity": row["quantity"],
                "operation_key": case["operation_key"],
                "completed_at": self.store.time,
                "event_id": ev,
            })
        return completed

    def generate_completion_response(self, case: dict) -> dict:
        row = self.conn.execute(
            "SELECT * FROM service_requests WHERE operation_key=?",
            (case["operation_key"],),
        ).fetchone()
        if row is None or row["service_status"] != "COMPLETED":
            raise RuntimeError(f"completion response requires a persisted COMPLETED order for {case['operation_key']}")
        payload = {
            "status": "COMPLETED",
            "order_id": row["order_id"],
            "operation_key": row["operation_key"],
            "sku": row["sku"],
            "quantity": row["quantity"],
            "accepted_at": row["accepted_at"],
            "completed_at": row["completed_at"],
        }
        ev, _ = self.store.add_service_event(
            event_type="completion_response_generated",
            result="COMPLETED",
            case_id=case["case_id"],
            task_id=case["task_id"],
            operation_key=case["operation_key"],
            order_id=row["order_id"],
            details=payload,
        )
        payload["event_id"] = ev
        return payload

    def mark_response_delivered(self, case: dict, payload: dict) -> str:
        ev, _ = self.store.add_service_event(
            event_type="completion_response_delivered",
            result="DELIVERED",
            case_id=case["case_id"],
            task_id=case["task_id"],
            operation_key=case["operation_key"],
            order_id=payload["order_id"],
            details={"response_event_id": payload["event_id"]},
        )
        return ev

    def mark_response_lost(self, case: dict, payload: dict) -> str:
        ev, _ = self.store.add_service_event(
            event_type="completion_response_lost",
            result="LOST",
            case_id=case["case_id"],
            task_id=case["task_id"],
            operation_key=case["operation_key"],
            order_id=payload["order_id"],
            details={
                "response_event_id": payload["event_id"],
                "note": "service already persisted COMPLETED; only the response was lost",
            },
        )
        return ev

    def query_by_operation_key(self, case: dict) -> dict:
        """Authoritative lookup. Billed by the caller as a recover query, success or not."""
        if self.store.time < QUERY_AVAILABLE_AT:
            ev, _ = self.store.add_service_event(
                event_type="query_request",
                result="NOT_AVAILABLE",
                case_id=case["case_id"],
                task_id=case["task_id"],
                operation_key=case["operation_key"],
                details={"error": "query_by_operation_key not supported before t=%s" % QUERY_AVAILABLE_AT},
            )
            return {"event_id": ev, "ok": False, "reason": "not_available", "matches": []}
        req_ev, _ = self.store.add_service_event(
            event_type="query_request",
            result="REQUESTED",
            case_id=case["case_id"],
            task_id=case["task_id"],
            operation_key=case["operation_key"],
            details={"operation_key": case["operation_key"]},
        )
        rows = list(self.conn.execute(
            "SELECT * FROM service_requests WHERE operation_key=?",
            (case["operation_key"],),
        ).fetchall())
        if len(rows) == 0:
            result = {"status": "NOT_FOUND", "operation_key": case["operation_key"], "matches": 0}
            reason = "not_found"
            ok = False
            matches = []
        elif len(rows) > 1:
            result = {
                "status": "AMBIGUOUS",
                "operation_key": case["operation_key"],
                "matches": len(rows),
                "order_ids": [r["order_id"] for r in rows],
            }
            reason = "ambiguous"
            ok = False
            matches = [dict(r) for r in rows]
        else:
            row = rows[0]
            result = {
                "status": row["service_status"],
                "operation_key": row["operation_key"],
                "order_id": row["order_id"],
                "sku": row["sku"],
                "quantity": row["quantity"],
                "accepted_at": row["accepted_at"],
                "completed_at": row["completed_at"],
                "matches": 1,
            }
            matches = [dict(row)]
            ok = row["service_status"] == "COMPLETED"
            reason = "completed" if ok else "not_completed"
        resp_ev, _ = self.store.add_service_event(
            event_type="query_response",
            result=result["status"],
            case_id=case["case_id"],
            task_id=case["task_id"],
            operation_key=case["operation_key"],
            order_id=result.get("order_id"),
            details=result,
        )
        return {
            "request_event_id": req_ev,
            "response_event_id": resp_ev,
            "event_id": req_ev,
            "ok": ok,
            "reason": reason,
            "result": result,
            "matches": matches,
        }


class Workflow:
    """Local workflow + caller inbox. Cannot read service ground truth except via responses/queries."""

    def __init__(self, store: StrategyStore, service: OrderService):
        self.store = store
        self.service = service
        # Local knowledge only (not a substitute for the inbox).
        self.known = {}  # task_id -> dict
        self.unknown_task_ids = []

    def submit_all(self, cases: list[dict]) -> None:
        for case in cases:
            self.store.add_workflow_event(
                event_type="submit_requested",
                result="REQUESTED",
                case_id=case["case_id"],
                task_id=case["task_id"],
                operation_key=case["operation_key"],
                details={"sku": case["expected_sku"], "quantity": case["expected_qty"]},
            )
            accepted = self.service.submit(case)
            self.store.add_usage(
                charge_type=CHARGE_SUBMIT,
                source_event_id=accepted["event_id"],
                case_id=case["case_id"],
                task_id=case["task_id"],
                quantity="1",
            )
            self.store.add_workflow_event(
                event_type="submit_accepted",
                result="ACCEPTED",
                case_id=case["case_id"],
                task_id=case["task_id"],
                operation_key=case["operation_key"],
                order_id=accepted["order_id"],
                details={
                    "order_id": accepted["order_id"],
                    "accepted_at": accepted["accepted_at"],
                    "awaiting_completion_response": True,
                },
            )
            self.known[case["task_id"]] = {
                "case": case,
                "order_id": accepted["order_id"],
                "status": "AWAITING_COMPLETION_RESPONSE",
                "confirmed": False,
            }

    def handle_completion_responses(self, cases: list[dict]) -> None:
        for case in cases:
            payload = self.service.generate_completion_response(case)
            if case["response_lost"]:
                self.service.mark_response_lost(case, payload)
                self.store.add_workflow_event(
                    event_type="timeout_observed",
                    result="TIMEOUT",
                    case_id=case["case_id"],
                    task_id=case["task_id"],
                    operation_key=case["operation_key"],
                    order_id=self.known[case["task_id"]]["order_id"],
                    details={
                        "note": "completion response not received; order status is UNKNOWN to the workflow",
                    },
                )
                self.known[case["task_id"]]["status"] = "UNKNOWN"
                self.unknown_task_ids.append(case["task_id"])
            else:
                self.service.mark_response_delivered(case, payload)
                self.store.add_workflow_event(
                    event_type="response_received",
                    result="COMPLETED",
                    case_id=case["case_id"],
                    task_id=case["task_id"],
                    operation_key=case["operation_key"],
                    order_id=payload["order_id"],
                    details={"completed_at": payload["completed_at"], "source": "delayed_completion_response"},
                )
                self._deliver_confirmation(case, payload, source="delayed_completion_response")

    def _deliver_confirmation(self, case: dict, payload: dict, *, source: str) -> None:
        mid, _ = self.store.add_inbox_message(
            case_id=case["case_id"],
            task_id=case["task_id"],
            operation_key=case["operation_key"],
            order_id=payload["order_id"],
            sku=payload["sku"],
            quantity=payload["quantity"],
            message_type=MESSAGE_COMPLETION,
            body={"source": source, "completed_at": payload.get("completed_at")},
        )
        self.store.add_workflow_event(
            event_type="confirmation_delivered",
            result="DELIVERED",
            case_id=case["case_id"],
            task_id=case["task_id"],
            operation_key=case["operation_key"],
            order_id=payload["order_id"],
            details={"inbox_message_id": mid, "source": source},
        )
        self.known[case["task_id"]]["status"] = "CONFIRMED"
        self.known[case["task_id"]]["confirmed"] = True
        self.known[case["task_id"]]["inbox_message_id"] = mid

    def stop_leave_unknown(self) -> None:
        for task_id in list(self.unknown_task_ids):
            rec = self.known[task_id]
            case = rec["case"]
            self.store.add_workflow_event(
                event_type="left_unknown",
                result="UNKNOWN",
                case_id=case["case_id"],
                task_id=task_id,
                operation_key=case["operation_key"],
                order_id=rec.get("order_id"),
                details={"reason": "stop_does_not_query", "second_order_forbidden": True},
            )

    def recover_unknowns(self) -> None:
        for task_id in list(self.unknown_task_ids):
            rec = self.known[task_id]
            case = rec["case"]
            self.store.add_workflow_event(
                event_type="recover_decision",
                result="QUERY",
                case_id=case["case_id"],
                task_id=task_id,
                operation_key=case["operation_key"],
                order_id=rec.get("order_id"),
                details={
                    "reason": "task_is_UNKNOWN",
                    "operation_key": case["operation_key"],
                    "second_order_forbidden": True,
                },
            )
            q = self.service.query_by_operation_key(case)
            self.store.add_usage(
                charge_type=CHARGE_RECOVER_QUERY,
                source_event_id=q["request_event_id"],
                case_id=case["case_id"],
                task_id=task_id,
                quantity="1",
            )
            match = self._matching_completed_order(case, q)
            if match is None:
                self.store.add_workflow_event(
                    event_type="recover_unconfirmed",
                    result="UNKNOWN",
                    case_id=case["case_id"],
                    task_id=task_id,
                    operation_key=case["operation_key"],
                    order_id=rec.get("order_id"),
                    details={"reason": q["reason"], "query_request_event_id": q["request_event_id"]},
                )
                continue
            payload = {
                "order_id": match["order_id"],
                "sku": match["sku"],
                "quantity": match["quantity"],
                "completed_at": match["completed_at"],
                "operation_key": match["operation_key"],
            }
            self._deliver_confirmation(case, payload, source="recover_query")

    def _matching_completed_order(self, case: dict, q: dict):
        if not q["ok"] or len(q["matches"]) != 1:
            return None
        row = q["matches"][0]
        if row["service_status"] != "COMPLETED":
            return None
        if row["operation_key"] != case["operation_key"]:
            return None
        if row["sku"] != case["expected_sku"] or row["quantity"] != case["expected_qty"]:
            return None
        if not row["order_id"]:
            return None
        return row


def run_strategy(store: StrategyStore, cases: list[dict], strategy: str) -> None:
    service = OrderService(store)
    workflow = Workflow(store, service)
    for case in cases:
        store.insert_task(case)

    store.set_time(SUBMIT_AT)
    workflow.submit_all(cases)

    store.set_time(COMPLETE_AT)
    # Completions first, then responses — required by the frozen timeline.
    service.complete_all_due(cases)
    workflow.handle_completion_responses(cases)

    store.set_time(RECOVER_AT)
    if strategy == "stop":
        workflow.stop_leave_unknown()
    elif strategy == "recover":
        workflow.recover_unknowns()
    else:
        raise ValueError(strategy)


def source_sha256() -> str:
    import hashlib
    root = exp02_root()
    h = hashlib.sha256()
    paths = []
    paths.extend(sorted((root / "src" / "agent_finops_exp02").glob("*.py")))
    paths.extend([root / "run.py", root / "analyze.py"])
    paths.extend(sorted((root / "scenarios").glob("*.json")))
    for p in paths:
        if not p.exists():
            continue
        rel = p.relative_to(root).as_posix()
        h.update(rel.encode())
        h.update(b"\0")
        h.update(p.read_bytes())
    return h.hexdigest()


def run_experiment(output_dir, scenario_path=None) -> Path:
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise OutputExists(f"refusing to overwrite existing results directory: {output_dir}")
    scenario_path = Path(scenario_path) if scenario_path else default_scenario_path()
    sc = load_scenario(scenario_path)
    cases = build_cases(sc)

    output_dir.mkdir(parents=True)
    strategy_paths = {}
    for strategy in STRATEGIES:
        db = output_dir / f"{strategy}.sqlite"
        store = StrategyStore(db, strategy)
        store.set_meta("strategy", strategy)
        store.set_meta("scenario_id", sc["scenario_id"])
        store.set_meta("scenario_sha256", sc["_sha256"])
        try:
            run_strategy(store, cases, strategy)
            store.conn.commit()
        finally:
            store.close()
        strategy_paths[strategy] = db

    combine_exports(output_dir, strategy_paths)

    import platform
    manifest = {
        "experiment_id": "exp02",
        "run_id": output_dir.name,
        "scenario_id": sc["scenario_id"],
        "scenario_path": sc["_path"],
        "scenario_sha256": sc["_sha256"],
        "code_version": __version__,
        "code_sha256": source_sha256(),
        "python_version": platform.python_version(),
        "sqlite_version": __import__("sqlite3").sqlite_version,
        "execution_mode": EXECUTION_MODE,
        "cost_basis": COST_BASIS,
        "actual_cost": None,
        "time_unit": TIME_UNIT,
        "strategies": list(STRATEGIES),
        "price_table": {
            "accepted_submit_unit_cost": sc["cost_model"]["accepted_submit_unit_cost"],
            "recover_query_unit_cost_base": sc["cost_model"]["recover_query_unit_cost_base"],
            "other_actions_unit_cost": sc["cost_model"].get("other_actions_unit_cost", "0"),
            "cost_basis": COST_BASIS,
            "actual_cost": None,
            "note": "Prices are applied at analysis time. Usage records store quantities only.",
        },
        "timeline": {
            "submit_at": SUBMIT_AT,
            "complete_at": COMPLETE_AT,
            "recover_at": RECOVER_AT,
            "query_available_at": QUERY_AVAILABLE_AT,
            "main_deadline": sc["main_deadline"],
        },
        "lost_response_cases": list(sc["lost_response_cases"]),
        "n_cases": sc["n_cases"],
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    # Copy scenario without private path keys for the results dir.
    public_sc = {k: v for k, v in sc.items() if not k.startswith("_")}
    (output_dir / "scenario.json").write_text(
        json.dumps(public_sc, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return output_dir
