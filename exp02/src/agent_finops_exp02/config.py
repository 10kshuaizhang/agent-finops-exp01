"""Scenario loading and case list. Invalid config -> ConfigError -> CLI exit 2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import (
    BASE_QUERY_PRICE,
    COMPLETE_AT,
    COST_BASIS,
    LOST_RESPONSE_CASES,
    MAIN_DEADLINE,
    N_CASES,
    QUANTITY,
    QUERY_AVAILABLE_AT,
    RECOVER_AT,
    SKU,
    STRATEGIES,
    SUBMIT_AT,
    SUBMIT_UNIT_COST,
)
from .money import D


class ConfigError(ValueError):
    pass


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def operation_key(case_id: str, task_id: str) -> str:
    """Stable business key. Recover queries this same key; it is never rewritten."""
    return f"{case_id}/{task_id}/create_order#1"


def case_id_for(index: int) -> str:
    return f"case-{index:02d}"


def task_id_for(index: int) -> str:
    return f"task-{index:02d}"


def build_cases(sc: dict) -> list[dict]:
    n = sc["n_cases"]
    sku = sc["sku"]
    qty = sc["quantity"]
    lost = set(sc["lost_response_cases"])
    cases = []
    for i in range(1, n + 1):
        cid = case_id_for(i)
        tid = task_id_for(i)
        cases.append({
            "case_id": cid,
            "task_id": tid,
            "operation_key": operation_key(cid, tid),
            "expected_sku": sku,
            "expected_qty": qty,
            "response_lost": cid in lost,
        })
    return cases


def load_scenario(path) -> dict:
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"scenario file not found: {path}")
    try:
        sc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ConfigError(f"scenario is not valid JSON: {e}") from e
    validate_scenario(sc)
    sc["_path"] = str(path.resolve())
    sc["_sha256"] = file_sha256(path)
    return sc


def validate_scenario(sc) -> None:
    if not isinstance(sc, dict):
        raise ConfigError("scenario must be a JSON object")
    required = (
        "scenario_id", "sku", "quantity", "n_cases", "lost_response_cases",
        "submit_at", "complete_at", "recover_at", "main_deadline",
        "query_available_at", "strategies", "cost_model",
        "default_deadlines", "default_query_prices",
    )
    for key in required:
        if key not in sc:
            raise ConfigError(f"missing required key: {key}")
    if not isinstance(sc["scenario_id"], str) or not sc["scenario_id"]:
        raise ConfigError("scenario_id must be a non-empty string")
    if sc["sku"] != SKU:
        raise ConfigError(f"sku must be {SKU} (design freeze)")
    if not isinstance(sc["quantity"], int) or isinstance(sc["quantity"], bool) or sc["quantity"] != QUANTITY:
        raise ConfigError(f"quantity must be {QUANTITY} (design freeze)")
    if sc["n_cases"] != N_CASES:
        raise ConfigError(f"n_cases must be {N_CASES} (design freeze)")
    lost = sc["lost_response_cases"]
    if list(lost) != list(LOST_RESPONSE_CASES):
        raise ConfigError(f"lost_response_cases must be {list(LOST_RESPONSE_CASES)} (design freeze)")
    if sc["submit_at"] != SUBMIT_AT or sc["complete_at"] != COMPLETE_AT or sc["recover_at"] != RECOVER_AT:
        raise ConfigError("submit_at/complete_at/recover_at do not match the frozen timeline")
    if sc["main_deadline"] != MAIN_DEADLINE or sc["query_available_at"] != QUERY_AVAILABLE_AT:
        raise ConfigError("main_deadline/query_available_at do not match the frozen timeline")
    if tuple(sc["strategies"]) != STRATEGIES:
        raise ConfigError(f"strategies must be {list(STRATEGIES)}")
    cm = sc["cost_model"]
    if not isinstance(cm, dict):
        raise ConfigError("cost_model must be an object")
    if cm.get("cost_basis") != COST_BASIS:
        raise ConfigError(f"cost_model.cost_basis must be {COST_BASIS}")
    if cm.get("actual_cost") is not None:
        raise ConfigError("cost_model.actual_cost must be null")
    if str(cm.get("accepted_submit_unit_cost")) != SUBMIT_UNIT_COST:
        raise ConfigError("accepted_submit_unit_cost must be 1")
    if str(cm.get("recover_query_unit_cost_base")) != BASE_QUERY_PRICE:
        raise ConfigError("recover_query_unit_cost_base must be 0.50")
    try:
        deadlines = [int(x) for x in sc["default_deadlines"]]
        prices = [D(x) for x in sc["default_query_prices"]]
    except Exception as e:
        raise ConfigError(f"default_deadlines/default_query_prices invalid: {e}") from e
    if not deadlines or not prices:
        raise ConfigError("default_deadlines and default_query_prices must be non-empty")
    sc["_default_deadlines"] = deadlines
    sc["_default_query_prices"] = prices


def exp02_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def default_scenario_path() -> Path:
    return exp02_root() / "scenarios" / "confirmation_loss.json"
