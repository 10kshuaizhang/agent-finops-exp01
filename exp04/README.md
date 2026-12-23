# EXP04 • Order delivery under timeout
Python 3 standard library. Offline local SQLite simulator with a scripted worker and virtual clock. No API keys, production data, or actual model charges.

## Reproduce
From the extracted directory run:
```sh
mkdir rerun
(cd rerun && python3 ../run.py && python3 ../verify.py)
diff tasks.csv rerun/tasks.csv
diff summary.json rerun/summary.json
```
Run verify.py without -O so Python assertions are enabled. Included database is the original run. Each task has a distinct key reused across attempts. Database uniqueness enforces at most one order per key. Logical scenarios are paired across policies; each has its own task key. No concurrency, eventual consistency, process restart or real network transport is modeled.

## Contract and observation window
One correct item, exactly one order, same order ID recorded by the simulated client by 1000 inclusive virtual ms from task start. Each task starts at zero. Continue observing through late receipt for diagnosis. No further cost-bearing operations after deadline in these fixtures. Events contain model calls, submissions, lookups, timeouts and agent completion. Orders and receipts have independent records within the same SQLite file. Fault injection raises an exception before write or after a committed write on the first attempt. Late receipt is a separate client-path delay.

## Accounting and acceptance
Per task: models × 10 + submits × 2 + lookups × 1 illustrative units. Excludes shared overhead and receipt transport. Per policy sum all task costs, divide separately by agent-reported successes, committed correct orders and correct on-time deliveries. A zero denominator means undefined. Use tasks.csv for per-task counts, IDs, flags and virtual receipt latency. summary.json is grouped totals. No production forecast or statistical inference: four deliberately selected fixtures per policy. verify.py cross-checks business receipts via SQL and asserts per-policy acceptance totals. Repeated isolated run produced byte-identical CSV and summary.

## Results
Stop: 48 units, 2 reported / 3 committed / 1 delivered. Replay: 52 units, 4 / 4 / 3. Lookup-first: 52 units, 4 / 4 / 3. All policies used one simulated model call per task. Price assumptions and selected fault mix determine the cost tie. Both recovery policies retained the initial plan; neither tests a workflow that reruns inference.

## Relationship to Experiment 02
[EXP02](../exp02/) already compared business completion with caller confirmation. EXP04 adds a pre-commit timeout and late client receipt, compares three success denominators, and contrasts idempotent replay with lookup-first recovery using the same initial plan. The virtual times, cost weights, and fixture populations differ; results are not pooled across experiments.
