# PROGRESS — Experiment 02

## Session 1 — 2026-12-02 (Asia/Shanghai, UTC+8), ~11:49–12:00

### Status
Experiment 02 deterministic offline run **implemented, executed and tested**. Pre-registered
hand calculations in `expected.json` were written before the first canonical results
directory (`results/batch-001`). Every compared expected value matched the measured
value, so there was no failing or deviant run to preserve and no fix-and-rerun cycle.

### Completed
- Environment: Python 3.13.5, SQLite 3.46.1, stdlib only. Worked inside
  `/workspace/agent-finops-exp01` without modifying experiment 01 result directories
  (128 files, sha256 manifest unchanged vs a pre-work snapshot).
- Internal brief copied to gitignored `EXP02_HANDOFF.md` at the repo root (alongside
  the already-gitignored `HANDOFF.md`). Neither file was committed or pushed.
- Code: `exp02/src/agent_finops_exp02/` (simulation, two independent scorers, read-only
  analyzer, report writer), `exp02/run.py`, `exp02/analyze.py`.
- Scenario `scenarios/confirmation_loss.json` and pre-registered `expected.json`.
- 23 unittest tests in `exp02/tests/` (acceptance, hand-calc comparison, scorer
  negatives, overwrite / re-analyze / reproduction). All passing.
- Docs: `exp02/README.md`, `exp02/DECISIONS.md` (E1–E23), this file. Short pointers
  added to the repo-root README and PROGRESS (session 1 notes left intact).
- Canonical run `results/batch-001` and reproduction `results/batch-002` (raw JSONL and
  derived CSVs byte-identical; `report.md` differs only because it embeds the run id).
- Delivery zip: `/workspace/agent-finops-exp02-results.zip` (no handoffs, no `.git`).
- Experiment 01 regression: `python3 -m unittest discover -s tests -v` from the repo
  root (23 tests, OK). No push to GitHub.

### Commands actually executed

Working directory for experiment 02 commands: `/workspace/agent-finops-exp01/exp02`.

```bash
cd /workspace/agent-finops-exp01/exp02
python3 --version                                   # 3.13.5
python3 -c "import sqlite3; print(sqlite3.sqlite_version)"   # 3.46.1

python3 run.py --output results/batch-001
python3 analyze.py --input results/batch-001 --deadlines 24,29,30 --query-prices 0,0.50,1.25,2.00
# raw and derived sha256 unchanged on a second analyze
python3 run.py --output results/batch-001           # exit 5, refused overwrite

python3 run.py --output results/batch-002           # business totals / raw JSONL / CSVs identical
python3 -m unittest discover -s tests -v            # Ran 23 tests, OK
```

Working directory for the experiment 01 regression: `/workspace/agent-finops-exp01`.

```bash
cd /workspace/agent-finops-exp01
source .venv/bin/activate
export PYTHONPATH="$PWD/src"
python3 -m unittest discover -s tests -v            # Ran 23 tests, OK
```

### Results directories
| dir | outcome |
|---|---|
| `exp02/results/batch-001` | Canonical first run. All expected-vs-measured cells match. Main window T=30 q=0.50: stop C=10, C/O=1.00, C/E=1.25; recover C=11, C/O=1.10, C/E=1.10; ranking flip. |
| `exp02/results/batch-002` | Reproduction into a fresh directory; raw JSONL and CSVs byte-identical to batch-001. |

### Acceptance
- [x] Same cases and fault config for stop and recover; operation keys stable on recover
- [x] Service ground truth: exactly 10 correct completed orders per strategy, persisted at t=25 without queries
- [x] case-09 stop: submit cost incurred, O=1, E=0; recover: one extra query and matching inbox receipt
- [x] Normal cases produce no recover queries
- [x] Main window, zero-success (T=24), deadline boundaries, and all four price tiers match the hand calc; report records no diffs
- [x] Confirmation delivered at minute 30: recover T=29 (E=0 for case-09, cost 10) differs from T=30 (E=1, cost 11)
- [x] Scorer negatives on copied traces: duplicate order / wrong SKU / wrong qty => O=E=0; corrupt inbox order id => O=1 E=0; failed recover query billed and unconfirmed; COMPLETED without inbox is not E-success
- [x] Duplicate `charge_event_id` raises; distinct query requests count separately
- [x] Re-analyze leaves raw files byte-identical; second run reproduces business totals
- [x] Experiment 01 tests still pass; original `results/*-001` and `pending-order-002` directories unchanged
- [x] HANDOFF.md / EXP02_HANDOFF.md gitignored and not in the zip; no GitHub push

### Failed / not verified
- No failed items and no measured deviations from the hand calculation.
- Not verified by design: concurrency, real models or vendor bills, production fault rates,
  the business value of a confirmation, live notification channels. See DECISIONS E12, E21, E22.

### Next session — resume here
1. Author walk of the two traces in `exp02/results/batch-001/report.md` §6 (case-01 normal,
   case-09 lost response), using the event ids in the JSONL files.
2. Decide whether a later round should vary the fault rate, add a real cost table, or turn
   the method note into the candidate article *What Counts as Success? The Denominator in
   Agent FinOps*.
3. Do not push `HANDOFF.md`, `EXP02_HANDOFF.md`, or the local `backup-with-handoff` branch.

Entry:

```bash
cd /workspace/agent-finops-exp01/exp02
python3 -m unittest discover -s tests -v
# new runs: python3 run.py --output results/batch-003
```
