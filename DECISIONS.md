# DECISIONS — choices that affect how results should be read

Status labels used below: **[fact]** = how the code behaves; **[assumption]** = chosen scenario parameter;
**[limit]** = what this design cannot show.

## Environment and layout
- **D1** Repo dir is `agent-finops-exp01` (requested by the session brief); package and CLI keep the HANDOFF
  name `agent_finops_lab`. No pre-existing repo conventions existed (new empty dir). Extra module `config.py`
  holds scenario validation. **[fact]**
- **D2** Python 3.13.5 (≥ 3.11 required), SQLite 3.46.1, stdlib only; the venv installs nothing. **[fact]**
- **D3** Results directories are committed to git (small SQLite + JSONL) so every number in a report can be
  traced to a commit. `run` refuses to overwrite a dir; re-runs use a new suffix. **[fact]**

## Measurement authority
- **D4** `model_calls` is counted from the **service-side model-call ledger** (`service.sqlite:model_call_ledger`),
  not from workflow events. The ledger row is committed inside the Mock planner *before* the workflow logs
  `model_call_completed`, so a crash can leave a ledger row with no completed event; analysis reports it as
  "ledger-only, explained by crash" when the run has no `run_finished`, otherwise as a DISCREPANCY. **[fact]**
- **D5** `tool_status_checks` and `order_submit_attempts` are counted from the service-side
  `tool_call_ledger` and must equal the per-run counts of `tool_status_requested` / `order_submit_requested`
  events. A status query that errors **counts as a check** (it was attempted and would be billed/rate-limited
  in a real system). `actual_orders` = rows in `service_requests`. **[fact]**
- **D6** Mock calls carry `execution_mode="mock"`, `cost_basis="unpriced"`, `actual_cost=NULL`,
  `input_tokens/output_tokens=NULL`. No hypothetical price estimate is produced in this round (optional in
  HANDOFF §10). **[fact]**

## Time, process and order-service model
- **D7** Virtual minutes. The service is lazy: status at time t is `PENDING` if `t < accepted_at + 25`,
  else the scenario's `final_outcome`. So `business_completed_at = scheduled_completion_at` (a simulated value)
  and is reported only if ≤ the last trigger time (analysis horizon). **[assumption: delay 25, fixed]**
- **D8** `last_tick_at` is stored in `workflow.sqlite:meta` and advanced at the **start** of a tick, before any
  external call; `--at` must be strictly greater (equal is rejected, exit 3). A crashed tick consumes its time
  slot. A state dir is bound to one experiment_id / variant / scenario hash (mismatch → exit 4). **[fact]**
- **D9** Ticks are serial: harness runs all A ticks then all B ticks, each `subprocess.run` of
  `python -m agent_finops_lab tick`. A and B have separate `workflow.sqlite` and `service.sqlite`, so order
  between variants cannot leak state. Concurrency/races are **not** tested. **[limit]**
- **D10** Wall-clock runtime is recorded separately (`run_finished.details.wall_elapsed_ms`,
  manifest `subprocess_wall_ms`) and never mixed with virtual time. **[fact]**

## Workflow semantics (identical for A and B except model-call position)
- **D11** `operation_key` comes from the scenario (`case-001/task-001/create_order#1`) and is persisted in the
  task row at creation, before any submit. Recovery after a lost response relies only on querying the service
  by this key — not on the local checkpoint. Before submitting, the task is written-ahead as `SUBMITTING`. **[fact]**
- **D12** `NOT_FOUND` is produced only by `OrderService.query_status` when no row exists. Any query exception is
  mapped to local `UNKNOWN` (`workflow_status=UNKNOWN`), the workflow waits, and neither variant submits or
  (for B) calls the model in that tick. **[fact]**
- **D13** A calls the model on every non-terminal trigger, including ticks where the query later fails
  (A pays for a plan it cannot use). B calls the model only after an authoritative `NOT_FOUND`. Both use the same
  deterministic plan; the plan's order is checked against the task input before submit (`PLAN_MISMATCH` guard,
  never triggered by the mock). **[fact]**
- **D14** On a trigger after `CONFIRMED` or `FAILED`, both variants log `run_started` + `run_finished(result=
  skipped_terminal)` and do nothing else (no model, no query). **[fact]**
- **D15** `AWAITING_CONFIRMATION` is a **derived** state in analysis (window from business completion to
  confirmation, or to the horizon if never confirmed), not a stored workflow status, because the workflow
  cannot know the order completed until it queries. **[fact]**

## Success rule
- **D16** One function, `analysis.evaluate_success`, is applied to both variants: (1) service order COMPLETED
  by the horizon, (2) exactly one order for the operation, (3) sku/quantity equal the input, (4) workflow
  `CONFIRMED` with a stored confirmation and `task_confirmed_at ≤ deadline` (deadline inclusive). The
  workflow's own check at confirm time (params match, order_id present) is the same code for A and B. **[fact]**

## Scenarios and expected values
- **D17** Expected values live in each scenario's `expected` block and were committed (commit `52e3af3`) before
  the first experiment run. `pending_order` uses the HANDOFF §6 table; all other scenarios use
  **implementer predictions** derived from the §5 rules (`expected_source` says which). Because the predictor
  and the implementer are the same, a match shows the code does what the rules say — it is not independent
  evidence that the rules are right. **[limit]**
- **D18** `query_failure_initial` (query error at t=0) and `crash_after_model_call` extend triggers to t=40 and
  deadline to 40, because the order is first accepted at t=10 and completes at t=35. Their numbers are **not**
  comparable to the main table. `terminal_retrigger` keeps deadline 30 and adds a trigger at 40. **[assumption]**
- **D19** Fault injection is keyed by virtual time and applied identically to both variants:
  `query_errors_at` (service raises, logged as `ERROR` in the tool ledger), `lose_submit_response_at`
  (`os._exit(75)` right after the service committed the order), `crash_after_model_call_at`
  (`os._exit(76)` right after the ledger row, before `model_call_completed`). The harness accepts a non-zero
  exit only when the scenario schedules that crash. **[fact]**
- **D20** Two scenarios go beyond the HANDOFF list: `crash_after_model_call` (exercises ledger-vs-log
  reconciliation) and `service_failed` (background job ends FAILED → explicit terminal failure, 0 successes,
  `model_calls_per_successful_task = null`). **[fact]**
- **D21** IDs (`run_id`, `model_call_id`, `event_id`) are random per process (uuid4), so two runs of the same
  scenario differ in IDs but not in counts; re-analysis of one results dir is byte-identical. **[fact]**
