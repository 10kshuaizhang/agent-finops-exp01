"""Command line: python3 reconcile.py --input <zip|dir> --output <new results dir>."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .pipeline import execute, write_outputs

EXP03 = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURES = EXP03 / "fixtures" / "synthetic"

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_INPUT_MISSING = 3
EXIT_EXISTS = 5


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="reconcile.py",
        description="Offline reconciliation of local started / local completed / ledger model-call records.",
    )
    ap.add_argument("--input", help="experiment 01 results: a .zip archive or a directory containing results/<experiment_id>/<variant>/ "
                                    "(read only). Omit to run only the synthetic fixtures.")
    ap.add_argument("--fixtures", default=str(DEFAULT_FIXTURES), help="synthetic fixtures directory (default: exp03/fixtures/synthetic)")
    ap.add_argument("--no-synthetic", action="store_true", help="skip synthetic fixtures")
    ap.add_argument("--output", required=True, help="new output directory (refuses to overwrite a non-empty one, exit 5)")
    args = ap.parse_args(argv)

    out = Path(args.output)
    if out.exists() and any(out.iterdir()):
        print(f"ERROR: output directory {out} exists and is not empty; choose a new name (exit 5)", file=sys.stderr)
        return EXIT_EXISTS
    in_path = Path(args.input) if args.input else None
    fixtures = None if args.no_synthetic else Path(args.fixtures)
    if in_path is None and fixtures is None:
        print("ERROR: nothing to do: no --input and --no-synthetic given", file=sys.stderr)
        return EXIT_USAGE

    run = execute(in_path, fixtures)
    note = "reconcile.py --input <as given in archive_input.path> --output <new dir>"
    write_outputs(run, out, note)

    for m in sorted(run.missing):
        print(f"MISSING INPUT: {m}", file=sys.stderr)
    for w in sorted(run.warnings):
        print(f"WARNING: {w}", file=sys.stderr)
    n_arch = sum(1 for u in run.units if u.source == "archived_mock")
    n_syn = sum(1 for u in run.units if u.source == "synthetic")
    print(f"reconciled {n_arch} archived_mock groups and {n_syn} synthetic groups -> {out}")
    return EXIT_INPUT_MISSING if run.missing else EXIT_OK
