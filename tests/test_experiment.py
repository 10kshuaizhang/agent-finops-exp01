"""Tests for Agent FinOps Experiment 01 (deterministic mock phase).

Run from repo root:  python -m unittest discover -s tests -v
All experiment runs go through the real CLI/harness, so every tick is a real subprocess.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
SCEN = ROOT / "scenarios"
sys.path.insert(0, str(SRC))

from agent_finops_lab import config  # noqa: E402
from agent_finops_lab.analysis import analyze  # noqa: E402
from agent_finops_lab.services import (CallContext, IdempotencyConflict, OrderService,  # noqa: E402
                                       ServiceQueryError)
from agent_finops_lab.storage import ServiceStore  # noqa: E402


def cli(*args):
    env = dict(os.environ, PYTHONPATH=str(SRC))
    return subprocess.run([sys.executable, "-m", "agent_finops_lab", *map(str, args)], cwd=ROOT, env=env,
                          capture_output=True, text=True)


_CACHE = {}


def run_scenario(name):
    """Run a scenario once per test session into a temp results dir; return (dir, summary)."""
    if name not in _CACHE:
        tmp = Path(tempfile.mkdtemp(prefix="afl-test-"))
        out = tmp / f"{name}-test"
        cp = cli("run", "--scenario", SCEN / f"{name}.json", "--output", out)
        if cp.returncode != 0:
            raise AssertionError(f"run {name} failed ({cp.returncode}): {cp.stderr}")
        _CACHE[name] = (out, json.loads((out / "summary.json").read_text()))
    return _CACHE[name]


def events(out, variant):
    return [json.loads(l) for l in (out / variant / "events.jsonl").read_text().splitlines()]


class MainPendingScenario(unittest.TestCase):
    def setUp(self):
        self.out, self.s = run_scenario("pending_order")

    def test_counts_and_times_match_handoff_table(self):
        A, B = self.s["variants"]["A"]["measured"], self.s["variants"]["B"]["measured"]
        self.assertEqual((A["workflow_runs"], A["model_calls"], A["tool_status_checks"],
                          A["order_submit_attempts"], A["actual_orders"], A["successful_tasks"],
                          A["business_completed_at"], A["task_confirmed_at"]), (4, 4, 4, 1, 1, 1, 25, 30))
        self.assertEqual((B["workflow_runs"], B["model_calls"], B["tool_status_checks"],
                          B["order_submit_attempts"], B["actual_orders"], B["successful_tasks"],
                          B["business_completed_at"], B["task_confirmed_at"]), (4, 1, 4, 1, 1, 1, 25, 30))
        self.assertEqual(self.s["comparison"]["model_call_reduction_B_vs_A"], 0.75)
        self.assertTrue(all(self.s["auto_checks"].values()), self.s["auto_checks"])

    def test_execution_order_per_variant(self):
        for variant, first in (("A", "model_call_started"), ("B", "tool_status_requested")):
            evs = events(self.out, variant)
            t0 = [e["event_type"] for e in evs if e["virtual_time"] == 0]
            self.assertEqual(t0[1], first, f"{variant} first action at t=0")
            for t in (10, 20, 30):
                types = [e["event_type"] for e in evs if e["virtual_time"] == t]
                self.assertEqual("model_call_started" in types, variant == "A", f"{variant} model at t={t}")

    def test_every_tick_is_a_new_process_reusing_the_db(self):
        manifest = json.loads((self.out / "manifest.json").read_text())
        for v in "AB":
            ev = self.s["variants"][v]["process_evidence"]
            self.assertEqual(ev["distinct_pids"], 4)
            self.assertEqual(ev["distinct_run_ids"], 4)
            self.assertNotIn(manifest["harness_pid"], ev["run_pids"])
            starts = [e for e in events(self.out, v) if e["event_type"] == "run_started"]
            # ticks after the first load the persisted task (status before != NEW)
            self.assertEqual([json.loads(e["details_json"])["workflow_status_before"] for e in starts],
                             ["NEW", "WAITING", "WAITING", "WAITING"])
            self.assertTrue(all(json.loads(e["details_json"])["ppid"] == manifest["harness_pid"] for e in starts))

    def test_same_success_rule_and_inputs_for_both_variants(self):
        sa, sb = self.s["variants"]["A"]["success_evaluation"], self.s["variants"]["B"]["success_evaluation"]
        self.assertEqual(list(sa["checks"]), list(sb["checks"]))
        self.assertTrue(sa["success"] and sb["success"])
        self.assertEqual(self.s["variants"]["A"]["state_meta"]["scenario_sha256"],
                         self.s["variants"]["B"]["state_meta"]["scenario_sha256"])

    def test_ledger_reconciles_with_workflow_events(self):
        for v in "AB":
            rec = self.s["variants"][v]["reconciliation"]
            self.assertEqual(rec["status"], "reconciled")
            ledger = [json.loads(l) for l in (self.out / v / "model_calls.jsonl").read_text().splitlines()]
            completed = [e for e in events(self.out, v) if e["event_type"] == "model_call_completed"]
            self.assertEqual(sorted(m["model_call_id"] for m in ledger),
                             sorted(e["model_call_id"] for e in completed))
            # every ledger call is attributable to the same task/run as its workflow event
            by_id = {e["model_call_id"]: e for e in completed}
            for m in ledger:
                self.assertEqual((m["task_id"], m["run_id"]),
                                 (by_id[m["model_call_id"]]["task_id"], by_id[m["model_call_id"]]["run_id"]))

    def test_mock_cost_labels(self):
        for v in "AB":
            for line in (self.out / v / "model_calls.jsonl").read_text().splitlines():
                m = json.loads(line)
                self.assertEqual((m["execution_mode"], m["cost_basis"], m["actual_cost"]), ("mock", "unpriced", None))
            self.assertIsNone(self.s["variants"][v]["cost"]["actual_cost"])
        self.assertEqual(self.s["labels"]["time_unit"], "virtual_minute")

    def test_reanalysis_is_idempotent_and_adds_no_calls(self):
        tmp = Path(tempfile.mkdtemp(prefix="afl-reanalyze-"))
        copy = tmp / "copy"
        shutil.copytree(self.out, copy)
        analyze(copy)
        files = ["summary.json", "report.md", "A/events.jsonl", "B/events.jsonl", "A/model_calls.jsonl"]
        first = {f: (copy / f).read_bytes() for f in files}
        cp = cli("analyze", "--input", copy)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertEqual(first, {f: (copy / f).read_bytes() for f in files})
        for v in "AB":
            n = sqlite3.connect(copy / v / "service.sqlite").execute("SELECT COUNT(*) FROM model_call_ledger").fetchone()[0]
            self.assertEqual(n, self.s["variants"][v]["measured"]["model_calls"])


class FailureScenarios(unittest.TestCase):
    def test_terminal_retrigger_skips_model_and_keeps_one_success(self):
        out, s = run_scenario("terminal_retrigger")
        for v, calls in (("A", 4), ("B", 1)):
            m = s["variants"][v]["measured"]
            self.assertEqual((m["model_calls"], m["successful_tasks"], m["skipped_terminal_runs"]), (calls, 1, 1))
            t40 = [e["event_type"] for e in events(out, v) if e["virtual_time"] == 40]
            self.assertEqual(t40, ["run_started", "run_finished"])
            fin = [json.loads(e["details_json"]) for e in events(out, v)
                   if e["virtual_time"] == 40 and e["event_type"] == "run_finished"][0]
            self.assertEqual(fin["result"], "skipped_terminal")

    def test_query_failure_while_pending_keeps_unknown_and_no_new_operation(self):
        out, s = run_scenario("query_failure_pending")
        for v in "AB":
            obs = [e for e in events(out, v) if e["event_type"] == "tool_status_observed" and e["virtual_time"] == 10]
            self.assertEqual(obs[0]["status"], "UNKNOWN")
            m = s["variants"][v]["measured"]
            self.assertEqual((m["order_submit_attempts"], m["actual_orders"], m["successful_tasks"]), (1, 1, 1))
        self.assertEqual(s["variants"]["B"]["measured"]["model_calls"], 1)
        self.assertTrue(all(s["auto_checks"].values()))

    def test_query_error_is_never_treated_as_not_found(self):
        out, s = run_scenario("query_failure_initial")
        for v in "AB":
            t0 = [e for e in events(out, v) if e["virtual_time"] == 0]
            self.assertNotIn("order_submit_requested", [e["event_type"] for e in t0])
            self.assertNotIn("NOT_FOUND", [e["status"] for e in t0])
            self.assertEqual([e["status"] for e in t0 if e["event_type"] == "tool_status_observed"], ["UNKNOWN"])
            m = s["variants"][v]["measured"]
            self.assertEqual((m["actual_orders"], m["business_completed_at"], m["task_confirmed_at"]), (1, 35, 40))
        # B made no model call while the answer was unknown
        b_t0 = [e["event_type"] for e in events(out, "B") if e["virtual_time"] == 0]
        self.assertNotIn("model_call_started", b_t0)
        self.assertEqual(s["variants"]["B"]["measured"]["model_calls"], 1)

    def test_submit_accepted_but_response_lost_recovers_with_one_order(self):
        out, s = run_scenario("submit_response_lost")
        manifest = json.loads((out / "manifest.json").read_text())
        crashes = [t for t in manifest["ticks"] if t["simulated_crash"]]
        self.assertEqual([(t["variant"], t["at"], t["exit_code"]) for t in crashes], [("A", 0, 75), ("B", 0, 75)])
        for v in "AB":
            m = s["variants"][v]["measured"]
            self.assertEqual((m["actual_orders"], m["order_submit_attempts"], m["successful_tasks"],
                              m["crashed_runs"], m["task_confirmed_at"]), (1, 1, 1, 1, 30))
            t0 = [e["event_type"] for e in events(out, v) if e["virtual_time"] == 0]
            self.assertIn("order_submit_requested", t0)
            self.assertNotIn("order_submit_accepted", t0)  # response never saved locally
            t10 = [e for e in events(out, v) if e["virtual_time"] == 10 and e["event_type"] == "tool_status_observed"]
            self.assertEqual(t10[0]["status"], "PENDING")  # recovered via operation_key
        self.assertEqual(s["variants"]["B"]["measured"]["model_calls"], 1)

    def test_reconciliation_detects_ledger_rows_missing_from_log(self):
        out, s = run_scenario("crash_after_model_call")
        for v, calls in (("A", 5), ("B", 2)):
            rec = s["variants"][v]["reconciliation"]
            self.assertEqual(rec["model_calls_in_ledger"], calls)
            self.assertEqual(rec["model_call_completed_events"], calls - 1)
            self.assertEqual(len(rec["ledger_calls_without_completed_event_explained_by_crash"]), 1)
            self.assertEqual(s["variants"][v]["measured"]["model_calls"], calls)  # ledger is authoritative

    def test_unexplained_ledger_gap_is_flagged(self):
        out, _ = run_scenario("pending_order")
        tmp = Path(tempfile.mkdtemp(prefix="afl-tamper-"))
        copy = tmp / "copy"
        shutil.copytree(out, copy)
        conn = sqlite3.connect(copy / "B" / "workflow.sqlite")
        conn.execute("DELETE FROM events WHERE event_type='model_call_completed'")
        conn.commit()
        conn.close()
        s = analyze(copy)
        self.assertEqual(s["variants"]["B"]["reconciliation"]["status"], "DISCREPANCY")
        self.assertFalse(s["auto_checks"]["ledger_reconciles_with_events"])

    def test_service_failed_is_terminal_failure_for_both(self):
        _, s = run_scenario("service_failed")
        for v in "AB":
            m = s["variants"][v]["measured"]
            self.assertEqual((m["final_task_state"], m["successful_tasks"], m["actual_orders"]), ("FAILED", 0, 1))
            self.assertIsNone(s["variants"][v]["derived"]["model_calls_per_successful_task"])


class CliContract(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="afl-cli-"))

    def test_run_refuses_existing_output(self):
        out = self.tmp / "exists"
        out.mkdir()
        cp = cli("run", "--scenario", SCEN / "pending_order.json", "--output", out)
        self.assertEqual(cp.returncode, 5)
        self.assertIn("refusing to overwrite", cp.stderr)
        self.assertEqual(list(out.iterdir()), [])

    def test_tick_requires_strictly_increasing_time(self):
        sd = self.tmp / "manual-B"
        self.assertEqual(cli("tick", "--variant", "B", "--scenario", SCEN / "pending_order.json",
                             "--state-dir", sd, "--at", 10).returncode, 0)
        for at in (10, 5):
            cp = cli("tick", "--variant", "B", "--scenario", SCEN / "pending_order.json", "--state-dir", sd, "--at", at)
            self.assertEqual(cp.returncode, 3, cp.stderr)
            self.assertIn("strictly increase", cp.stderr)

    def test_tick_on_confirmed_task_returns_explicit_skip(self):
        sd = self.tmp / "manual-A"
        for at in (0, 10, 20, 30, 40):
            cp = cli("tick", "--variant", "A", "--scenario", SCEN / "pending_order.json", "--state-dir", sd, "--at", at)
            self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertEqual(json.loads(cp.stdout)["result"], "skipped_terminal")

    def test_state_dir_bound_to_variant(self):
        sd = self.tmp / "manual-X"
        cli("tick", "--variant", "A", "--scenario", SCEN / "pending_order.json", "--state-dir", sd, "--at", 0)
        cp = cli("tick", "--variant", "B", "--scenario", SCEN / "pending_order.json", "--state-dir", sd, "--at", 10)
        self.assertEqual(cp.returncode, 4)

    def test_invalid_configs_exit_nonzero_with_reason(self):
        good = json.loads((SCEN / "pending_order.json").read_text())
        cases = {
            "non_monotonic_triggers": dict(good, trigger_times=[0, 20, 10]),
            "bad_quantity": dict(good, task=dict(good["task"], quantity=0)),
            "unknown_fault": dict(good, faults={"meteor_strike_at": [0]}),
            "fault_not_on_trigger": dict(good, faults={"query_errors_at": [5]}),
            "bad_delay": dict(good, service={"completion_delay_minutes": -1}),
        }
        for name, sc in cases.items():
            p = self.tmp / f"{name}.json"
            p.write_text(json.dumps(sc))
            cp = cli("run", "--scenario", p, "--output", self.tmp / f"out-{name}")
            self.assertEqual(cp.returncode, 2, name)
            self.assertIn("invalid configuration", cp.stderr, name)
            self.assertFalse((self.tmp / f"out-{name}").exists(), name)
        p = self.tmp / "broken.json"
        p.write_text("{not json")
        self.assertEqual(cli("run", "--scenario", p, "--output", self.tmp / "o").returncode, 2)


class OrderServiceUnit(unittest.TestCase):
    def setUp(self):
        self.store = ServiceStore(Path(tempfile.mkdtemp(prefix="afl-svc-")))
        self.ctx = lambda at: CallContext(experiment_id="u", variant="B", task_id="t", run_id="r", at=at)

    def test_idempotent_submit_same_params_returns_original(self):
        svc = OrderService(self.store, completion_delay=25)
        r1 = svc.submit_order(self.ctx(0), "k1", {"sku": "S", "quantity": 1})
        r2 = svc.submit_order(self.ctx(10), "k1", {"sku": "S", "quantity": 1})
        self.assertEqual(r1["order_id"], r2["order_id"])
        self.assertTrue(r2["idempotent_replay"])
        self.assertEqual(r2["scheduled_completion_at"], 25)  # completion counts from FIRST accepted submit
        n = self.store.conn.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0]
        self.assertEqual(n, 1)

    def test_same_key_different_params_conflicts(self):
        svc = OrderService(self.store, completion_delay=25)
        svc.submit_order(self.ctx(0), "k1", {"sku": "S", "quantity": 1})
        with self.assertRaises(IdempotencyConflict):
            svc.submit_order(self.ctx(1), "k1", {"sku": "S", "quantity": 2})
        outcomes = [r[0] for r in self.store.conn.execute("SELECT outcome FROM tool_call_ledger ORDER BY seq")]
        self.assertEqual(outcomes, ["ACCEPTED", "CONFLICT"])

    def test_status_progression_and_query_error_is_logged_not_answered(self):
        svc = OrderService(self.store, completion_delay=25, query_error_times=[5])
        self.assertEqual(svc.query_status(self.ctx(0), "k1")["status"], "NOT_FOUND")
        svc.submit_order(self.ctx(0), "k1", {"sku": "S", "quantity": 1})
        with self.assertRaises(ServiceQueryError):
            svc.query_status(self.ctx(5), "k1")
        self.assertEqual(svc.query_status(self.ctx(24), "k1")["status"], "PENDING")
        self.assertEqual(svc.query_status(self.ctx(25), "k1")["status"], "COMPLETED")
        outcomes = [r[0] for r in self.store.conn.execute(
            "SELECT outcome FROM tool_call_ledger WHERE tool_name='query_order_status' ORDER BY seq")]
        self.assertEqual(outcomes, ["NOT_FOUND", "ERROR", "PENDING", "COMPLETED"])


class ShippedScenariosValid(unittest.TestCase):
    def test_all_scenarios_validate(self):
        for p in sorted(SCEN.glob("*.json")):
            config.load_scenario(p)


if __name__ == "__main__":
    unittest.main()
