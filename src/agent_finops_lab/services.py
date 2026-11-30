"""Simulated external world: order service and Mock planner (model).

Both write to service.sqlite, independently of the workflow checkpoint (workflow.sqlite).
Every *attempted* external call is written to a ledger here, so analysis can reconcile
what actually happened against what the workflow logged (HANDOFF §8).
"""
from __future__ import annotations

import hashlib
import json

from . import COST_BASIS, EXECUTION_MODE
from .storage import ServiceStore, canonical_json, new_id, utc_now

# Service status values. NOT_FOUND is only ever produced by OrderService.query_status when the
# service has no row for the key -- it is an authoritative answer, never a local inference.
NOT_FOUND = "NOT_FOUND"
PENDING = "PENDING"
COMPLETED = "COMPLETED"
FAILED = "FAILED"


class ServiceQueryError(RuntimeError):
    """Query did not return an authoritative answer (simulated 503/timeout)."""


class IdempotencyConflict(RuntimeError):
    """Same operation_key submitted with different parameters."""


class CallContext:
    def __init__(self, *, experiment_id, variant, task_id, run_id, at):
        self.experiment_id = experiment_id
        self.variant = variant
        self.task_id = task_id
        self.run_id = run_id
        self.at = at


class OrderService:
    def __init__(self, store: ServiceStore, *, completion_delay: int, final_outcome: str = COMPLETED,
                 query_error_times=()):
        self.store = store
        self.conn = store.conn
        self.completion_delay = completion_delay
        self.final_outcome = final_outcome
        self.query_error_times = set(query_error_times)

    # -- ledger ------------------------------------------------------------
    def _log(self, ctx: CallContext, tool_name, operation_key, outcome, details) -> str:
        tool_call_id = new_id("tool")
        self.conn.execute(
            """INSERT INTO tool_call_ledger(tool_call_id, experiment_id, variant, task_id, run_id, virtual_time,
                                            tool_name, operation_key, outcome, details_json, wall_time_utc)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (tool_call_id, ctx.experiment_id, ctx.variant, ctx.task_id, ctx.run_id, ctx.at,
             tool_name, operation_key, outcome, canonical_json(details), utc_now()),
        )
        return tool_call_id

    def _status_at(self, row, at: int) -> str:
        if at < row["scheduled_completion_at"]:
            return PENDING
        return row["final_outcome"]

    # -- tools -------------------------------------------------------------
    def query_status(self, ctx: CallContext, operation_key: str) -> dict:
        """Return the service's authoritative view of operation_key at virtual time ctx.at."""
        with self.conn:
            if ctx.at in self.query_error_times:
                self._log(ctx, "query_order_status", operation_key, "ERROR",
                          {"error": "simulated_service_unavailable", "http_status": 503})
                err = ServiceQueryError("simulated service unavailable (503)")
                pending_raise = err
            else:
                pending_raise = None
                row = self.conn.execute(
                    "SELECT * FROM service_requests WHERE operation_key=?", (operation_key,)).fetchone()
                if row is None:
                    result = {"status": NOT_FOUND, "operation_key": operation_key}
                else:
                    status = self._status_at(row, ctx.at)
                    if status != row["service_status"]:
                        self.conn.execute("UPDATE service_requests SET service_status=? WHERE operation_key=?",
                                          (status, operation_key))
                    result = {
                        "status": status,
                        "operation_key": operation_key,
                        "order_id": row["order_id"],
                        "request_parameters": json.loads(row["request_parameters"]),
                        "accepted_at": row["accepted_at"],
                        "scheduled_completion_at": row["scheduled_completion_at"],
                        "completed_at": row["scheduled_completion_at"] if status in (COMPLETED, FAILED) else None,
                    }
                self._log(ctx, "query_order_status", operation_key, result["status"], result)
        if pending_raise is not None:
            raise pending_raise
        return result

    def submit_order(self, ctx: CallContext, operation_key: str, params: dict) -> dict:
        """Idempotent create. Same key + same params -> original request; different params -> conflict."""
        params_json = canonical_json(params)
        with self.conn:
            row = self.conn.execute(
                "SELECT * FROM service_requests WHERE operation_key=?", (operation_key,)).fetchone()
            if row is not None:
                if row["request_parameters"] != params_json:
                    self._log(ctx, "submit_order", operation_key, "CONFLICT",
                              {"existing": json.loads(row["request_parameters"]), "submitted": params})
                    conflict = True
                else:
                    conflict = False
                    result = {"status": "ACCEPTED", "idempotent_replay": True, "operation_key": operation_key,
                              "order_id": row["order_id"], "accepted_at": row["accepted_at"],
                              "scheduled_completion_at": row["scheduled_completion_at"]}
                    self._log(ctx, "submit_order", operation_key, "ACCEPTED_REPLAY", result)
            else:
                conflict = False
                order_id = "ord-" + hashlib.sha256(operation_key.encode()).hexdigest()[:12]
                result = {"status": "ACCEPTED", "idempotent_replay": False, "operation_key": operation_key,
                          "order_id": order_id, "accepted_at": ctx.at,
                          "scheduled_completion_at": ctx.at + self.completion_delay}
                self.conn.execute(
                    """INSERT INTO service_requests(operation_key, request_parameters, accepted_at,
                                                    scheduled_completion_at, final_outcome, service_status, order_id)
                       VALUES(?,?,?,?,?,?,?)""",
                    (operation_key, params_json, ctx.at, ctx.at + self.completion_delay,
                     self.final_outcome, PENDING, order_id),
                )
                self._log(ctx, "submit_order", operation_key, "ACCEPTED", result)
        if conflict:
            raise IdempotencyConflict(f"operation_key {operation_key} already used with different parameters")
        return result


class MockPlanner:
    """Deterministic stand-in for an LLM planning step. Each call is one ledger row (= one 'model call')."""

    MODEL = "mock-planner-v1"
    INSTRUCTION = ("Plan how to place exactly one order for the given sku and quantity, "
                   "wait for background processing, and confirm the result.")

    def __init__(self, store: ServiceStore):
        self.conn = store.conn

    def plan(self, ctx: CallContext, model_call_id: str, task_input: dict) -> dict:
        prompt = canonical_json({"instruction": self.INSTRUCTION, "input": task_input})
        output = {
            "plan_version": 1,
            "steps": ["query_order_status", "submit_order_if_not_found", "confirm_if_completed"],
            "order": {"sku": task_input["sku"], "quantity": task_input["quantity"]},
        }
        with self.conn:
            self.conn.execute(
                """INSERT INTO model_call_ledger(model_call_id, experiment_id, variant, task_id, run_id,
                        virtual_time, model, prompt_sha256, output_json, execution_mode, cost_basis,
                        actual_cost, input_tokens, output_tokens, wall_time_utc)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL,?)""",
                (model_call_id, ctx.experiment_id, ctx.variant, ctx.task_id, ctx.run_id, ctx.at,
                 self.MODEL, hashlib.sha256(prompt.encode()).hexdigest(), canonical_json(output),
                 EXECUTION_MODE, COST_BASIS, utc_now()),
            )
        return output
