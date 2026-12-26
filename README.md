# Agent FinOps Experiment 01 — model call vs. state check ordering

Deterministic, **mock-only** experiment (designed from an internal handoff doc, not included in this repo). Two workflow variants place one order,
wait for background processing, and confirm it:

- **A**: model call → status query → act (re-plans on every trigger)
- **B**: status query → model call only on an authoritative `NOT_FOUND` → act

Every trigger ("tick") runs in a **new subprocess** that reloads state from that variant's SQLite files.
Time is **virtual minutes**. Model calls are a Mock planner: `execution_mode=mock`, `cost_basis=unpriced`,
`actual_cost=null`. Nothing here measures real tokens, price or latency.

Layout: `src/agent_finops_lab/` (workflow.py = the A/B logic), `scenarios/*.json` (config + pre-registered
expected values), `tests/`, `results/<experiment-id>/` (manifest, per-variant SQLite + JSONL, summary.json,
report.md). Design decisions that affect interpretation: `DECISIONS.md`. Session log: `PROGRESS.md`.

## Setup (Python ≥ 3.11, stdlib only — no packages to install)

```bash
python3 --version
python3 -m venv .venv
source .venv/bin/activate
export PYTHONPATH="$PWD/src"
```

## Main experiment

`run` refuses to overwrite an existing results directory (exit 5), so pick a new name per run.
`results/pending-order-001` is the committed canonical run; use a new suffix for re-runs:

```bash
python -m agent_finops_lab run \
  --scenario scenarios/pending_order.json \
  --output results/pending-order-002
```

Re-analyse (idempotent; DBs opened read-only, outputs byte-identical on repeat):

```bash
python -m agent_finops_lab analyze --input results/pending-order-002
```

Outputs: `results/pending-order-002/{manifest.json,scenario.json,summary.json,report.md}` and
`A/`, `B/` each with `workflow.sqlite`, `service.sqlite`, `events.jsonl`, `model_calls.jsonl`,
`tool_calls.jsonl`, `service_requests.jsonl`.

## Failure scenarios (each in its own fresh state)

```bash
for s in terminal_retrigger query_failure_pending query_failure_initial submit_response_lost \
         crash_after_model_call service_failed; do
  python -m agent_finops_lab run --scenario scenarios/$s.json --output results/${s//_/-}-002
done
# or all seven at once:  scripts/run_all.sh 002
```

## Manual ticks (one process per command, same state dir)

```bash
for t in 0 10 20 30; do
  python -m agent_finops_lab tick --variant B --scenario scenarios/pending_order.json \
    --state-dir results/manual-B --at $t
done
python -m agent_finops_lab tick --variant B --scenario scenarios/pending_order.json \
  --state-dir results/manual-B --at 40      # -> "result": "skipped_terminal"
python -m agent_finops_lab tick --variant B --scenario scenarios/pending_order.json \
  --state-dir results/manual-B --at 40      # -> exit 3: virtual time must strictly increase
```

(`results/manual-*` is git-ignored.)

## Tests

```bash
python -m unittest discover -s tests -v
```

## Exit codes

0 ok · 2 invalid config/arguments · 3 non-monotonic `--at` · 4 state dir belongs to another
experiment/variant/scenario · 5 results dir exists · 6 a tick subprocess failed unexpectedly ·
75/76 simulated crash inside a tick (only when the scenario schedules it).

## Experiment 02

A follow-on offline experiment lives in [`exp02/`](exp02/). It asks whether, for the same
ten paired synthetic orders, cost ranking flips under two success definitions
(order-complete vs confirmed-complete) and across deadlines and query prices. Strategies
are named **stop** and **recover** (not A/B). See `exp02/README.md`. Experiment 01 results
and code in this directory stay as they are; run exp02 from `exp02/`.

## Experiment 03

[Reconcile model calls by task](exp03/README.md) uses archived mock traces and synthetic counterexamples. See the [original report](exp03/results/review-001/report.md) and [per-call evidence](exp03/results/review-001/by_call.csv).

## Experiment 04

[Order delivery under timeout](exp04/README.md) extends the success-definition analysis with pre-commit and post-commit failures, late client receipts, and a paired comparison of idempotent replay versus lookup-first recovery. Includes executable source, SQLite evidence and verification.

## Experiment 05 · Tool definitions

[Unused tool definitions](exp05/README.md) compares four serialized request bodies. The [size record](exp05/offline/summary.csv) reports JSON bytes only. Live mode targets DeepSeek. [DeepSeek pilot results](exp05/results/pilot-01/README.md) include metered token usage and estimated cost.
