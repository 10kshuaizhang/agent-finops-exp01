# PROGRESS

## Session 1 — 2026-11-30 (Asia/Shanghai, UTC+8), ~09:06–09:20

### Status
Experiment 01 deterministic mock phase **implemented, run and tested**. All required scenarios (HANDOFF §11
items 1–4) and the optional item 5 (submit accepted, response lost) pass; two extra scenarios added
(`crash_after_model_call`, `service_failed`). No measured value deviated from its pre-registered expected
value, so there was no failing result to preserve and no fix-and-rerun cycle in this session.

### Completed
- Environment check: Python 3.13.5, SQLite 3.46.1, git 2.47.3; `/workspace/agent-finops-exp01` did not exist
  (no prior results or repo guidance to follow). HANDOFF.md copied in (sha256 of the 565-line text recorded in
  commit `eaca4e9`).
- Code: `src/agent_finops_lab/{storage,config,services,workflow,experiment,analysis,__main__}.py`.
- Scenarios with expected values committed **before** first run (commit `52e3af3`): `scenarios/*.json`.
- 23 unittest tests (`tests/test_experiment.py`), all passing.
- README commands executed verbatim in a **fresh `git clone` + fresh venv** (`/tmp/afl-clean`, ephemeral):
  run / analyze / refuse-overwrite / run_all / manual ticks / tests — all as documented.
- Docs: README.md, DECISIONS.md (D1–D21), this file.

### Commands actually executed (repo root, `source .venv/bin/activate; export PYTHONPATH="$PWD/src"`)
```bash
python3 --version                                   # 3.13.5
python3 -m venv .venv
# smoke: manual ticks 0/10/20/30 for B into /tmp/smoke/B, then --at 30 again -> exit 3
python -m agent_finops_lab run --scenario scenarios/pending_order.json --output results/pending-order-001
python -m agent_finops_lab analyze --input results/pending-order-001        # byte-identical outputs (sha256 diff)
python -m agent_finops_lab run --scenario scenarios/pending_order.json --output results/pending-order-001   # exit 5 (refuse overwrite)
for s in terminal_retrigger query_failure_pending query_failure_initial submit_response_lost \
         crash_after_model_call service_failed; do
  python -m agent_finops_lab run --scenario scenarios/$s.json --output results/${s//_/-}-001
done
python -m unittest discover -s tests -v                                      # Ran 23 tests, OK
# clean-clone verification in /tmp/afl-clean: README setup + run pending-order-002 + analyze +
#   scripts/run_all.sh 003 + manual ticks 0..40 + repeat --at 40 (exit 3) + unittest (23 OK)
python -m agent_finops_lab run --scenario scenarios/pending_order.json --output results/pending-order-002
python -m agent_finops_lab analyze --input results/pending-order-002
python -m unittest discover -s tests                                         # Ran 23 tests, OK
```

### Results directories (in repo)
| dir | code commit | outcome |
|---|---|---|
| `results/pending-order-001` | 52e3af3 | all auto_checks true; A 4 model calls, B 1; both confirmed t=30 |
| `results/pending-order-002` | 342d2d9 | replicate via README command; identical counts |
| `results/terminal-retrigger-001` | 52e3af3 | t=40 skipped_terminal for A and B; success stays 1 |
| `results/query-failure-pending-001` | 52e3af3 | t=10 UNKNOWN; no new submit; A 4 / B 1 |
| `results/query-failure-initial-001` | 52e3af3 | t=0 UNKNOWN, no submit; order at t=10, done 35, confirmed 40; A 5 / B 1 |
| `results/submit-response-lost-001` | 52e3af3 | t=0 crash (exit 75) after service accept; recovered by key; 1 order; A 4 / B 1 |
| `results/crash-after-model-call-001` | 52e3af3 | t=0 crash (exit 76); ledger-only call detected & explained; A 5 / B 2 |
| `results/service-failed-001` | 52e3af3 | both FAILED, 0 successes, per-success metric null; A 4 / B 1 |

`src/` and `scenarios/` are unchanged between 52e3af3 and 342d2d9 (`git diff --stat` empty).

### HANDOFF §16 acceptance
- [x] Runs from README in a clean environment (fresh clone + venv)
- [x] A/B separate DBs, same scenario (hash checked per state dir)
- [x] Every tick is a new process (distinct PIDs, ppid = harness, harness PID never a run PID)
- [x] Model-call ledger reconciles with workflow events (plus tool-ledger per-run counts); tamper test shows DISCREPANCY is detected
- [x] One actual order per variant (all scenarios)
- [x] Same success rule for both (`analysis.evaluate_success`)
- [x] Counts and times match expected (no deviations)
- [x] Re-trigger after completion adds no success and no model call
- [x] Query error never becomes NOT_FOUND
- [x] Re-analysis is byte-identical and adds no calls (read-only DBs)
- [x] Mock / virtual time / unpriced labelled in ledger rows, summary.json, report.md
- [x] PROGRESS records commands, result dirs, next step

### Failed / not verified
- No failed items. Not verified by design: concurrency/races between overlapping ticks; real model
  (tokens, price, latency, output variance, SDK retries); crash *inside* a SQLite transaction; multi-operation
  tasks; author's own review of workflow.py + timelines (HANDOFF §17) is still pending.
- Expected values for non-main scenarios are implementer predictions (DECISIONS D17), not independent.

### Next session — resume here
1. Author review: `src/agent_finops_lab/workflow.py` (`Tick._step`, `check_status`, `submit`, `confirm`)
   against `results/pending-order-001/report.md` §3 timelines and `A|B/events.jsonl`.
2. Decide whether to add: concurrent-trigger experiment; variable pending time / trigger interval sweep
   (reduction ratio = f(pending/interval)); hypothetical price table (HANDOFF §10, must be labelled).
3. Real-model phase (HANDOFF §18) needs from the user first: provider/model/version, max spend, output
   validation rule, retry config, price source + date. Key via env var only.
Entry: `cd /workspace/agent-finops-exp01 && source .venv/bin/activate && export PYTHONPATH="$PWD/src" &&
python -m unittest discover -s tests -v`; new runs go to new suffixes (`scripts/run_all.sh 004`).

## Session 2 — 2026-12-02 (Asia/Shanghai, UTC+8)

Experiment 02 (success-definition cost ranking) was implemented under `exp02/` without
modifying experiment 01 result directories or the exp01 package. See `exp02/PROGRESS.md`
for commands, result directories and the next entry point. This file’s Session 1 notes
are unchanged.

## Archive reconciliation · 2026-12-26

- EXP01 and EXP02 have existing [order](results/pending-order-001/summary.json) and [confirmation](exp02/results/batch-001/summary.csv) records.
- EXP03 restored from agent-finops-exp03-results.zip, including [review-001](exp03/results/review-001/report.md), source, fixtures and tests. Archived mock ledger counts and synthetic faults are separate.
- EXP04 [task records](exp04/tasks.csv) and [summary](exp04/summary.json) use virtual time and illustrative cost units.
- EXP05 restored from EXP05-pilot.zip. [Offline request sizes](exp05/offline/summary.csv) transcribed from the original preflight. No tokens, latency, accuracy or price observations yet.

This archive update did not rerun experiments.

## Series update · 2026-12-26

EXP04 experiment and article published (author confirmed). EXP05 live provider switched to DeepSeek. Offline evidence only so far.

After EXP05 acceptance, review experiments 01–05 in sequence. For each, reconstruct the original decision, predict a trace before opening results, inspect the actual implementation and records, explain a counterexample and identify the production evidence still needed. Finish by defending a single workflow design across all five cases.

## EXP05 · 2026-12-26

[Live pilot 01](exp05/results/pilot-01/README.md) accepted for the single prompt. 12 scored selections. No order execution. Next: review EXP01–05 before further trials.
