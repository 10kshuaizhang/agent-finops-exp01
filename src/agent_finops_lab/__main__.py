"""CLI: python -m agent_finops_lab {run,analyze,tick}

Exit codes: 0 ok; 2 invalid config/arguments; 3 non-monotonic virtual time; 4 state dir mismatch;
5 refusing to overwrite results; 6 a tick subprocess failed unexpectedly; 75/76 simulated crash (tick only).
"""
from __future__ import annotations

import argparse
import json
import sys

from . import config


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m agent_finops_lab")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run A and B for a scenario (each tick = new subprocess), then analyze")
    r.add_argument("--scenario", required=True)
    r.add_argument("--output", required=True)
    a = sub.add_parser("analyze", help="(re)export JSONL and (re)build summary.json + report.md")
    a.add_argument("--input", required=True)
    t = sub.add_parser("tick", help="run ONE workflow trigger in this process")
    t.add_argument("--variant", required=True, choices=config.VARIANTS)
    t.add_argument("--scenario", required=True)
    t.add_argument("--state-dir", required=True)
    t.add_argument("--at", required=True, type=int, help="virtual time in minutes")
    t.add_argument("--experiment-id", default=None)
    t.add_argument("--trigger-reason", default="scheduled")
    args = p.parse_args(argv)

    from .experiment import OutputExists, TickFailed, run_experiment
    from .workflow import ClockError, StateMismatch, run_tick
    from .analysis import analyze

    try:
        if args.cmd == "run":
            out = run_experiment(args.scenario, args.output)
            s = analyze(out)
            print(json.dumps({"output": str(out), "auto_checks": s["auto_checks"],
                              "A": s["variants"]["A"]["measured"], "B": s["variants"]["B"]["measured"]},
                             ensure_ascii=False))
        elif args.cmd == "analyze":
            s = analyze(args.input)
            print(json.dumps({"input": args.input, "auto_checks": s["auto_checks"],
                              "A": s["variants"]["A"]["measured"], "B": s["variants"]["B"]["measured"]},
                             ensure_ascii=False))
        else:
            if args.at < 0:
                raise config.ConfigError("--at must be >= 0")
            sc = config.load_scenario(args.scenario)
            from pathlib import Path
            exp_id = args.experiment_id or f"manual-{Path(args.state_dir).resolve().name}"
            res = run_tick(state_dir=Path(args.state_dir), variant=args.variant, scenario=sc, at=args.at,
                           experiment_id=exp_id, trigger_reason=args.trigger_reason)
            print(json.dumps(res, ensure_ascii=False))
    except config.ConfigError as e:
        print(f"error: invalid configuration: {e}", file=sys.stderr)
        return 2
    except ClockError as e:
        print(f"error: {e}", file=sys.stderr)
        return 3
    except StateMismatch as e:
        print(f"error: {e}", file=sys.stderr)
        return 4
    except OutputExists as e:
        print(f"error: {e}", file=sys.stderr)
        return 5
    except TickFailed as e:
        print(f"error: {e}", file=sys.stderr)
        return 6
    return 0


if __name__ == "__main__":
    sys.exit(main())
