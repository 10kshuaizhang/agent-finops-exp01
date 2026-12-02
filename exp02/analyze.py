#!/usr/bin/env python3
"""Recompute derived tables for an existing exp02 results directory. Raw records are not rewritten."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from agent_finops_exp02.cli import analyze_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(analyze_main())
