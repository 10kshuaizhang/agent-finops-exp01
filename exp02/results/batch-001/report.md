# Agent FinOps Experiment 02 — report

## 1. Question and method

For the same 10 paired synthetic orders, does cost ranking flip under two success
definitions — order-success O(T) versus end-to-end success E(T) — across deadlines
and query prices?

- **stop** submits ten orders and, after two completion responses are lost, leaves
  those tasks UNKNOWN. It does not query.
- **recover** uses the same cases and fault configuration, then queries once per
  UNKNOWN task by the original operation key and writes an inbox confirmation only
  when a matching completed order is found.
- **O(T)** (inclusive): by T the task corresponds to exactly one order, with the
  expected SKU, quantity and operation key, and that order is completed. A duplicate
  create is a failure.
- **E(T)** (inclusive): O(T) holds and the caller inbox, by T, contains a completion
  confirmation for that same correct order. Early confirms, a wrong order id, or a
  send-intent log without an inbox write are not success.
- Completions are persisted at t=25 independently of any query. Confirmation evidence
  is the virtual time a correct message is written to the inbox, not a workflow log.
- Costs are synthetic units applied offline: each accepted submit costs 1, each
  recover query costs q (success or not). `actual_cost` is null;
  `cost_basis=synthetic_units`. Sending a response, writing the inbox, and scoring
  are not billed. C(T,q) = submits_by_T × 1 + recover_queries_by_T × q.
- This file labels **expected** (hand calculation, loaded from `expected.json` after
  metrics were computed) separately from **measured** (read from raw events). The
  scorer does not read expected values.

Candidate writing title: *What Counts as Success? The Denominator in Agent FinOps*.

## 2. Run identity and simulation conditions

- Run id: `batch-001`
- Scenario: `confirmation_loss` (sha256 `902d91f8a4f2c6460790c2d1c494692e15d0424b12c4a273045ccd4157d57e83`)
- Code version: `0.2.0` (sha256 `8bed1ebdd4bac0138e7a8f32a7bacbbf60d053d22848af0e5ade4888f7850033`)
- Python 3.13.5, SQLite 3.46.1
- Execution mode: `mock`; cost basis: `synthetic_units`; actual_cost: `None`
- Timeline (virtual minutes): submit t=0, complete t=25, recover/query t=30, main deadline T=30 (inclusive)
- Lost-response cases (constructed 20% fault, not a random sample): case-09, case-10
- Analysis deadlines: 24, 29, 30
- Analysis query prices q: 0, 0.5, 1.25, 2
- SKU-RED-MUG × 2; ten cases `case-01`…`case-10`; isolated state databases per strategy.
- Delayed-completion API: a normal task learns completion from the original response and issues no recover query.

## 3. Main window — expected vs measured

T=30, q=0.50.

### stop

| item | expected | measured | match |
|---|---:|---:|:---:|
| arrivals | 10 | 10 | yes |
| submits | 10 | 10 | yes |
| correctly completed orders | 10 | 10 | yes |
| recover queries | 0 | 0 | yes |
| correct inbox receipts | 8 | 8 | yes |
| synthetic total cost | 10.00 | 10.00 | yes |
| cost per successful order (C/O) | 1.00 | 1.00 | yes |
| cost per confirmed-success task (C/E) | 1.25 | 1.25 | yes |

### recover

| item | expected | measured | match |
|---|---:|---:|:---:|
| arrivals | 10 | 10 | yes |
| submits | 10 | 10 | yes |
| correctly completed orders | 10 | 10 | yes |
| recover queries | 2 | 2 | yes |
| correct inbox receipts | 10 | 10 | yes |
| synthetic total cost | 11.00 | 11.00 | yes |
| cost per successful order (C/O) | 1.10 | 1.10 | yes |
| cost per confirmed-success task (C/E) | 1.10 | 1.10 | yes |

By order-complete (C/O), stop is cheaper at the base price. By confirmed-complete
(C/E), recover is cheaper. The ranking flip comes from the meaning of the
denominator, not from a second execution. The incremental cost of each extra
confirmation is (C_recover − C_stop) / (E_recover − E_stop); that quantity is not
the same as the query price at which the two average unit costs are equal.

Measured incremental cost per extra confirmation at T=30, q=0.50: **0.50**.
Measured rankings: O(T) `stop_cheaper`, E(T) `recover_cheaper`, flip `flip`.

## 4. Price sensitivity at T=30

Unit costs are recomputed from the same raw trace. The workflow is not re-run.

| q | stop C/O | recover C/O | O ranking | stop C/E | recover C/E | E ranking | flip |
|---:|---:|---:|:---|---:|---:|:---|:---|
| 0.00 | 1.00 | 1.00 | tie | 1.25 | 1.00 | recover_cheaper | no_flip |
| 0.50 | 1.00 | 1.10 | stop_cheaper | 1.25 | 1.10 | recover_cheaper | flip |
| 1.25 | 1.00 | 1.25 | stop_cheaper | 1.25 | 1.25 | tie | no_flip |
| 2.00 | 1.00 | 1.40 | stop_cheaper | 1.25 | 1.40 | stop_cheaper | no_flip |

At q=0 the two C/O values are equal; for any q>0, stop is cheaper on the order
denominator. On the confirmed-success denominator the measured unit costs are
equal at q=1.25; at q=2.00 recover is more expensive than stop.

## 5. Deadline snapshots at q=0.50

Snapshots are filtered with an inclusive T. Events at t=30 must not appear in the
T=29 row.

| T | strategy | submits | recover queries | completed | confirmed | total cost | C/O | C/E |
|---:|:---|---:|---:|---:|---:|---:|---:|---:|
| 24 | stop | 10 | 0 | 0 | 0 | 10.00 | null | null |
| 24 | recover | 10 | 0 | 0 | 0 | 10.00 | null | null |
| 29 | stop | 10 | 0 | 10 | 8 | 10.00 | 1.00 | 1.25 |
| 29 | recover | 10 | 0 | 10 | 8 | 10.00 | 1.00 | 1.25 |
| 30 | stop | 10 | 0 | 10 | 8 | 10.00 | 1.00 | 1.25 |
| 30 | recover | 10 | 2 | 10 | 10 | 11.00 | 1.10 | 1.10 |

Recover T=29 vs T=30: confirmed 8 → 10, cost 10.00 → 11.00, queries 0 → 2.

## 6. Paired traces to walk by hand

Event ids are deterministic and can be grepped in the JSONL files. Usage rows are
the only billed events (submits and recover queries).

### case-01 — A normal order (completion response delivered at t=25)

#### stop

| t | seq | id | type | result | billed |
|---:|---:|---|---|---|---|
| 0 | 1 | `wf-stop-t0-s001-submit_requested-case-01` | workflow:submit_requested | REQUESTED |  |
| 0 | 2 | `svc-stop-t0-s002-submit_accepted-case-01` | service:submit_accepted | ACCEPTED | submit (chg-stop-t0-s003-submit-case-01) |
| 0 | 3 | `chg-stop-t0-s003-submit-case-01` | usage:submit | qty=1 | submit |
| 0 | 4 | `wf-stop-t0-s004-submit_accepted-case-01` | workflow:submit_accepted | ACCEPTED |  |
| 25 | 1 | `svc-stop-t25-s001-order_completed-case-01` | service:order_completed | COMPLETED |  |
| 25 | 11 | `svc-stop-t25-s011-completion_response_generated-case-01` | service:completion_response_generated | COMPLETED |  |
| 25 | 12 | `svc-stop-t25-s012-completion_response_delivered-case-01` | service:completion_response_delivered | DELIVERED |  |
| 25 | 13 | `wf-stop-t25-s013-response_received-case-01` | workflow:response_received | COMPLETED |  |
| 25 | 14 | `inbox-stop-t25-s014-case-01` | inbox:completion_confirmation | ord-stop-case-01 |  |
| 25 | 15 | `wf-stop-t25-s015-confirmation_delivered-case-01` | workflow:confirmation_delivered | DELIVERED |  |

- T=29: O=1, E=1, order_completed_at=25, confirmed_at=25, submits=1, queries=0. exactly one correct completed order ord-stop-case-01 at t=25; inbox confirmation inbox-stop-t25-s014-case-01 for the same order at t=25
- T=30: O=1, E=1, order_completed_at=25, confirmed_at=25, submits=1, queries=0. exactly one correct completed order ord-stop-case-01 at t=25; inbox confirmation inbox-stop-t25-s014-case-01 for the same order at t=25

#### recover

| t | seq | id | type | result | billed |
|---:|---:|---|---|---|---|
| 0 | 1 | `wf-recover-t0-s001-submit_requested-case-01` | workflow:submit_requested | REQUESTED |  |
| 0 | 2 | `svc-recover-t0-s002-submit_accepted-case-01` | service:submit_accepted | ACCEPTED | submit (chg-recover-t0-s003-submit-case-01) |
| 0 | 3 | `chg-recover-t0-s003-submit-case-01` | usage:submit | qty=1 | submit |
| 0 | 4 | `wf-recover-t0-s004-submit_accepted-case-01` | workflow:submit_accepted | ACCEPTED |  |
| 25 | 1 | `svc-recover-t25-s001-order_completed-case-01` | service:order_completed | COMPLETED |  |
| 25 | 11 | `svc-recover-t25-s011-completion_response_generated-case-01` | service:completion_response_generated | COMPLETED |  |
| 25 | 12 | `svc-recover-t25-s012-completion_response_delivered-case-01` | service:completion_response_delivered | DELIVERED |  |
| 25 | 13 | `wf-recover-t25-s013-response_received-case-01` | workflow:response_received | COMPLETED |  |
| 25 | 14 | `inbox-recover-t25-s014-case-01` | inbox:completion_confirmation | ord-recover-case-01 |  |
| 25 | 15 | `wf-recover-t25-s015-confirmation_delivered-case-01` | workflow:confirmation_delivered | DELIVERED |  |

- T=29: O=1, E=1, order_completed_at=25, confirmed_at=25, submits=1, queries=0. exactly one correct completed order ord-recover-case-01 at t=25; inbox confirmation inbox-recover-t25-s014-case-01 for the same order at t=25
- T=30: O=1, E=1, order_completed_at=25, confirmed_at=25, submits=1, queries=0. exactly one correct completed order ord-recover-case-01 at t=25; inbox confirmation inbox-recover-t25-s014-case-01 for the same order at t=25

### case-09 — A lost-response order (same fault on case-10)

#### stop

| t | seq | id | type | result | billed |
|---:|---:|---|---|---|---|
| 0 | 33 | `wf-stop-t0-s033-submit_requested-case-09` | workflow:submit_requested | REQUESTED |  |
| 0 | 34 | `svc-stop-t0-s034-submit_accepted-case-09` | service:submit_accepted | ACCEPTED | submit (chg-stop-t0-s035-submit-case-09) |
| 0 | 35 | `chg-stop-t0-s035-submit-case-09` | usage:submit | qty=1 | submit |
| 0 | 36 | `wf-stop-t0-s036-submit_accepted-case-09` | workflow:submit_accepted | ACCEPTED |  |
| 25 | 9 | `svc-stop-t25-s009-order_completed-case-09` | service:order_completed | COMPLETED |  |
| 25 | 51 | `svc-stop-t25-s051-completion_response_generated-case-09` | service:completion_response_generated | COMPLETED |  |
| 25 | 52 | `svc-stop-t25-s052-completion_response_lost-case-09` | service:completion_response_lost | LOST |  |
| 25 | 53 | `wf-stop-t25-s053-timeout_observed-case-09` | workflow:timeout_observed | TIMEOUT |  |
| 30 | 1 | `wf-stop-t30-s001-left_unknown-case-09` | workflow:left_unknown | UNKNOWN |  |

- T=29: O=1, E=0, order_completed_at=25, confirmed_at=None, submits=1, queries=0. exactly one correct completed order ord-stop-case-09 at t=25; O(T) holds but no inbox completion confirmation for this order by T (service COMPLETED is not sufficient)
- T=30: O=1, E=0, order_completed_at=25, confirmed_at=None, submits=1, queries=0. exactly one correct completed order ord-stop-case-09 at t=25; O(T) holds but no inbox completion confirmation for this order by T (service COMPLETED is not sufficient)

#### recover

| t | seq | id | type | result | billed |
|---:|---:|---|---|---|---|
| 0 | 33 | `wf-recover-t0-s033-submit_requested-case-09` | workflow:submit_requested | REQUESTED |  |
| 0 | 34 | `svc-recover-t0-s034-submit_accepted-case-09` | service:submit_accepted | ACCEPTED | submit (chg-recover-t0-s035-submit-case-09) |
| 0 | 35 | `chg-recover-t0-s035-submit-case-09` | usage:submit | qty=1 | submit |
| 0 | 36 | `wf-recover-t0-s036-submit_accepted-case-09` | workflow:submit_accepted | ACCEPTED |  |
| 25 | 9 | `svc-recover-t25-s009-order_completed-case-09` | service:order_completed | COMPLETED |  |
| 25 | 51 | `svc-recover-t25-s051-completion_response_generated-case-09` | service:completion_response_generated | COMPLETED |  |
| 25 | 52 | `svc-recover-t25-s052-completion_response_lost-case-09` | service:completion_response_lost | LOST |  |
| 25 | 53 | `wf-recover-t25-s053-timeout_observed-case-09` | workflow:timeout_observed | TIMEOUT |  |
| 30 | 1 | `wf-recover-t30-s001-recover_decision-case-09` | workflow:recover_decision | QUERY |  |
| 30 | 2 | `svc-recover-t30-s002-query_request-case-09` | service:query_request | REQUESTED | recover_query (chg-recover-t30-s004-recover_query-case-09) |
| 30 | 3 | `svc-recover-t30-s003-query_response-case-09` | service:query_response | COMPLETED |  |
| 30 | 4 | `chg-recover-t30-s004-recover_query-case-09` | usage:recover_query | qty=1 | recover_query |
| 30 | 5 | `inbox-recover-t30-s005-case-09` | inbox:completion_confirmation | ord-recover-case-09 |  |
| 30 | 6 | `wf-recover-t30-s006-confirmation_delivered-case-09` | workflow:confirmation_delivered | DELIVERED |  |

- T=29: O=1, E=0, order_completed_at=25, confirmed_at=None, submits=1, queries=0. exactly one correct completed order ord-recover-case-09 at t=25; O(T) holds but no inbox completion confirmation for this order by T (service COMPLETED is not sufficient)
- T=30: O=1, E=1, order_completed_at=25, confirmed_at=30, submits=1, queries=1. exactly one correct completed order ord-recover-case-09 at t=25; inbox confirmation inbox-recover-t30-s005-case-09 for the same order at t=30

On a normal case both strategies confirm from the delayed completion response at
t=25, so neither issues a recover query. On case-09, stop has already paid for the
accepted submit and the service has completed the order (O(30)=1), but there is no
inbox receipt (E(30)=0). recover issues one extra billed query at t=30 and, after a
matching COMPLETED result, writes the inbox confirmation (E(30)=1). T=29 still has
E=0 for both strategies on this case, because the confirmation is delivered at minute 30.

## 7. Deviations from the hand calculation

- None: every compared expected value matched the measured value.

## 8. Scope of conclusions

- The main-window ranking flip is a constructed, recomputable counterexample. It
  shows that two reasonable success definitions can change a cost ranking.
- The 20% fault rate, the unit prices, and any business value of a confirmation
  have not been validated in production.
- The inbox receipt only simulates caller receipt. It is not a live notification
  channel.
- This is a first-round offline deterministic run with a delayed-completion mock
  API. Poll counts from experiment 01 (which returned pending after accept) are
  not comparable and were not reused.
- No real model, token, latency, or vendor bill was measured. `actual_cost` is null.

## 9. Reproducing this directory

From `exp02/` (run refuses to overwrite an existing results directory):

```bash
python3 run.py --output results/batch-001
python3 analyze.py --input results/batch-001 --deadlines 24,29,30 --query-prices 0,0.5,1.25,2
python3 -m unittest discover -s tests -v
```

Re-running `analyze.py` may regenerate `per_task.csv`, `summary.csv`,
`sensitivity.csv`, and `report.md`. Raw JSONL, SQLite, `manifest.json`, and
`scenario.json` must remain byte-identical.

