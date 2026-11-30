"""Scenario loading and validation. Invalid config -> ConfigError -> CLI exit code 2."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

VARIANTS = ("A", "B")
FAULT_KEYS = {
    # service.query_status raises a simulated transport/5xx error at these virtual times
    "query_errors_at",
    # workflow process dies right after the service accepted the submit, before local save
    "lose_submit_response_at",
    # workflow process dies right after the model ledger row is written, before model_call_completed
    "crash_after_model_call_at",
}
EXPECTED_KEYS = {
    "workflow_runs", "model_calls", "tool_status_checks", "order_submit_attempts", "actual_orders",
    "successful_tasks", "business_completed_at", "task_confirmed_at", "final_task_state",
    "crashed_runs", "skipped_terminal_runs",
}


class ConfigError(ValueError):
    pass


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_scenario(path) -> dict:
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"scenario file not found: {path}")
    try:
        sc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ConfigError(f"scenario is not valid JSON: {e}") from e
    validate_scenario(sc)
    sc["_path"] = str(path)
    sc["_sha256"] = file_sha256(path)
    return sc


def validate_scenario(sc) -> None:
    if not isinstance(sc, dict):
        raise ConfigError("scenario must be a JSON object")
    for key in ("scenario_id", "case_id", "task", "trigger_times", "deadline", "service"):
        if key not in sc:
            raise ConfigError(f"missing required key: {key}")
    if not isinstance(sc["scenario_id"], str) or not sc["scenario_id"]:
        raise ConfigError("scenario_id must be a non-empty string")
    if not isinstance(sc["case_id"], str) or not sc["case_id"]:
        raise ConfigError("case_id must be a non-empty string")

    task = sc["task"]
    if not isinstance(task, dict):
        raise ConfigError("task must be an object")
    for key in ("task_id", "operation_key", "sku", "quantity"):
        if key not in task:
            raise ConfigError(f"task.{key} is required")
    for key in ("task_id", "operation_key", "sku"):
        if not isinstance(task[key], str) or not task[key]:
            raise ConfigError(f"task.{key} must be a non-empty string")
    if not _is_int(task["quantity"]) or task["quantity"] <= 0:
        raise ConfigError("task.quantity must be a positive integer")

    tt = sc["trigger_times"]
    if not isinstance(tt, list) or not tt or not all(_is_int(t) and t >= 0 for t in tt):
        raise ConfigError("trigger_times must be a non-empty list of non-negative integers")
    if any(b <= a for a, b in zip(tt, tt[1:])):
        raise ConfigError("trigger_times must be strictly increasing")
    if not _is_int(sc["deadline"]) or sc["deadline"] < 0:
        raise ConfigError("deadline must be a non-negative integer")

    svc = sc["service"]
    if not isinstance(svc, dict):
        raise ConfigError("service must be an object")
    delay = svc.get("completion_delay_minutes")
    if not _is_int(delay) or delay <= 0:
        raise ConfigError("service.completion_delay_minutes must be a positive integer")
    if svc.get("final_outcome", "COMPLETED") not in ("COMPLETED", "FAILED"):
        raise ConfigError("service.final_outcome must be COMPLETED or FAILED")

    faults = sc.get("faults", {})
    if not isinstance(faults, dict):
        raise ConfigError("faults must be an object")
    unknown = set(faults) - FAULT_KEYS
    if unknown:
        raise ConfigError(f"unknown fault keys: {sorted(unknown)}")
    for key, times in faults.items():
        if not isinstance(times, list) or not all(_is_int(t) for t in times):
            raise ConfigError(f"faults.{key} must be a list of integers")
        missing = [t for t in times if t not in tt]
        if missing:
            raise ConfigError(f"faults.{key} times {missing} are not trigger times")

    expected = sc.get("expected", {})
    if not isinstance(expected, dict):
        raise ConfigError("expected must be an object")
    for v, block in expected.items():
        if v not in VARIANTS:
            raise ConfigError(f"expected has unknown variant {v!r}")
        bad = set(block) - EXPECTED_KEYS
        if bad:
            raise ConfigError(f"expected.{v} has unknown metrics {sorted(bad)}")


def faults_at(sc: dict, key: str, at: int) -> bool:
    return at in sc.get("faults", {}).get(key, [])


def task_input(sc: dict) -> dict:
    t = sc["task"]
    return {"sku": t["sku"], "quantity": t["quantity"]}
