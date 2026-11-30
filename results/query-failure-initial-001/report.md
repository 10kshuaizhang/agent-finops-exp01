# Experiment report: `query-failure-initial-001` (query_failure_initial)

> **Simulation only.** execution_mode=`mock`, cost_basis=`unpriced`, actual_cost=`null`. All times are **virtual minutes**; wall-clock timings are code runtime only.

Scenario: Status query raises a simulated 503 at t=0, before anything was submitted: the error must not be read as NOT_FOUND (HANDOFF §5, §11.4). Extra trigger t=40 so the later order can complete.

## 1. Configuration

- Python 3.13.5, SQLite 3.46.1
- git commit `52e3af302dc3ed5f0bd24f1b78adef3fd4881f21` (src/scenarios dirty at run time: False); source sha256 `3e143acfd1d9c536…`
- scenario sha256 `1dca088c72f3b27d…` (copy in `scenario.json`)
- task `task-001` operation_key `case-001/task-001/create_order#1` input 2 x SKU-RED-MUG
- triggers t=[0, 10, 20, 30, 40], deadline t=40, order completes 25 min after first accepted submit, final outcome COMPLETED
- faults: `{"query_errors_at": [0]}`
- harness: variant A all ticks, then variant B all ticks (serial; independent state dirs); harness status `completed`
- expected values source: implementer prediction derived from HANDOFF §5 rules, written before first run

## 2. Measured results (A vs B)

| metric | A expected | A measured | B expected | B measured |
|---|---:|---:|---:|---:|
| workflow_runs | 5 | 5 | 5 | 5 |
| model_calls | 5 | 5 | 1 | 1 |
| tool_status_checks | 5 | 5 | 5 | 5 |
| order_submit_attempts | 1 | 1 | 1 | 1 |
| actual_orders | 1 | 1 | 1 | 1 |
| successful_tasks | 1 | 1 | 1 | 1 |
| business_completed_at | 35 | 35 | 35 | 35 |
| task_confirmed_at | 40 | 40 | 40 | 40 |
| final_task_state | CONFIRMED | CONFIRMED | CONFIRMED | CONFIRMED |
| crashed_runs | 0 | 0 | 0 | 0 |
| skipped_terminal_runs | 0 | 0 | 0 | 0 |
| model_calls_per_successful_task | | 5.0 | | 1.0 |

Model-call reduction B vs A: **0.8** (5 → 1). Ratio holds only for this constructed scenario (fixed pending time and trigger interval). Mock calls; no tokens, latency, or price measured.

- A: AWAITING_CONFIRMATION from t=35 to t=40 (5 virtual min; closed by confirmation: True)
- B: AWAITING_CONFIRMATION from t=35 to t=40 (5 virtual min; closed by confirmation: True)

## 3. Execution timelines

### Variant A

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-163d14211b0548e6` | 286165 | scheduled | NEW | model -> query(UNKNOWN) -> wait(UNKNOWN) | mc-1c73e89b69884ac1 | UNKNOWN | 0 | unknown | UNKNOWN |
| 10 | `run-2b4a83d3383e4d50` | 286166 | scheduled | UNKNOWN | model -> query(NOT_FOUND) -> submit(ACCEPTED) -> wait | mc-b8f98d5bbfa74c88 | NOT_FOUND | 1 | submitted | WAITING |
| 20 | `run-e797ea15abc146a7` | 286167 | scheduled | WAITING | model -> query(PENDING) -> wait | mc-5c6b5fac0d9f4bb8 | PENDING | 0 | waiting | WAITING |
| 30 | `run-acde652a0f4a4f8a` | 286168 | scheduled | WAITING | model -> query(PENDING) -> wait | mc-744c465467cd4337 | PENDING | 0 | waiting | WAITING |
| 40 | `run-218597b4fc224399` | 286169 | scheduled | WAITING | model -> query(COMPLETED) -> confirm | mc-2f0e572cb8b84bef | COMPLETED | 0 | confirmed | CONFIRMED |

Why the model was called:
- t=0: A: plan is generated on every non-terminal trigger, before any state check
- t=10: A: plan is generated on every non-terminal trigger, before any state check
- t=20: A: plan is generated on every non-terminal trigger, before any state check
- t=30: A: plan is generated on every non-terminal trigger, before any state check
- t=40: A: plan is generated on every non-terminal trigger, before any state check

### Variant B

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-64b9975779984654` | 286170 | scheduled | NEW | query(UNKNOWN) -> wait(UNKNOWN) | no | UNKNOWN | 0 | unknown | UNKNOWN |
| 10 | `run-f3953b2d75f74293` | 286171 | scheduled | UNKNOWN | query(NOT_FOUND) -> model -> submit(ACCEPTED) -> wait | mc-a701a7457ede4c50 | NOT_FOUND | 1 | submitted | WAITING |
| 20 | `run-f745d852019f4c1c` | 286173 | scheduled | WAITING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 30 | `run-966c64d6c45b4746` | 286174 | scheduled | WAITING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 40 | `run-7b2cfb5f76bb42b8` | 286185 | scheduled | WAITING | query(COMPLETED) -> confirm | no | COMPLETED | 0 | confirmed | CONFIRMED |

Why the model was called:
- t=10: B: service returned authoritative NOT_FOUND for operation_key

## 4. Reconciliation and checks

- A: **reconciled** — ledger model calls 5, model_call_completed events 5, ledger-only 0 (explained by crash: 0), tool-count mismatches 0, crashed runs 0
- B: **reconciled** — ledger model calls 1, model_call_completed events 1, ledger-only 0 (explained by crash: 0), tool-count mismatches 0, crashed runs 0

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
