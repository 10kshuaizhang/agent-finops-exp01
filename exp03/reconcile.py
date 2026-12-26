#!/usr/bin/env python3
"""Reconcile model-call records offline (experiment 03). Run from exp03/:

    python3 reconcile.py --input ../../agent-finops-exp01-results.zip --output results/review-001
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from agent_finops_exp03.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
