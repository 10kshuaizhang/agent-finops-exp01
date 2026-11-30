# Experiment report: `service-failed-001` (service_failed)

> **Simulation only.** execution_mode=`mock`, cost_basis=`unpriced`, actual_cost=`null`. All times are **virtual minutes**; wall-clock timings are code runtime only.

Scenario: Extra: background processing ends FAILED at t=25; both variants must record an explicit terminal failure, no success.

## 1. Configuration

- Python 3.13.5, SQLite 3.46.1
- git commit `52e3af302dc3ed5f0bd24f1b78adef3fd4881f21` (src/scenarios dirty at run time: False); source sha256 `3e143acfd1d9c536…`
- scenario sha256 `6803ca9c3b4058ec…` (copy in `scenario.json`)
- task `task-001` operation_key `case-001/task-001/create_order#1` input 2 x SKU-RED-MUG
- triggers t=[0, 10, 20, 30], deadline t=30, order completes 25 min after first accepted submit, final outcome FAILED
- faults: `{}`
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
| successful_tasks | 0 | 0 | 0 | 0 |
| business_completed_at | null | null | null | null |
| task_confirmed_at | null | null | null | null |
| final_task_state | FAILED | FAILED | FAILED | FAILED |
| crashed_runs | 0 | 0 | 0 | 0 |
| skipped_terminal_runs | 0 | 0 | 0 | 0 |
| model_calls_per_successful_task | | null | | null |

Model-call reduction B vs A: **0.75** (4 → 1). Ratio holds only for this constructed scenario (fixed pending time and trigger interval). Mock calls; no tokens, latency, or price measured.


## 3. Execution timelines

### Variant A

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-633e0e938dfb44db` | 286223 | scheduled | NEW | model -> query(NOT_FOUND) -> submit(ACCEPTED) -> wait | mc-bad5d3541573402a | NOT_FOUND | 1 | submitted | WAITING |
| 10 | `run-d4408cff7b83489f` | 286227 | scheduled | WAITING | model -> query(PENDING) -> wait | mc-ed9e4e5b60924f62 | PENDING | 0 | waiting | WAITING |
| 20 | `run-a475861f4caf4ed3` | 286228 | scheduled | WAITING | model -> query(PENDING) -> wait | mc-aee13469d0414500 | PENDING | 0 | waiting | WAITING |
| 30 | `run-d12870ffc5f04b82` | 286229 | scheduled | WAITING | model -> query(FAILED) -> fail(SERVICE_FAILED) | mc-34838162170b4c4e | FAILED | 0 | failed | FAILED |

Why the model was called:
- t=0: A: plan is generated on every non-terminal trigger, before any state check
- t=10: A: plan is generated on every non-terminal trigger, before any state check
- t=20: A: plan is generated on every non-terminal trigger, before any state check
- t=30: A: plan is generated on every non-terminal trigger, before any state check

### Variant B

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-991a0099e7e64d71` | 286230 | scheduled | NEW | query(NOT_FOUND) -> model -> submit(ACCEPTED) -> wait | mc-614f70c1dd3d4b64 | NOT_FOUND | 1 | submitted | WAITING |
| 10 | `run-a8df7b3d6dfc4d1b` | 286231 | scheduled | WAITING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 20 | `run-18f7d1b5f35a496c` | 286232 | scheduled | WAITING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 30 | `run-6929237330aa4c97` | 286233 | scheduled | WAITING | query(FAILED) -> fail(SERVICE_FAILED) | no | FAILED | 0 | failed | FAILED |

Why the model was called:
- t=0: B: service returned authoritative NOT_FOUND for operation_key

## 4. Reconciliation and checks

- A: **reconciled** — ledger model calls 4, model_call_completed events 4, ledger-only 0 (explained by crash: 0), tool-count mismatches 0, crashed runs 0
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
