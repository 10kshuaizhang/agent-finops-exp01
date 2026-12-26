"""Shared test helpers."""

from __future__ import annotations

import dataclasses
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

EXP03 = Path(__file__).resolve().parent.parent
REPO = EXP03.parent
SRC = EXP03 / "src"
sys.path.insert(0, str(SRC))

from agent_finops_exp03.engine import reconcile_group  # noqa: E402
from agent_finops_exp03.pipeline import execute  # noqa: E402
from agent_finops_exp03.sources import load_archive, load_synthetic_case  # noqa: E402

SYNTHETIC = EXP03 / "fixtures" / "synthetic"
ARCHIVED_SUBSET = EXP03 / "fixtures" / "archived_mock"
ZIP_CANDIDATES = [REPO.parent / "agent-finops-exp01-results.zip", REPO / "agent-finops-exp01-results.zip"]

_CACHE = {}


def synthetic_units():
    """All synthetic units keyed by case name (one group 'main' each)."""
    if "syn" not in _CACHE:
        run = execute(None, SYNTHETIC)
        _CACHE["syn"] = {u.exp: u for u in run.units}
    return _CACHE["syn"]


def archive_run():
    """Archive reconciled from the repo's own results/ directory (same data as the zip)."""
    if "arch" not in _CACHE:
        if (REPO / "results").is_dir():
            src = REPO
        else:
            src = zip_path()
        if src is None:
            raise unittest.SkipTest("experiment 01 results not found (no ../results directory and no zip)")
        _CACHE["arch"] = execute(src, None)
    return _CACHE["arch"]


def zip_path():
    for p in ZIP_CANDIDATES:
        if p.is_file():
            return p
    return None


def cli(*args, cwd=None):
    return subprocess.run([sys.executable, str(EXP03 / "reconcile.py"), *map(str, args)],
                          cwd=cwd or EXP03, capture_output=True, text=True)


def snapshot(unit, label):
    return next(r for r in unit.results if r.snapshot == label)


def calls(result):
    return {c.call_id: c for c in result.calls}


def to_plain(result):
    """A comparable, order-independent view of a GroupResult."""
    d = dataclasses.asdict(result)
    d["calls"] = sorted(d["calls"], key=lambda c: c["call_id"])
    return d


def tmpdir():
    return Path(tempfile.mkdtemp(prefix="exp03-test-"))
