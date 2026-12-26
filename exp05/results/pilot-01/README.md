# One order request, four tool catalogs

[Run 51886497404](https://github.com/10kshuaizhang/agent-finops-exp01/actions/runs/51886497404) · 2026-12-26 UTC · [source](https://github.com/10kshuaizhang/agent-finops-exp01/blob/7267f24172a6c2f77eaa44b9e408601975101d3e/exp05/run.py). The downloaded ZIP matched GitHub's SHA-256 00f10760c49d40c4d4a8179653d03363dfc5c037da5e730615c3d4fb84106011.

Run `python3 audit.py` here to regenerate summary.csv from observations.jsonl without network calls. The runner scored tool name and arguments at capture time. Only Boolean scores were retained, so raw arguments cannot be independently rescored.

The same prompt and nested catalogs produced 409, 800, 1933 and 3645 prompt tokens. All 12 passed with 54 completion tokens each. Correct selection is the only quality check. No orders were placed. Model alias deepseek-flash, thinking disabled. Three randomized blocks with identical prompt, target first, shared prefixes and uncontrolled cache state. No general latency or reliability inference.

[DeepSeek USD rate card](https://api-docs.deepseek.com/quick_start/pricing/) consulted 2026-12-26. Saturday off-peak rates per million: $0.003 cached input, $0.15 uncached input and $0.60 output. Estimated total $0.001279110, no invoice reconciliation. The ten-tool group had 480 misses vs 587 for three, explaining the lower aggregate estimate. In each of the last two blocks, the smaller catalog was cheaper. Cache state was observed, not manipulated.
