"""Shared test helpers. Each test session runs the main scenario once into a temp dir."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

EXP02 = Path(__file__).resolve().parent.parent
SRC = EXP02 / "src"
sys.path.insert(0, str(SRC))

from agent_finops_exp02.scoring import load_raw  # noqa: E402
from agent_finops_exp02.analysis import analyze  # noqa: E402
from agent_finops_exp02.money import D, parse_decimal_list, parse_int_list  # noqa: E402


def cli(script, *args, cwd=None):
    env = dict(os.environ)
    return subprocess.run(
        [sys.executable, str(EXP02 / script), *map(str, args)],
        cwd=cwd or EXP02,
        capture_output=True,
        text=True,
    )


_CACHE = {}


def main_run():
    """Run confirmation_loss once per process into a temp results dir; return (dir, analysis)."""
    if "main" not in _CACHE:
        tmp = Path(tempfile.mkdtemp(prefix="exp02-test-"))
        out = tmp / "batch-test"
        cp = cli("run.py", "--output", out)
        if cp.returncode != 0:
            raise AssertionError(f"run failed ({cp.returncode}): {cp.stderr}\n{cp.stdout}")
        result = analyze(out, [24, 29, 30], parse_decimal_list("0,0.50,1.25,2.00"))
        _CACHE["main"] = (out, result)
    return _CACHE["main"]


def clone_raw(raw):
    return copy.deepcopy(raw)


def expected():
    return json.loads((EXP02 / "expected.json").read_text(encoding="utf-8"))
