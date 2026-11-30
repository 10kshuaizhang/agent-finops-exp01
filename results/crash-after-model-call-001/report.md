# Experiment report: `crash-after-model-call-001` (crash_after_model_call)

> **Simulation only.** execution_mode=`mock`, cost_basis=`unpriced`, actual_cost=`null`. All times are **virtual minutes**; wall-clock timings are code runtime only.

Scenario: Extra (not in HANDOFF list): the process dies after the model ledger row is written but before the workflow logs model_call_completed, at t=0. Tests that ledger-vs-log reconciliation detects the gap.

## 1. Configuration

- Python 3.13.5, SQLite 3.46.1
- git commit `52e3af302dc3ed5f0bd24f1b78adef3fd4881f21` (src/scenarios dirty at run time: False); source sha256 `3e143acfd1d9c536…`
- scenario sha256 `8aff35d4841fc7e9…` (copy in `scenario.json`)
- task `task-001` operation_key `case-001/task-001/create_order#1` input 2 x SKU-RED-MUG
- triggers t=[0, 10, 20, 30, 40], deadline t=40, order completes 25 min after first accepted submit, final outcome COMPLETED
- faults: `{"crash_after_model_call_at": [0]}`
- harness: variant A all ticks, then variant B all ticks (serial; independent state dirs); harness status `completed`
- expected values source: implementer prediction derived from HANDOFF §5 rules, written before first run

## 2. Measured results (A vs B)

| metric | A expected | A measured | B expected | B measured |
|---|---:|---:|---:|---:|
| workflow_runs | 5 | 5 | 5 | 5 |
| model_calls | 5 | 5 | 2 | 2 |
| tool_status_checks | 4 | 4 | 5 | 5 |
| order_submit_attempts | 1 | 1 | 1 | 1 |
| actual_orders | 1 | 1 | 1 | 1 |
| successful_tasks | 1 | 1 | 1 | 1 |
| business_completed_at | 35 | 35 | 35 | 35 |
| task_confirmed_at | 40 | 40 | 40 | 40 |
| final_task_state | CONFIRMED | CONFIRMED | CONFIRMED | CONFIRMED |
| crashed_runs | 1 | 1 | 1 | 1 |
| skipped_terminal_runs | 0 | 0 | 0 | 0 |
| model_calls_per_successful_task | | 5.0 | | 2.0 |

Model-call reduction B vs A: **0.6** (5 → 2). Ratio holds only for this constructed scenario (fixed pending time and trigger interval). Mock calls; no tokens, latency, or price measured.

- A: AWAITING_CONFIRMATION from t=35 to t=40 (5 virtual min; closed by confirmation: True)
- B: AWAITING_CONFIRMATION from t=35 to t=40 (5 virtual min; closed by confirmation: True)

## 3. Execution timelines

### Variant A

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-6a179a49766a48be` | 286208 | scheduled | NEW | model[ledger-only] -> CRASH | mc-4dfff96d1154405d | null | 0 | CRASHED (no run_finished) | null |
| 10 | `run-bb58751ea5fc4b2c` | 286209 | scheduled | NEW | model -> query(NOT_FOUND) -> submit(ACCEPTED) -> wait | mc-ae73f0b731eb413a | NOT_FOUND | 1 | submitted | WAITING |
| 20 | `run-e2b27f07f1344cd6` | 286210 | scheduled | WAITING | model -> query(PENDING) -> wait | mc-eeca0ccfee014fc3 | PENDING | 0 | waiting | WAITING |
| 30 | `run-0cc93b394fb6410f` | 286211 | scheduled | WAITING | model -> query(PENDING) -> wait | mc-1fb8c961080247ff | PENDING | 0 | waiting | WAITING |
| 40 | `run-51483b91dea5416a` | 286212 | scheduled | WAITING | model -> query(COMPLETED) -> confirm | mc-61aa280d46c2457c | COMPLETED | 0 | confirmed | CONFIRMED |

Why the model was called:
- t=0: A: plan is generated on every non-terminal trigger, before any state check
- t=10: A: plan is generated on every non-terminal trigger, before any state check
- t=20: A: plan is generated on every non-terminal trigger, before any state check
- t=30: A: plan is generated on every non-terminal trigger, before any state check
- t=40: A: plan is generated on every non-terminal trigger, before any state check

### Variant B

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-eadb9e3737f649a7` | 286213 | scheduled | NEW | query(NOT_FOUND) -> model[ledger-only] -> CRASH | mc-eb8c182e95d54d81 | NOT_FOUND | 0 | CRASHED (no run_finished) | null |
| 10 | `run-053667359e5d42f1` | 286214 | scheduled | NEW | query(NOT_FOUND) -> model -> submit(ACCEPTED) -> wait | mc-a42cb522f8b6407d | NOT_FOUND | 1 | submitted | WAITING |
| 20 | `run-cabfaf37f60342c9` | 286215 | scheduled | WAITING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 30 | `run-8836ec9b289941fd` | 286216 | scheduled | WAITING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 40 | `run-d329c4a4f77d49b0` | 286217 | scheduled | WAITING | query(COMPLETED) -> confirm | no | COMPLETED | 0 | confirmed | CONFIRMED |

Why the model was called:
- t=0: B: service returned authoritative NOT_FOUND for operation_key
- t=10: B: service returned authoritative NOT_FOUND for operation_key

## 4. Reconciliation and checks

- A: **reconciled** — ledger model calls 5, model_call_completed events 4, ledger-only 1 (explained by crash: 1), tool-count mismatches 0, crashed runs 1
- B: **reconciled** — ledger model calls 2, model_call_completed events 1, ledger-only 1 (explained by crash: 1), tool-count mismatches 0, crashed runs 1

- [x] separate_state_dbs_per_variant
- [x] same_scenario_hash_both_variants
- [x] every_tick_new_process
- [x] ledger_reconciles_with_events
- [x] one_actual_order_each_variant
- [x] expected_values_match
- [x] mock_unpriced_null_cost

## 5. Deviations from expected

- None: every expected metric matched the measured value.

## 6. Conclusion boundary

- Supports (in this constructed, serial, mock scenario only): call-count differences between orderings, single-order outcome, confirmation time, cross-process state reuse via SQLite.
- Fixed by hand: trigger interval, completion delay, deadline, fault times, mock planner output.
- Not measured: tokens, price, latency of real models, output variance, SDK retries, concurrency/races, multi-operation tasks, production pending-time distributions. No P95 from n=1.
