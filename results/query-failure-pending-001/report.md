# Experiment report: `query-failure-pending-001` (query_failure_pending)

> **Simulation only.** execution_mode=`mock`, cost_basis=`unpriced`, actual_cost=`null`. All times are **virtual minutes**; wall-clock timings are code runtime only.

Scenario: Status query raises a simulated 503 at t=10 while the order is PENDING (HANDOFF §11.4).

## 1. Configuration

- Python 3.13.5, SQLite 3.46.1
- git commit `52e3af302dc3ed5f0bd24f1b78adef3fd4881f21` (src/scenarios dirty at run time: False); source sha256 `3e143acfd1d9c536…`
- scenario sha256 `cea4208a45ef79a7…` (copy in `scenario.json`)
- task `task-001` operation_key `case-001/task-001/create_order#1` input 2 x SKU-RED-MUG
- triggers t=[0, 10, 20, 30], deadline t=30, order completes 25 min after first accepted submit, final outcome COMPLETED
- faults: `{"query_errors_at": [10]}`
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
| crashed_runs | 0 | 0 | 0 | 0 |
| skipped_terminal_runs | 0 | 0 | 0 | 0 |
| model_calls_per_successful_task | | 4.0 | | 1.0 |

Model-call reduction B vs A: **0.75** (4 → 1). Ratio holds only for this constructed scenario (fixed pending time and trigger interval). Mock calls; no tokens, latency, or price measured.

- A: AWAITING_CONFIRMATION from t=25 to t=30 (5 virtual min; closed by confirmation: True)
- B: AWAITING_CONFIRMATION from t=25 to t=30 (5 virtual min; closed by confirmation: True)

## 3. Execution timelines

### Variant A

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-575bc4cd678041df` | 286005 | scheduled | NEW | model -> query(NOT_FOUND) -> submit(ACCEPTED) -> wait | mc-53fa3fef37b347e5 | NOT_FOUND | 1 | submitted | WAITING |
| 10 | `run-d872bf2d432e40d3` | 286006 | scheduled | WAITING | model -> query(UNKNOWN) -> wait(UNKNOWN) | mc-c0c4fcbe7cf349ec | UNKNOWN | 0 | unknown | UNKNOWN |
| 20 | `run-f07f46eebee84d66` | 286007 | scheduled | UNKNOWN | model -> query(PENDING) -> wait | mc-ebdff1278cc248cf | PENDING | 0 | waiting | WAITING |
| 30 | `run-9c33971097e24889` | 286008 | scheduled | WAITING | model -> query(COMPLETED) -> confirm | mc-b643b3183e994900 | COMPLETED | 0 | confirmed | CONFIRMED |

Why the model was called:
- t=0: A: plan is generated on every non-terminal trigger, before any state check
- t=10: A: plan is generated on every non-terminal trigger, before any state check
- t=20: A: plan is generated on every non-terminal trigger, before any state check
- t=30: A: plan is generated on every non-terminal trigger, before any state check

### Variant B

| t | run_id | pid | trigger | status before | actions | model call | query→ | submits | result | status after |
|---:|---|---:|---|---|---|---|---|---:|---|---|
| 0 | `run-5e4d313f92ec40fb` | 286009 | scheduled | NEW | query(NOT_FOUND) -> model -> submit(ACCEPTED) -> wait | mc-67a225d065f045c7 | NOT_FOUND | 1 | submitted | WAITING |
| 10 | `run-7d10f489852d4fb1` | 286010 | scheduled | WAITING | query(UNKNOWN) -> wait(UNKNOWN) | no | UNKNOWN | 0 | unknown | UNKNOWN |
| 20 | `run-5f5c634d455c4b24` | 286053 | scheduled | UNKNOWN | query(PENDING) -> wait | no | PENDING | 0 | waiting | WAITING |
| 30 | `run-4621659d9ff24c23` | 286116 | scheduled | WAITING | query(COMPLETED) -> confirm | no | COMPLETED | 0 | confirmed | CONFIRMED |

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
