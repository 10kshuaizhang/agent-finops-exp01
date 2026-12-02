#!/usr/bin/env python3
"""Run Agent FinOps experiment 02 (stop vs recover) and write a new results directory."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from agent_finops_exp02.cli import run_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(run_main())
