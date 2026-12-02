# Agent FinOps Experiment 02 — what counts as success?

Offline, **mock-only** follow-on to [experiment 01](../README.md). For the same 10 paired
synthetic orders, does cost ranking flip under two success definitions, across deadlines
and query prices?

- **stop**: submit ten orders; after two delayed completion responses are lost, leave those
  tasks `UNKNOWN`. No recover query.
- **recover**: same cases and the same constructed fault; query once per `UNKNOWN` task by
  the original operation key, and write a caller-inbox confirmation only when a matching
  completed order is found.

Two independent scorers share the same execution events and costs:

- **O(T)** — order-success: by inclusive deadline T the task corresponds to exactly one
  completed order with the expected SKU, quantity and operation key. A duplicate create is
  a failure.
- **E(T)** — end-to-end success: O(T) holds **and** the caller inbox, by T, contains a
  completion confirmation for that same correct order. A workflow “completed” log, an early
  confirm, a wrong order id, or a send-intent record is not enough.

Time is **virtual minutes**. Completions are persisted at t=25 independently of any query
(so stop’s unqueried orders are still completed in the service database). Confirmation
evidence is the virtual time a correct message is written to a simulated inbox. This
experiment uses a delayed-completion API: a normal task learns the result from the original
response and needs no extra query. Experiment 01’s pending-after-accept poll counts are not
comparable and are not reused. Strategies are named **stop** and **recover**, not A/B
(those names in experiment 01 meant planner order).

Costs are **synthetic units** applied at analysis time: each accepted submit costs 1, each
recover query costs q (success or not). `actual_cost` is null; `cost_basis=synthetic_units`.
Different prices and deadlines are recomputed from the same raw trace; the workflow is not
re-run. Nothing here measures real tokens, vendor price, or latency.

The 20% response-loss rate is a constructed counterexample, not a production estimate.
Design choices that affect interpretation: `DECISIONS.md`. Session log: `PROGRESS.md`.
Pre-registered hand calculations live in `expected.json` and are **not** read by the scorer
to fill measured metrics.

A candidate writing title for this method is *What Counts as Success? The Denominator in
Agent FinOps*.

## Setup (Python ≥ 3.11, stdlib only — no packages to install)

Commands below are run from this `exp02/` directory.

```bash
python3 --version
# optional: reuse the repo-root venv
#   source ../.venv/bin/activate
```

## Main experiment

`run.py` writes raw evidence into a new directory and then analyses it. It **refuses to
overwrite** an existing results directory (exit 5), so pick a new name per run.
`results/batch-001` is the canonical first run; use a new suffix for re-runs.

```bash
python3 run.py --output results/batch-001
python3 analyze.py --input results/batch-001 --deadlines 24,29,30 --query-prices 0,0.50,1.25,2.00
```

Outputs in `results/batch-001/`:

- `manifest.json`, `scenario.json`
- isolated `stop.sqlite` and `recover.sqlite`
- raw JSONL: `tasks.jsonl`, `service_requests.jsonl`, `service_events.jsonl`,
  `workflow_events.jsonl`, `inbox_messages.jsonl`, `usage_records.jsonl`
- derived (regenerable): `per_task.csv`, `summary.csv`, `sensitivity.csv`, `report.md`

`analyze.py` is read-only on the raw records. Re-running it may regenerate the derived
tables; the raw files must stay byte-identical. Prices are applied at analysis time from
the usage quantities (one accepted submit = 1 unit, one recover query = q units).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Exit codes

0 ok · 2 invalid configuration or arguments · 5 results directory already exists.
