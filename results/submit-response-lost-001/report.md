# Experiment report: `submit-response-lost-001` (submit_response_lost)

> **Simulation only.** execution_mode=`mock`, cost_basis=`unpriced`, actual_cost=`null`. All times are **virtual minutes**; wall-clock timings are code runtime only.

Scenario: Service accepts the t=0 submit but the workflow process dies before saving the response (HANDOFF §11.5). Recovery must query by the original operation_key.

## 1. Configuration

- Python 3.13.5, SQLite 3.46.1
- git commit `52e3af302dc3ed5f0bd24f1b78adef3fd4881f21` (src/scenarios dirty at run time: False); source sha256 `3e143acfd1d9c536…`
- scenario sha256 `e9918f42ab8a8eef…` (copy in `scenario.json`)
- task `task-001` operation_key `case-001/task-001/create_order#1` input 2 x SKU-RED-MUG
- triggers t=[0, 10, 20, 30], deadline t=30, order completes 25 min after first accepted submit, final outcome COMPLETED
- faults: `{"lose_submit_response_at": [0]}`
- harness: variant A all ticks, then variant B all ticks (serial; independent state dirs); harness status `completed`
- expected values source: implementer prediction derived from HANDOFF §5 rules, written before first run

## 2. Measured results (A vs B)

| metric | A expected | A measured | B expected | B measured |
|---|---:|---:|---:|---:|
| workflow_runs | 4 | 4 | 4 | 4 |
| model_calls | 4 | 4 | 1 | 1 |
| tool_status_checks | 4 | 4 | 4 | 4 |
| order_submit_attempts | 1 | 1 | 1 | 1 |
| actual_orders | 1 | 1 | 1 | 1 |
| successful_tasks | 1 | 1 | 1 | 1 |
| business_completed_at | 25 | 25 | 25 | 25 |
| task_confirmed_at | 30 | 30 | 30 | 30 |
| final_task_state | CONFIRMED | CONFIRMED | CONFIRMED | CONFIRMED |
| crashed_runs | 1 | 1 | 1 | 1 |
| skipped_terminal_runs | 0 | 0 | 0 | 0 |
| model_calls_per_successful_task | | 4.0 | | 1.0 |

Model-call reduction B vs A: **0.75** (4 → 1). Ratio holds only for this constructed scenario (fixed pending time and trigger interval). Mock calls; no tokens, latency, or price measured.

- A: AWAITING_CONFIRMATION from t=25 to t=30 (5 virtual min; closed by confirmation: True)
- B: AWAITING_CONFIRMATION from t=25 to t=30 (5 virtual min; closed by confirmation: True)

## 3. Execution timelines

### Variant A

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-23b8f74c13784a1a` | 286195 | scheduled | NEW | model -> query(NOT_FOUND) -> submit(ACCEPTED at service; response lost) -> CRASH | mc-2975cb22bf4841d6 | NOT_FOUND | 1 | CRASHED (no run_finished) | null |
| 10 | `run-54109fc60c484e74` | 286196 | scheduled | SUBMITTING | model -> query(PENDING) -> wait | mc-dc8ee0813a734a6a | PENDING | 0 | waiting | WAITING |
| 20 | `run-5deab3ab6b7b49af` | 286197 | scheduled | WAITING | model -> query(PENDING) -> wait | mc-5c2e7ae503054c09 | PENDING | 0 | waiting | WAITING |
| 30 | `run-69537a0e74534535` | 286198 | scheduled | WAITING | model -> query(COMPLETED) -> confirm | mc-9e797a71a671438e | COMPLETED | 0 | confirmed | CONFIRMED |

Why the model was called:
- t=0: A: plan is generated on every non-terminal trigger, before any state check
- t=10: A: plan is generated on every non-terminal trigger, before any state check
- t=20: A: plan is generated on every non-terminal trigger, before any state check
- t=30: A: plan is generated on every non-terminal trigger, before any state check

### Variant B

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-8de462555e584f44` | 286199 | scheduled | NEW | query(NOT_FOUND) -> model -> submit(ACCEPTED at service; response lost) -> CRASH | mc-c17671b7ec174faa | NOT_FOUND | 1 | CRASHED (no run_finished) | null |
| 10 | `run-64598b85882d4c7c` | 286200 | scheduled | SUBMITTING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 20 | `run-b9e57eb2e7204e0d` | 286201 | scheduled | WAITING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 30 | `run-49bc361eebfa449f` | 286202 | scheduled | WAITING | query(COMPLETED) -> confirm | no | COMPLETED | 0 | confirmed | CONFIRMED |

Why the model was called:
- t=0: B: service returned authoritative NOT_FOUND for operation_key

## 4. Reconciliation and checks

- A: **reconciled** — ledger model calls 4, model_call_completed events 4, ledger-only 0 (explained by crash: 0), tool-count mismatches 0, crashed runs 1
- B: **reconciled** — ledger model calls 1, model_call_completed events 1, ledger-only 0 (explained by crash: 0), tool-count mismatches 0, crashed runs 1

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
