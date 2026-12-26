# PROGRESS — Experiment 03

## Session 1 — 2026-12-15 (Asia/Shanghai, UTC+8)

### Status
Experiment 03 implemented, run and tested offline. Nothing pushed. Local commit(s) on `main` only; branch `backup-with-handoff` untouched; untracked `exp02/results/batch-002/` untouched and not committed.
`prediction.md` is a placeholder: the author writes the three predictions himself.

### Completed
- Read the handoff, experiment 02 layout, README, PROGRESS, DECISIONS; input is the experiment 01 zip, read directly (never extracted into the repo).
- Code: `exp03/src/agent_finops_exp03/` (sources, engine, pipeline, report, cli) and `exp03/reconcile.py`.
- Fixtures: seven synthetic cases (`fixtures/synthetic/`) from `fixtures/build_synthetic.py`; verbatim archived crash-scenario rows in `fixtures/archived_mock/`.
- 33 unittest tests in `exp03/tests/`, all passing, including shuffle invariance (in memory and through the CLI), duplicates, same-key conflicts, late arrival, unattributable ledger rows, missing-input handling, overwrite refusal, byte-identical re-runs, a no-hardcoding check on the source, and a check that committed fixtures equal their builder output.
- Full run committed as `results/review-001` (from the zip). Same data via the directory input produced byte-identical CSVs and report.
- Delivery zip: `/workspace/agent-finops-exp03-results.zip` (no handoff documents, no `.git`).

### Commands actually executed (from `exp03/`)
~~~bash
python3 fixtures/build_synthetic.py
python3 reconcile.py --input ../../agent-finops-exp01-results.zip --output results/review-001
python3 reconcile.py --input .. --output /tmp/exp03-dirrun      # cmp: CSV and report identical to review-001
python3 -W error::ResourceWarning -m unittest discover -s tests   # Ran 33 tests, OK
python3 -m unittest discover -s tests -v                          # Ran 33 tests, OK
~~~

### Measured (derived from raw records)
- Archive: 16 groups, S=43, C=41, L=43; crash-after-model-call-001 A 5/4/5, B 2/1/2; missing completion IDs are the A call `mc-4dfff96d1154405d` and the B call `mc-eb8c182e95d54d81`; S==L in all 16 groups; ledger.jsonl IDs equal service.sqlite IDs in 16/16.
- Synthetic: counterexample S={a,b,d}, C={b,d}, L={b,c,d} (T1 +1, T2 −1); control S=C=L={b,d}; label mismatch flagged; late arrival ledger 2 -> 3; unattributable attributed 2 / unassigned 1; duplicates and shuffles leave results unchanged; same-key conflicts quarantined.
- Nothing deviated from the handoff's baseline table, so there was no failing result to preserve.

### Limits to carry into the write-up
See `results/review-001/report.md` section 5 and `README.md` "Not covered".
- The archive has no start without a ledger record, so the "starts over-count" direction is shown only by the synthetic counterexample.
- The ledger is the simulator's own table; its completeness is assumed, not verified.

### Author checklist (not done by the assistant)
- Write `prediction.md` before reading the results.
- Walk through one over-counted call (synthetic `a`) and one under-counted call (synthetic `c`, or archived `mc-eb8c182e95d54d81`) by hand.
- Decide what, if anything, to push or publish.
