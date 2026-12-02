"""Acceptance checks for the main confirmation_loss run."""

from __future__ import annotations

import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

from support import EXP02, cli, clone_raw, expected, main_run
from agent_finops_exp02.analysis import pick_summary, raw_fingerprints
from agent_finops_exp02.money import D
from agent_finops_exp02.scoring import load_raw, score_task


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SharedCasesAndKeys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, cls.result = main_run()
        cls.raw = cls.result["raw"]

    def test_same_cases_and_fault_config(self):
        stop = [t for t in self.raw["tasks"] if t["strategy"] == "stop"]
        rec = [t for t in self.raw["tasks"] if t["strategy"] == "recover"]
        self.assertEqual([t["case_id"] for t in stop], [t["case_id"] for t in rec])
        self.assertEqual([t["operation_key"] for t in stop], [t["operation_key"] for t in rec])
        self.assertEqual([t["expected_sku"] for t in stop], ["SKU-RED-MUG"] * 10)
        self.assertEqual([t["expected_qty"] for t in rec], [2] * 10)
        lost_stop = [t["case_id"] for t in stop if t["response_lost"]]
        lost_rec = [t["case_id"] for t in rec if t["response_lost"]]
        self.assertEqual(lost_stop, ["case-09", "case-10"])
        self.assertEqual(lost_rec, ["case-09", "case-10"])

    def test_operation_keys_stable_and_used_on_recover(self):
        rec_tasks = {t["case_id"]: t for t in self.raw["tasks"] if t["strategy"] == "recover"}
        queries = [e for e in self.raw["service_events"]
                   if e["strategy"] == "recover" and e["event_type"] == "query_request"]
        self.assertEqual(len(queries), 2)
        for q in queries:
            self.assertEqual(q["operation_key"], rec_tasks[q["case_id"]]["operation_key"])
            self.assertTrue(q["operation_key"].startswith(q["case_id"] + "/"))

    def test_exactly_ten_correct_completed_orders_per_strategy(self):
        for strategy in ("stop", "recover"):
            reqs = [r for r in self.raw["service_requests"] if r["strategy"] == strategy]
            self.assertEqual(len(reqs), 10, strategy)
            for r in reqs:
                self.assertEqual(r["service_status"], "COMPLETED")
                self.assertEqual(r["completed_at"], 25)
                self.assertEqual(r["sku"], "SKU-RED-MUG")
                self.assertEqual(r["quantity"], 2)
                self.assertEqual(r["accepted_at"], 0)

    def test_completions_persist_without_queries(self):
        """stop never queries, yet case-09 is COMPLETED in the service database."""
        stop_queries = [e for e in self.raw["service_events"]
                        if e["strategy"] == "stop" and e["event_type"] in ("query_request", "query_response")]
        self.assertEqual(stop_queries, [])
        row = next(r for r in self.raw["service_requests"]
                   if r["strategy"] == "stop" and r["case_id"] == "case-09")
        self.assertEqual(row["service_status"], "COMPLETED")
        self.assertEqual(row["completed_at"], 25)
        # complete event is recorded before any response event at t=25
        svc = [e for e in self.raw["service_events"]
               if e["strategy"] == "stop" and e["virtual_time"] == 25]
        first_complete_seq = min(e["seq"] for e in svc if e["event_type"] == "order_completed")
        first_response_seq = min(e["seq"] for e in svc if e["event_type"].startswith("completion_response"))
        self.assertLess(first_complete_seq, first_response_seq)
        last_complete_seq = max(e["seq"] for e in svc if e["event_type"] == "order_completed")
        self.assertLess(last_complete_seq, first_response_seq)


class Case09AndNormals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, cls.result = main_run()
        cls.raw = cls.result["raw"]
        cls.per_task = cls.result["per_task"]

    def _row(self, strategy, case_id, t):
        return next(r for r in self.per_task
                    if r["strategy"] == strategy and r["case_id"] == case_id and r["T"] == t)

    def test_case09_stop_cost_incurred_o1_e0(self):
        r = self._row("stop", "case-09", 30)
        self.assertEqual(r["order_success"], 1)
        self.assertEqual(r["end_to_end_success"], 0)
        self.assertEqual(r["order_completed_at"], 25)
        self.assertIsNone(r["confirmed_at"])
        self.assertEqual(int(r["submit_count"]), 1)
        self.assertEqual(int(r["query_count"]), 0)
        # a usage row exists
        usage = [u for u in self.raw["usage_records"]
                 if u["strategy"] == "stop" and u["case_id"] == "case-09"]
        self.assertEqual([u["charge_type"] for u in usage], ["submit"])
        inbox = [m for m in self.raw["inbox_messages"]
                 if m["strategy"] == "stop" and m["case_id"] == "case-09"]
        self.assertEqual(inbox, [])

    def test_case09_recover_extra_query_and_inbox(self):
        r = self._row("recover", "case-09", 30)
        self.assertEqual(r["order_success"], 1)
        self.assertEqual(r["end_to_end_success"], 1)
        self.assertEqual(r["order_completed_at"], 25)
        self.assertEqual(r["confirmed_at"], 30)
        self.assertEqual(int(r["submit_count"]), 1)
        self.assertEqual(int(r["query_count"]), 1)
        usage = [u for u in self.raw["usage_records"]
                 if u["strategy"] == "recover" and u["case_id"] == "case-09"]
        self.assertEqual(sorted(u["charge_type"] for u in usage), ["recover_query", "submit"])
        inbox = [m for m in self.raw["inbox_messages"]
                 if m["strategy"] == "recover" and m["case_id"] == "case-09"]
        self.assertEqual(len(inbox), 1)
        order = next(o for o in self.raw["service_requests"]
                     if o["strategy"] == "recover" and o["case_id"] == "case-09")
        self.assertEqual(inbox[0]["order_id"], order["order_id"])
        self.assertEqual(inbox[0]["virtual_time"], 30)

    def test_normal_cases_have_no_recover_queries(self):
        for strategy in ("stop", "recover"):
            for i in range(1, 9):
                case_id = f"case-{i:02d}"
                r = self._row(strategy, case_id, 30)
                self.assertEqual(int(r["query_count"]), 0, (strategy, case_id))
                self.assertEqual(r["order_success"], 1)
                self.assertEqual(r["end_to_end_success"], 1)
                self.assertEqual(r["confirmed_at"], 25)
        queries = [u for u in self.raw["usage_records"] if u["charge_type"] == "recover_query"]
        self.assertEqual(sorted(u["case_id"] for u in queries), ["case-09", "case-10"])
        self.assertTrue(all(u["strategy"] == "recover" for u in queries))


class HandCalcComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, cls.result = main_run()
        cls.exp = expected()

    def test_main_window(self):
        for strategy in ("stop", "recover"):
            meas = pick_summary(self.result["summary"], strategy=strategy, t=30, q="0.50")
            exp = self.exp["main_window"][strategy]
            self.assertEqual(meas["arrivals"], exp["arrivals"])
            self.assertEqual(int(meas["submits"]), int(exp["submits"]))
            self.assertEqual(int(meas["recover_queries"]), int(exp["recover_queries"]))
            self.assertEqual(meas["correctly_completed_orders"], exp["correctly_completed_orders"])
            self.assertEqual(meas["correct_inbox_receipts"], exp["correct_inbox_receipts"])
            self.assertEqual(meas["total_cost"], D(exp["total_cost"]))
            self.assertEqual(meas["cost_per_successful_order"], D(exp["cost_per_successful_order"]))
            self.assertEqual(meas["cost_per_confirmed_success"], D(exp["cost_per_confirmed_success"]))

    def test_price_tiers(self):
        for row in self.exp["price_sweep"]["rows"]:
            sens = next(s for s in self.result["sensitivity"] if s["T"] == 30 and s["q"] == D(row["q"]))
            for key in ("stop_C_over_O", "recover_C_over_O", "stop_C_over_E", "recover_C_over_E"):
                self.assertEqual(sens[key], D(row[key]), f"q={row['q']} {key}")
            self.assertEqual(sens["o_ranking"], row["o_ranking"], row["q"])
            self.assertEqual(sens["e_ranking"], row["e_ranking"], row["q"])
        # explicit flip at base price
        base = next(s for s in self.result["sensitivity"] if s["T"] == 30 and s["q"] == D("0.50"))
        self.assertEqual(base["ranking_flip"], "flip")
        self.assertEqual(base["incremental_cost_per_extra_confirmation"], D("0.50"))

    def test_deadlines_and_zero_success(self):
        for row in self.exp["deadline_sweep"]["rows"]:
            t = int(row["T"])
            for strategy in ("stop", "recover"):
                meas = pick_summary(self.result["summary"], strategy=strategy, t=t, q="0.50")
                exp = row[strategy]
                self.assertEqual(int(meas["submits"]), int(exp["submits"]), (t, strategy))
                self.assertEqual(int(meas["recover_queries"]), int(exp["recover_queries"]), (t, strategy))
                self.assertEqual(meas["correctly_completed_orders"], exp["completed"], (t, strategy))
                self.assertEqual(meas["correct_inbox_receipts"], exp["confirmed"], (t, strategy))
                self.assertEqual(meas["total_cost"], D(exp["cost"]), (t, strategy))
                if exp["C_over_O"] is None:
                    self.assertIsNone(meas["cost_per_successful_order"], (t, strategy))
                else:
                    self.assertEqual(meas["cost_per_successful_order"], D(exp["C_over_O"]), (t, strategy))
                if exp["C_over_E"] is None:
                    self.assertIsNone(meas["cost_per_confirmed_success"], (t, strategy))
                else:
                    self.assertEqual(meas["cost_per_confirmed_success"], D(exp["C_over_E"]), (t, strategy))

    def test_t29_and_t30_differ_for_recover_confirmation(self):
        r29 = next(r for r in self.result["per_task"]
                   if r["strategy"] == "recover" and r["case_id"] == "case-09" and r["T"] == 29)
        r30 = next(r for r in self.result["per_task"]
                   if r["strategy"] == "recover" and r["case_id"] == "case-09" and r["T"] == 30)
        self.assertEqual(r29["order_success"], 1)
        self.assertEqual(r29["end_to_end_success"], 0)
        self.assertIsNone(r29["confirmed_at"])
        self.assertEqual(int(r29["query_count"]), 0)
        self.assertEqual(r30["end_to_end_success"], 1)
        self.assertEqual(r30["confirmed_at"], 30)
        self.assertEqual(int(r30["query_count"]), 1)
        s29 = pick_summary(self.result["summary"], strategy="recover", t=29, q="0.50")
        s30 = pick_summary(self.result["summary"], strategy="recover", t=30, q="0.50")
        self.assertNotEqual(s29["correct_inbox_receipts"], s30["correct_inbox_receipts"])
        self.assertNotEqual(s29["total_cost"], s30["total_cost"])


class CannotInferConfirmed(unittest.TestCase):
    def test_completed_without_inbox_is_not_e_success(self):
        out, result = main_run()
        # stop case-09 is the living example
        r = next(x for x in result["per_task"]
                 if x["strategy"] == "stop" and x["case_id"] == "case-09" and x["T"] == 30)
        self.assertEqual(r["order_success"], 1)
        self.assertEqual(r["end_to_end_success"], 0)
        # also: a workflow 'completed' style log must not count — none of the
        # workflow events are consulted by the scorer.
        raw = result["raw"]
        mutated = clone_raw(raw)
        # inject a send-intent workflow event without an inbox row
        mutated["workflow_events"].append({
            "event_id": "wf-stop-fake-intent-case-09",
            "strategy": "stop",
            "case_id": "case-09",
            "task_id": "task-09",
            "operation_key": "case-09/task-09/create_order#1",
            "order_id": "ord-stop-case-09",
            "virtual_time": 25,
            "seq": 999,
            "event_type": "confirmation_intent",
            "result": "INTENT",
            "details_json": "{}",
        })
        task = next(t for t in mutated["tasks"] if t["strategy"] == "stop" and t["case_id"] == "case-09")
        scored = score_task(task=task, service_requests=mutated["service_requests"],
                            inbox_messages=mutated["inbox_messages"],
                            usage_records=mutated["usage_records"], t=30)
        self.assertEqual(scored["order_success"], 1)
        self.assertEqual(scored["end_to_end_success"], 0)


class ChargeIdsAndQueries(unittest.TestCase):
    def test_charge_event_ids_unique_and_distinct_queries_count(self):
        out, result = main_run()
        ids = [u["charge_event_id"] for u in result["raw"]["usage_records"]]
        self.assertEqual(len(ids), len(set(ids)))
        queries = [u for u in result["raw"]["usage_records"] if u["charge_type"] == "recover_query"]
        self.assertEqual(len(queries), 2)
        self.assertEqual(len({u["charge_event_id"] for u in queries}), 2)
        self.assertEqual(len({u["source_event_id"] for u in queries}), 2)

    def test_duplicate_charge_id_raises(self):
        from agent_finops_exp02.scoring import DuplicateChargeEventId, _assert_unique_charge_ids
        out, result = main_run()
        records = clone_raw(result["raw"])["usage_records"]
        dup = dict(records[0])
        # same id, pretend it's a second row
        records.append(dup)
        with self.assertRaises(DuplicateChargeEventId):
            _assert_unique_charge_ids(records)


class ReproduceAndAnalyzeIdempotent(unittest.TestCase):
    def test_run_refuses_overwrite(self):
        out, _ = main_run()
        cp = cli("run.py", "--output", out)
        self.assertEqual(cp.returncode, 5, cp.stderr)
        self.assertIn("refusing to overwrite", cp.stderr)

    def test_analyze_leaves_raw_byte_identical(self):
        out, _ = main_run()
        before = raw_fingerprints(out)
        cp = cli("analyze.py", "--input", out, "--deadlines", "24,29,30",
                 "--query-prices", "0,0.50,1.25,2.00")
        self.assertEqual(cp.returncode, 0, cp.stderr)
        after = raw_fingerprints(out)
        self.assertEqual(before, after)
        # derived files are rewritten but should also be byte-identical
        # (no wall-clock). Re-run once more and compare derived hashes.
        derived = ["per_task.csv", "summary.csv", "sensitivity.csv", "report.md"]
        first = {n: sha(out / n) for n in derived}
        cp2 = cli("analyze.py", "--input", out, "--deadlines", "24,29,30",
                  "--query-prices", "0,0.50,1.25,2.00")
        self.assertEqual(cp2.returncode, 0, cp2.stderr)
        second = {n: sha(out / n) for n in derived}
        self.assertEqual(first, second)
        self.assertEqual(raw_fingerprints(out), before)

    def test_second_run_reproduces_business_totals(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="exp02-repro-"))
        a = tmp / "batch-a"
        b = tmp / "batch-b"
        for dest in (a, b):
            cp = cli("run.py", "--output", dest)
            self.assertEqual(cp.returncode, 0, cp.stderr)
        raw_a, raw_b = load_raw(a), load_raw(b)
        # deterministic ids => raw JSONL should match
        for name in ("tasks", "service_requests", "service_events", "workflow_events",
                     "inbox_messages", "usage_records"):
            self.assertEqual(raw_a[name], raw_b[name], name)
        # compare summary csv bytes
        self.assertEqual((a / "summary.csv").read_bytes(), (b / "summary.csv").read_bytes())
        self.assertEqual((a / "per_task.csv").read_bytes(), (b / "per_task.csv").read_bytes())
        self.assertEqual((a / "sensitivity.csv").read_bytes(), (b / "sensitivity.csv").read_bytes())
