"""Harness: runs every trigger of every variant as a NEW subprocess against that variant's state dir."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import COST_BASIS, EXECUTION_MODE, TIME_UNIT, __version__, config
from .storage import utc_now
from .workflow import EXIT_CRASH_AFTER_MODEL_CALL, EXIT_CRASH_SUBMIT_RESPONSE_LOST

SRC_DIR = Path(__file__).resolve().parent.parent  # .../src
PKG_DIR = Path(__file__).resolve().parent


class OutputExists(RuntimeError):
    pass


class TickFailed(RuntimeError):
    pass


def source_sha256() -> str:
    h = hashlib.sha256()
    for p in sorted(PKG_DIR.glob("*.py")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def git_revision() -> dict:
    repo = PKG_DIR.parent.parent
    try:
        rev = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                             check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--", "src", "scenarios"],
                               capture_output=True, text=True, check=True).stdout.strip() != ""
        return {"commit": rev, "src_or_scenarios_dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "src_or_scenarios_dirty": None}


def expected_crash_code(sc: dict, at: int):
    if config.faults_at(sc, "lose_submit_response_at", at):
        return EXIT_CRASH_SUBMIT_RESPONSE_LOST
    if config.faults_at(sc, "crash_after_model_call_at", at):
        return EXIT_CRASH_AFTER_MODEL_CALL
    return None


def tick_subprocess(*, variant, scenario_path, state_dir, at, experiment_id) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    cmd = [sys.executable, "-m", "agent_finops_lab", "tick", "--variant", variant, "--scenario",
           str(scenario_path), "--state-dir", str(state_dir), "--at", str(at), "--experiment-id", experiment_id]
    t0 = time.perf_counter()
    cp = subprocess.run(cmd, capture_output=True, text=True)
    wall_ms = round((time.perf_counter() - t0) * 1000, 3)
    out = None
    if cp.stdout.strip():
        try:
            out = json.loads(cp.stdout.strip().splitlines()[-1])
        except json.JSONDecodeError:
            out = None
    return {"variant": variant, "at": at, "exit_code": cp.returncode, "subprocess_wall_ms": wall_ms,
            "stdout_json": out, "stderr": cp.stderr.strip()}


def run_experiment(scenario_path, output_dir) -> Path:
    output_dir = Path(output_dir)
    if output_dir.exists():
        raise OutputExists(f"refusing to overwrite existing results directory: {output_dir}")
    sc = config.load_scenario(scenario_path)  # validate before creating anything
    output_dir.mkdir(parents=True)
    experiment_id = output_dir.name
    scenario_copy = output_dir / "scenario.json"
    shutil.copyfile(scenario_path, scenario_copy)
    assert config.file_sha256(scenario_copy) == sc["_sha256"]

    manifest = {
        "experiment_id": experiment_id,
        "scenario_id": sc["scenario_id"],
        "scenario_source_path": str(scenario_path),
        "scenario_sha256": sc["_sha256"],
        "created_at_wall_utc": utc_now(),
        "package_version": __version__,
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "sqlite_version": __import__("sqlite3").sqlite_version,
        "platform": platform.platform(),
        "git": git_revision(),
        "source_sha256": source_sha256(),
        "execution_mode": EXECUTION_MODE,
        "cost_basis": COST_BASIS,
        "time_unit": TIME_UNIT,
        "harness_pid": os.getpid(),
        "tick_order": "variant A all ticks, then variant B all ticks (serial; independent state dirs)",
        "ticks": [],
        "status": "running",
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")

    for variant in config.VARIANTS:
        state_dir = output_dir / variant
        state_dir.mkdir()
        for at in sc["trigger_times"]:
            rec = tick_subprocess(variant=variant, scenario_path=scenario_copy, state_dir=state_dir, at=at,
                                  experiment_id=experiment_id)
            crash = expected_crash_code(sc, at)
            rec["expected_exit_code"] = crash if crash is not None else 0
            rec["simulated_crash"] = crash is not None and rec["exit_code"] == crash
            manifest["ticks"].append(rec)
            if rec["exit_code"] != rec["expected_exit_code"]:
                manifest["status"] = "tick_failed"
                (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
                raise TickFailed(f"tick {variant}@{at} exit {rec['exit_code']} "
                                 f"(expected {rec['expected_exit_code']}): {rec['stderr'][-2000:]}")

    manifest["status"] = "completed"
    manifest["finished_at_wall_utc"] = utc_now()
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return output_dir
