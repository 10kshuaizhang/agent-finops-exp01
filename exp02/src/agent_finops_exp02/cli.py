"""CLI helpers used by exp02/run.py and exp02/analyze.py."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import BASE_QUERY_PRICE, MAIN_DEADLINE
from .config import ConfigError, default_scenario_path, exp02_root
from .money import dec_to_str, parse_decimal_list, parse_int_list
from .simulation import OutputExists, run_experiment
from .analysis import analyze, pick_summary


def _print_main(s: dict) -> dict:
    return {
        "strategy": s["strategy"],
        "T": s["T"],
        "q": dec_to_str(s["q"]),
        "arrivals": s["arrivals"],
        "submits": dec_to_str(s["submits"]),
        "recover_queries": dec_to_str(s["recover_queries"]),
        "correctly_completed_orders": s["correctly_completed_orders"],
        "correct_inbox_receipts": s["correct_inbox_receipts"],
        "total_cost": dec_to_str(s["total_cost"]),
        "cost_per_successful_order": dec_to_str(s["cost_per_successful_order"]),
        "cost_per_confirmed_success": dec_to_str(s["cost_per_confirmed_success"]),
    }


def run_main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python3 run.py", description="Run exp02 stop/recover simulation")
    p.add_argument("--output", required=True, help="results directory (refused if it already exists)")
    p.add_argument("--scenario", default=None, help="scenario JSON (default: scenarios/confirmation_loss.json)")
    p.add_argument("--deadlines", default="24,29,30", help="passed through to the post-run analysis")
    p.add_argument("--query-prices", default="0,0.50,1.25,2.00", help="passed through to the post-run analysis")
    args = p.parse_args(argv)
    try:
        deadlines = parse_int_list(args.deadlines)
        prices = parse_decimal_list(args.query_prices)
        out = run_experiment(args.output, scenario_path=args.scenario)
        result = analyze(out, deadlines, prices)
        payload = {
            "output": str(Path(out).resolve()),
            "main_window": {
                "stop": _print_main(pick_summary(result["summary"], strategy="stop", t=MAIN_DEADLINE, q=BASE_QUERY_PRICE)),
                "recover": _print_main(pick_summary(result["summary"], strategy="recover", t=MAIN_DEADLINE, q=BASE_QUERY_PRICE)),
            },
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    except ConfigError as e:
        print(f"error: invalid configuration: {e}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"error: invalid arguments: {e}", file=sys.stderr)
        return 2
    except OutputExists as e:
        print(f"error: {e}", file=sys.stderr)
        return 5
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def analyze_main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python3 analyze.py", description="Recompute exp02 derived tables from raw records")
    p.add_argument("--input", required=True, help="existing results directory")
    p.add_argument("--deadlines", default="24,29,30")
    p.add_argument("--query-prices", default="0,0.50,1.25,2.00")
    args = p.parse_args(argv)
    try:
        deadlines = parse_int_list(args.deadlines)
        prices = parse_decimal_list(args.query_prices)
        result = analyze(args.input, deadlines, prices)
        payload = {
            "input": str(Path(args.input).resolve()),
            "deadlines": deadlines,
            "query_prices": [dec_to_str(p) for p in prices],
            "main_window": {
                "stop": _print_main(pick_summary(result["summary"], strategy="stop", t=MAIN_DEADLINE, q=BASE_QUERY_PRICE)),
                "recover": _print_main(pick_summary(result["summary"], strategy="recover", t=MAIN_DEADLINE, q=BASE_QUERY_PRICE)),
            },
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    except ConfigError as e:
        print(f"error: invalid configuration: {e}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"error: invalid arguments: {e}", file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


# silence unused import warning intent: exp02_root may be useful to callers
_ = exp02_root
