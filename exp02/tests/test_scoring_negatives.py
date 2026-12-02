"""Scorer negative cases on copied traces. The main run is not modified."""

from __future__ import annotations

import unittest

from support import clone_raw, main_run
from agent_finops_exp02.money import D
from agent_finops_exp02.scoring import score_task, total_cost, unit_cost, usage_counts


def task_of(raw, strategy, case_id):
    return next(t for t in raw["tasks"] if t["strategy"] == strategy and t["case_id"] == case_id)


def score(raw, strategy, case_id, t=30):
    return score_task(
        task=task_of(raw, strategy, case_id),
        service_requests=raw["service_requests"],
        inbox_messages=raw["inbox_messages"],
        usage_records=raw["usage_records"],
        t=t,
    )


class ScorerNegatives(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, cls.result = main_run()
        cls.base = cls.result["raw"]
        # Sanity: unmutated recover case-01 is O=1, E=1
        r = score(cls.base, "recover", "case-01")
        assert r["order_success"] == 1 and r["end_to_end_success"] == 1

    def test_duplicate_order_fails_o_and_e(self):
        raw = clone_raw(self.base)
        original = next(r for r in raw["service_requests"]
                        if r["strategy"] == "recover" and r["case_id"] == "case-01")
        dup = dict(original)
        dup["order_id"] = "ord-recover-case-01-DUP"
        raw["service_requests"].append(dup)
        r = score(raw, "recover", "case-01")
        self.assertEqual(r["order_success"], 0)
        self.assertEqual(r["end_to_end_success"], 0)
        self.assertIn("exactly one order", r["rationale"])

    def test_wrong_sku_fails_o_and_e(self):
        raw = clone_raw(self.base)
        for r in raw["service_requests"]:
            if r["strategy"] == "recover" and r["case_id"] == "case-01":
                r["sku"] = "SKU-WRONG"
        r = score(raw, "recover", "case-01")
        self.assertEqual(r["order_success"], 0)
        self.assertEqual(r["end_to_end_success"], 0)
        self.assertIn("do not match", r["rationale"])

    def test_wrong_qty_fails_o_and_e(self):
        raw = clone_raw(self.base)
        for r in raw["service_requests"]:
            if r["strategy"] == "recover" and r["case_id"] == "case-01":
                r["quantity"] = 99
        r = score(raw, "recover", "case-01")
        self.assertEqual(r["order_success"], 0)
        self.assertEqual(r["end_to_end_success"], 0)
        self.assertIn("do not match", r["rationale"])

    def test_corrupt_inbox_order_id_keeps_o_clears_e(self):
        raw = clone_raw(self.base)
        found = False
        for m in raw["inbox_messages"]:
            if m["strategy"] == "recover" and m["case_id"] == "case-01":
                m["order_id"] = "ord-WRONG"
                found = True
        self.assertTrue(found)
        r = score(raw, "recover", "case-01")
        self.assertEqual(r["order_success"], 1)
        self.assertEqual(r["end_to_end_success"], 0)
        self.assertIn("does not match", r["rationale"])

    def test_early_confirm_is_not_success(self):
        raw = clone_raw(self.base)
        # Move the case-01 inbox write to t=0, before completion at 25.
        for m in raw["inbox_messages"]:
            if m["strategy"] == "stop" and m["case_id"] == "case-01":
                m["virtual_time"] = 0
        r = score(raw, "stop", "case-01", t=30)
        self.assertEqual(r["order_success"], 1)
        self.assertEqual(r["end_to_end_success"], 0)
        self.assertIn("early confirmation", r["rationale"])

    def test_failed_recover_query_counts_cost_stays_unconfirmed(self):
        raw = clone_raw(self.base)
        # Start from recover case-09, which in the real run is confirmed at t=30.
        # Remove the inbox receipt and rewrite the query response as a failure.
        raw["inbox_messages"] = [
            m for m in raw["inbox_messages"]
            if not (m["strategy"] == "recover" and m["case_id"] == "case-09")
        ]
        raw["workflow_events"] = [
            e for e in raw["workflow_events"]
            if not (e["strategy"] == "recover" and e["case_id"] == "case-09"
                    and e["event_type"] == "confirmation_delivered")
        ]
        for e in raw["service_events"]:
            if (e["strategy"] == "recover" and e["case_id"] == "case-09"
                    and e["event_type"] == "query_response"):
                e["result"] = "ERROR"
        # Usage row for the recover query must remain.
        queries = [u for u in raw["usage_records"]
                   if u["strategy"] == "recover" and u["case_id"] == "case-09"
                   and u["charge_type"] == "recover_query"]
        self.assertEqual(len(queries), 1)
        r = score(raw, "recover", "case-09", t=30)
        self.assertEqual(r["order_success"], 1)
        self.assertEqual(r["end_to_end_success"], 0)
        self.assertEqual(int(r["query_count"]), 1)
        self.assertIsNone(r["confirmed_at"])
        submits, qcount = usage_counts(raw["usage_records"], strategy="recover", t=30)
        self.assertEqual(qcount, D(2))  # case-09 failed query still billed; case-10 still present
        # Isolated to case-09, query cost is incurred
        _, q_one = usage_counts(raw["usage_records"], strategy="recover", task_id="task-09", t=30)
        self.assertEqual(q_one, D(1))
        c = total_cost(D(1), q_one, D("0.50"))
        self.assertEqual(c, D("1.50"))
        self.assertIsNone(unit_cost(c, 0))  # if we pretended E=0 for this one task's unit cost
