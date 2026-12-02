"""Agent FinOps Experiment 02: success-definition cost ranking (deterministic offline run).

Strategies are named **stop** and **recover** (not A/B — those names in experiment 01
referred to planner ordering). Time is virtual minutes. Costs are synthetic units
applied at analysis time; actual_cost is always null.
"""

from __future__ import annotations

__version__ = "0.2.0"

EXECUTION_MODE = "mock"
COST_BASIS = "synthetic_units"
TIME_UNIT = "virtual_minute"
STRATEGIES = ("stop", "recover")

# Frozen timeline (EXP02_HANDOFF §2)
SUBMIT_AT = 0
COMPLETE_AT = 25
RECOVER_AT = 30
MAIN_DEADLINE = 30
QUERY_AVAILABLE_AT = 30

SKU = "SKU-RED-MUG"
QUANTITY = 2
N_CASES = 10
LOST_RESPONSE_CASES = ("case-09", "case-10")

CHARGE_SUBMIT = "submit"
CHARGE_RECOVER_QUERY = "recover_query"
SUBMIT_UNIT_COST = "1"
BASE_QUERY_PRICE = "0.50"

MESSAGE_COMPLETION = "completion_confirmation"
