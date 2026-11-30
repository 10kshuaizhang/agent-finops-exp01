# Experiment report: `terminal-retrigger-001` (terminal_retrigger)

> **Simulation only.** execution_mode=`mock`, cost_basis=`unpriced`, actual_cost=`null`. All times are **virtual minutes**; wall-clock timings are code runtime only.

Scenario: Main timeline plus a re-trigger at t=40 after the task is CONFIRMED (HANDOFF §11.3).

## 1. Configuration

- Python 3.13.5, SQLite 3.46.1
- git commit `52e3af302dc3ed5f0bd24f1b78adef3fd4881f21` (src/scenarios dirty at run time: False); source sha256 `3e143acfd1d9c536…`
- scenario sha256 `adeef13ac86020ef…` (copy in `scenario.json`)
- task `task-001` operation_key `case-001/task-001/create_order#1` input 2 x SKU-RED-MUG
- triggers t=[0, 10, 20, 30, 40], deadline t=30, order completes 25 min after first accepted submit, final outcome COMPLETED
- faults: `{}`
- harness: variant A all ticks, then variant B all ticks (serial; independent state dirs); harness status `completed`
- expected values source: implementer prediction derived from HANDOFF §5 rules, written before first run

## 2. Measured results (A vs B)

| metric | A expected | A measured | B expected | B measured |
|---|---:|---:|---:|---:|
| workflow_runs | 5 | 5 | 5 | 5 |
| model_calls | 4 | 4 | 1 | 1 |
| tool_status_checks | 4 | 4 | 4 | 4 |
| order_submit_attempts | 1 | 1 | 1 | 1 |
| actual_orders | 1 | 1 | 1 | 1 |
| successful_tasks | 1 | 1 | 1 | 1 |
| business_completed_at | 25 | 25 | 25 | 25 |
| task_confirmed_at | 30 | 30 | 30 | 30 |
| final_task_state | CONFIRMED | CONFIRMED | CONFIRMED | CONFIRMED |
| crashed_runs | 0 | 0 | 0 | 0 |
| skipped_terminal_runs | 1 | 1 | 1 | 1 |
| model_calls_per_successful_task | | 4.0 | | 1.0 |

Model-call reduction B vs A: **0.75** (4 → 1). Ratio holds only for this constructed scenario (fixed pending time and trigger interval). Mock calls; no tokens, latency, or price measured.

- A: AWAITING_CONFIRMATION from t=25 to t=30 (5 virtual min; closed by confirmation: True)
- B: AWAITING_CONFIRMATION from t=25 to t=30 (5 virtual min; closed by confirmation: True)

## 3. Execution timelines

### Variant A

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-ed1b231c416e4a3a` | 285990 | scheduled | NEW | model -> query(NOT_FOUND) -> submit(ACCEPTED) -> wait | mc-5c857ccb415e4538 | NOT_FOUND | 1 | submitted | WAITING |
| 10 | `run-c88e8faa159d4c5a` | 285991 | scheduled | WAITING | model -> query(PENDING) -> wait | mc-e7b40bf2522e4de6 | PENDING | 0 | waiting | WAITING |
| 20 | `run-3f4653d6e4a74c69` | 285992 | scheduled | WAITING | model -> query(PENDING) -> wait | mc-8e31af689e61406c | PENDING | 0 | waiting | WAITING |
| 30 | `run-776551e7e5b345f8` | 285993 | scheduled | WAITING | model -> query(COMPLETED) -> confirm | mc-ab628330301946ba | COMPLETED | 0 | confirmed | CONFIRMED |
| 40 | `run-0c0956d831654003` | 285994 | scheduled | CONFIRMED | skip(terminal) | no | null | 0 | skipped_terminal | CONFIRMED |

Why the model was called:
- t=0: A: plan is generated on every non-terminal trigger, before any state check
- t=10: A: plan is generated on every non-terminal trigger, before any state check
- t=20: A: plan is generated on every non-terminal trigger, before any state check
- t=30: A: plan is generated on every non-terminal trigger, before any state check

### Variant B

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-b3a1dcec8f1e48bf` | 285995 | scheduled | NEW | query(NOT_FOUND) -> model -> submit(ACCEPTED) -> wait | mc-4de8ec82279e4550 | NOT_FOUND | 1 | submitted | WAITING |
| 10 | `run-54a24ac269d8432b` | 285996 | scheduled | WAITING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 20 | `run-9a6e2ac3a5b748b5` | 285997 | scheduled | WAITING | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 30 | `run-54ae5bfddb444cbb` | 285998 | scheduled | WAITING | query(COMPLETED) -> confirm | no | COMPLETED | 0 | confirmed | CONFIRMED |
| 40 | `run-3e49e0aaab454e40` | 285999 | scheduled | CONFIRMED | skip(terminal) | no | null | 0 | skipped_terminal | CONFIRMED |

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
