#!/usr/bin/env bash
# Run every shipped scenario into fresh result dirs: results/<scenario>-<SUFFIX>
# Usage (from repo root, venv active, PYTHONPATH=src): scripts/run_all.sh 002
set -euo pipefail
SUFFIX="${1:?usage: scripts/run_all.sh <suffix, e.g. 002>}"
for s in pending_order terminal_retrigger query_failure_pending query_failure_initial \
         submit_response_lost crash_after_model_call service_failed; do
  python -m agent_finops_lab run --scenario "scenarios/$s.json" --output "results/${s//_/-}-$SUFFIX"
done
