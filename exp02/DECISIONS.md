# DECISIONS — choices that affect how experiment 02 results should be read

Status labels: **[fact]** = how the code behaves; **[assumption]** = chosen scenario
parameter; **[limit]** = what this design cannot show.

## Layout and naming
- **E1** Experiment 02 lives under `exp02/` in the experiment 01 repository. Existing
  experiment 01 code, scenarios, tests and result directories are not modified by a
  successful exp02 run. **[fact]**
- **E2** Strategies are named **stop** and **recover**. Experiment 01’s A/B names referred
  to planner-call ordering and are not reused here. **[fact]**
- **E3** Python 3.13.5 (≥ 3.11 required), SQLite 3.46.1, stdlib only. **[fact]**
- **E4** Event ids, order ids, charge ids and inbox message ids are deterministic functions
  of strategy, virtual time, same-time sequence and case id. Two runs of the same code
  therefore produce byte-identical raw records and derived tables (no wall-clock fields).
  Counts, not only ids, are the scientific result. **[fact]**
- **E5** `run.py` refuses to overwrite an existing results directory (exit 5). Re-runs use
  a new suffix. **[fact]**

## Service and workflow model
- **E6** The mock API is **delayed-completion**, not experiment 01’s accept-then-pending
  model. A legal submit at t=0 is accepted immediately; the completion result is generated
  only after the service has persisted `COMPLETED` at t=25. A normal task therefore learns
  the result from the original completion response and issues no recover query. Poll counts
  from experiment 01 must not be compared with this experiment. **[assumption / limit]**
- **E7** Service completion is an explicit clock event at t=25. All ten orders per strategy
  are persisted `COMPLETED` **before** any completion response is generated. Completions do
  not depend on a later query, so stop’s unqueried case-09/case-10 orders are still
  completed in the service database. **[fact]**
- **E8** After completions are persisted, completion responses are generated for every
  case. Cases 01–08 are delivered to the workflow and then written to the inbox. Cases 09
  and 10 lose the response after service completion; the workflow only observes a timeout
  and treats the task as `UNKNOWN`. The 20% fault placement is fixed (last two cases), not
  drawn at random. **[assumption]**
- **E9** Query-by-operation-key is supported only at t≥30. recover queries once per
  `UNKNOWN` task, using the same operation key that was used at submit. It sends an inbox
  confirmation only when the query returns exactly one matching completed order (correct
  key, SKU and quantity). If the query is impossible, errors, or is ambiguous, the task
  stays `UNKNOWN`. **[fact]**
- **E10** Both strategies forbid a second order. The service rejects a second create for
  the same operation key; the workflows never attempt one in this scenario. **[fact]**
- **E11** The scorer may read service ground truth (`service_requests`). The workflow may
  learn order status only from a delivered submit/completion response or from an explicit
  query. Isolated SQLite files per strategy prevent state leak. **[fact]**
- **E12** Simulation is a single-process event-driven run (t=0, then 25, then 30). Unlike
  experiment 01, ticks are not subprocesses. Concurrency and crashes mid-transaction are
  not tested. **[limit]**
- **E13** At a shared timestamp, mutations (queries, responses, inbox writes) are recorded
  first; scoring is applied afterwards with an **inclusive** deadline (`virtual_time <= T`).
  Events at t=30 therefore appear in T=30 and must not appear in T=29. **[fact]**

## Success definitions
- **E14** O(T) requires exactly one order for the task, correct SKU, quantity and
  operation key, and `COMPLETED` at or before T. A duplicate create, a parameter mismatch,
  or a not-yet-completed order is O=0 (and therefore E=0). **[fact]**
- **E15** E(T) requires O(T) and a caller-inbox `completion_confirmation` for **that same
  order id**, written at or before T and **not earlier than** the order’s `completed_at`.
  A workflow log, a send-intent event without an inbox row, a wrong inbox order id, or an
  early confirm is not success. Each task contributes at most one success. **[fact]**
- **E16** During `UNKNOWN` the task and all costs already incurred are kept. Arrivals,
  business successes, confirmed successes and their rates are reported separately. If a
  denominator is zero, the corresponding unit cost is null and the total cost is still
  reported. **[fact]**

## Ledger and prices
- **E17** Usage records store `charge_event_id`, source event id, type, quantity and
  virtual time. Prices are applied only at analysis time. Re-export or re-analysis must
  not add billable events. Sending a response, writing the inbox, and scoring are not
  billed. **[fact]**
- **E18** Each accepted submit costs 1 synthetic unit. Each recover query costs q units,
  success or not. The base price is q=0.50. Other actions cost 0 in this simplified model.
  `actual_cost=null`, `cost_basis=synthetic_units`. C(T,q) = submits_by_T × 1 +
  recover_queries_by_T × q. **[assumption]**
- **E19** Amounts use `decimal.Decimal`. Breakpoint comparisons (including q=1.25) are
  exact; display rounding is not used for equality tests. **[fact]**
- **E20** Duplicate `charge_event_id` values cause analysis to raise
  `DuplicateChargeEventId`. Distinct query requests have distinct ids and are counted
  separately. **[fact]**

## Expected values and interpretation
- **E21** Hand-calculated expectations were written to `expected.json` before the first
  canonical run. The scorer and the metric functions in `analysis.py` do not read that
  file. The report loads it afterwards and labels expected vs measured separately.
  Because the same author wrote the hand calculation and the implementation, a match
  shows the code does what the pre-registered arithmetic says — it is not independent
  evidence that the success definitions are the right ones for production. **[limit]**
- **E22** The main-window ranking flip (T=30, q=0.50: stop cheaper on C/O, recover cheaper
  on C/E) is a constructed, recomputable counterexample. The 20% fault rate, the unit
  prices, and the business value of a confirmation have not been production-validated.
  The inbox only simulates caller receipt. **[limit]**
- **E23** Incremental cost per extra confirmation, (C_recover − C_stop) / (E_recover −
  E_stop), equals 0.50 at the base price. That is not the same quantity as the query
  price at which the two average C/E values are equal (q=1.25). **[fact]**
