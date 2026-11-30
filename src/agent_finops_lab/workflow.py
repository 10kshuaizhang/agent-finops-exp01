"""One workflow trigger ("tick") for variant A or B.

A tick runs in its own process (the harness launches `python -m agent_finops_lab tick ...`),
loads all state from the variant's SQLite files, does one pass, and exits. Nothing is kept
in memory between ticks.

The ONLY difference between the variants is where the model call sits (HANDOFF §5):

  A: load task -> MODEL -> query status -> act on status
  B: load task -> query status -> (MODEL only if authoritative NOT_FOUND) -> act on status

Everything else -- task, tools, idempotency key, completion time, trigger times, success rule,
confirmation template -- is shared code below.
"""
from __future__ import annotations

import os
import sys
import time

from . import config
from .services import (COMPLETED, FAILED, NOT_FOUND, PENDING, CallContext, IdempotencyConflict,
                       MockPlanner, OrderService, ServiceQueryError)
from .storage import ServiceStore, WorkflowStore, canonical_json, new_id

UNKNOWN = "UNKNOWN"  # local label for "no authoritative answer"; never produced by the service

# workflow_status values (local checkpoint)
WF_NEW = "NEW"                  # task row created, nothing submitted yet
WF_SUBMITTING = "SUBMITTING"    # write-ahead: about to call submit_order with operation_key
WF_WAITING = "WAITING"          # service said PENDING (or submit accepted)
WF_UNKNOWN = "UNKNOWN"          # last status query failed; must re-check, must not resubmit blindly
WF_CONFIRMED = "CONFIRMED"      # terminal success
WF_FAILED = "FAILED"            # terminal failure
TERMINAL = {WF_CONFIRMED, WF_FAILED}

# Exit codes for simulated crashes (the harness treats these as expected when the scenario asks).
EXIT_CRASH_SUBMIT_RESPONSE_LOST = 75
EXIT_CRASH_AFTER_MODEL_CALL = 76


class ClockError(RuntimeError):
    pass


class StateMismatch(RuntimeError):
    pass


def _simulated_crash(code: int) -> None:
    # Hard exit: no finally blocks, no run_finished event, no further local writes.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


class Tick:
    def __init__(self, *, state_dir, variant, scenario, at, experiment_id, trigger_reason="scheduled"):
        if variant not in config.VARIANTS:
            raise config.ConfigError(f"variant must be one of {config.VARIANTS}, got {variant!r}")
        self.variant = variant
        self.sc = scenario
        self.at = at
        self.experiment_id = experiment_id
        self.trigger_reason = trigger_reason
        self.wf = WorkflowStore(state_dir)
        self.svc_store = ServiceStore(state_dir)
        svc_cfg = scenario["service"]
        self.service = OrderService(
            self.svc_store,
            completion_delay=svc_cfg["completion_delay_minutes"],
            final_outcome=svc_cfg.get("final_outcome", COMPLETED),
            query_error_times=scenario.get("faults", {}).get("query_errors_at", []),
        )
        self.planner = MockPlanner(self.svc_store)
        self.task_id = scenario["task"]["task_id"]
        self.task_input = config.task_input(scenario)
        self.run_id = new_id("run")
        self.ctx = CallContext(experiment_id=experiment_id, variant=variant, task_id=self.task_id,
                               run_id=self.run_id, at=at)

    # ------------------------------------------------------------------ helpers
    def emit(self, event_type, *, model_call_id=None, status=None, details=None):
        self.wf.append_event(
            experiment_id=self.experiment_id, variant=self.variant, task_id=self.task_id,
            run_id=self.run_id, virtual_time=self.at, event_type=event_type, model_call_id=model_call_id,
            operation_key=self.operation_key, status=status, details=details)

    def _check_state_dir(self):
        """Bind the state dir to one experiment/variant/scenario and enforce monotonic virtual time."""
        expected = {"experiment_id": self.experiment_id, "variant": self.variant,
                    "scenario_sha256": self.sc["_sha256"]}
        for key, value in expected.items():
            stored = self.wf.get_meta(key)
            if stored is None:
                self.wf.set_meta(key, value)
            elif stored != value:
                raise StateMismatch(f"state dir belongs to {key}={stored!r}, tick asked for {value!r}")
        last = self.wf.get_meta("last_tick_at")
        if last is not None and self.at <= int(last):
            raise ClockError(f"virtual time must strictly increase: last tick at t={last}, got --at {self.at}")
        # Advance the clock before doing anything external, so a crashed tick still consumes its time.
        self.wf.set_meta("last_tick_at", str(self.at))

    # ------------------------------------------------------------------ steps
    def call_model(self, reason: str) -> dict:
        model_call_id = new_id("mc")
        self.emit("model_call_started", model_call_id=model_call_id, details={"reason": reason})
        plan = self.planner.plan(self.ctx, model_call_id, self.task_input)  # ledger row committed here
        if config.faults_at(self.sc, "crash_after_model_call_at", self.at):
            _simulated_crash(EXIT_CRASH_AFTER_MODEL_CALL)
        self.emit("model_call_completed", model_call_id=model_call_id, status="OK", details={"plan": plan})
        return plan

    def check_status(self) -> dict:
        self.emit("tool_status_requested", details={"tool": "query_order_status"})
        try:
            obs = self.service.query_status(self.ctx, self.operation_key)
        except ServiceQueryError as e:
            # A failed query is NOT an answer. It must never be mapped to NOT_FOUND.
            obs = {"status": UNKNOWN, "error": str(e)}
        self.emit("tool_status_observed", status=obs["status"], details=obs)
        self.wf.update_task(self.task_id, self.at, last_observed_tool_status=obs["status"])
        return obs

    def submit(self, plan: dict) -> str:
        params = plan["order"]
        if params != self.task_input:
            return self.fail("PLAN_MISMATCH", {"plan_order": params, "task_input": self.task_input})
        # Write-ahead: the local checkpoint says a submit for operation_key may be in flight.
        self.wf.update_task(self.task_id, self.at, workflow_status=WF_SUBMITTING)
        self.emit("order_submit_requested", details={"params": params})
        try:
            resp = self.service.submit_order(self.ctx, self.operation_key, params)
        except IdempotencyConflict as e:
            return self.fail("IDEMPOTENCY_CONFLICT", {"error": str(e)})
        if config.faults_at(self.sc, "lose_submit_response_at", self.at):
            # Service committed the order; we die before saving its response locally.
            _simulated_crash(EXIT_CRASH_SUBMIT_RESPONSE_LOST)
        self.wf.update_task(self.task_id, self.at, workflow_status=WF_WAITING, order_id=resp["order_id"])
        self.emit("order_submit_accepted", status=resp["status"], details=resp)
        self.emit("workflow_waiting", status=WF_WAITING, details={"after": "submit_accepted"})
        return "submitted"

    def confirm(self, obs: dict) -> str:
        """Success rule applied by the workflow (identical for A and B)."""
        problems = []
        if obs.get("request_parameters") != self.task_input:
            problems.append("parameters_mismatch")
        if not obs.get("order_id"):
            problems.append("missing_order_id")
        if problems:
            return self.fail("VERIFICATION_FAILED", {"problems": problems, "observation": obs})
        confirmation = {  # deterministic confirmation template, shared by A and B
            "template": "order_confirmation_v1",
            "text": (f"Order {obs['order_id']} for {self.task_input['quantity']} x {self.task_input['sku']} "
                     f"completed at t={obs['completed_at']}; confirmed by workflow at t={self.at}."),
            "order_id": obs["order_id"],
            "business_completed_at": obs["completed_at"],
        }
        self.wf.update_task(self.task_id, self.at, workflow_status=WF_CONFIRMED, task_confirmed_at=self.at,
                            order_id=obs["order_id"], confirmation_json=canonical_json(confirmation))
        self.emit("task_confirmed", status=WF_CONFIRMED, details=confirmation)
        return "confirmed"

    def fail(self, reason: str, details: dict) -> str:
        self.wf.update_task(self.task_id, self.at, workflow_status=WF_FAILED, failure_reason=reason)
        self.emit("task_failed", status=WF_FAILED, details={"reason": reason, **details})
        return "failed"

    def wait(self, status: str, why: str) -> str:
        self.wf.update_task(self.task_id, self.at, workflow_status=status)
        self.emit("workflow_waiting", status=status, details={"reason": why})
        return "waiting" if status == WF_WAITING else "unknown"

    # ------------------------------------------------------------------ main
    def run(self) -> dict:
        t0 = time.perf_counter()
        self._check_state_dir()
        task = self.wf.get_task(self.task_id)
        if task is None:
            # operation_key comes from the scenario and is persisted BEFORE any external submit.
            task = self.wf.create_task(task_id=self.task_id, case_id=self.sc["case_id"], variant=self.variant,
                                       operation_key=self.sc["task"]["operation_key"],
                                       task_input=self.task_input, at=self.at)
        self.operation_key = task["operation_key"]
        status_before = task["workflow_status"]
        self.emit("run_started", status=status_before,
                  details={"pid": os.getpid(), "ppid": os.getppid(), "trigger_reason": self.trigger_reason,
                           "workflow_status_before": status_before})

        if status_before in TERMINAL:
            result = "skipped_terminal"
        else:
            result = self._step()

        wall_ms = round((time.perf_counter() - t0) * 1000, 3)
        final = self.wf.get_task(self.task_id)
        self.emit("run_finished", status=final["workflow_status"],
                  details={"result": result, "wall_elapsed_ms": wall_ms})
        return {"run_id": self.run_id, "pid": os.getpid(), "variant": self.variant, "at": self.at,
                "result": result, "workflow_status": final["workflow_status"], "wall_elapsed_ms": wall_ms}

    def _step(self) -> str:
        plan = None
        if self.variant == "A":
            plan = self.call_model("A: plan is generated on every non-terminal trigger, before any state check")
        obs = self.check_status()
        status = obs["status"]
        if status == NOT_FOUND:
            if self.variant == "B":
                plan = self.call_model("B: service returned authoritative NOT_FOUND for operation_key")
            return self.submit(plan)
        if status == PENDING:
            return self.wait(WF_WAITING, "service PENDING")
        if status == COMPLETED:
            return self.confirm(obs)
        if status == FAILED:
            return self.fail("SERVICE_FAILED", {"observation": obs})
        return self.wait(WF_UNKNOWN, "status query failed; will re-check by operation_key next trigger")


def run_tick(**kwargs) -> dict:
    return Tick(**kwargs).run()
