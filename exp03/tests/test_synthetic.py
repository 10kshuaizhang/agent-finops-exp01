"""Criteria 2 and 3: counterexample, control, label mismatch, late arrival, unattributable, duplicates, conflicts."""

import unittest

from support import calls, snapshot, synthetic_units


def res(case, snap="final"):
    return snapshot(synthetic_units()[case], snap)


def task_rows(r):
    return {t["task_id"]: t for t in r.per_task}


class Counterexample(unittest.TestCase):
    def setUp(self):
        self.r = res("counterexample-main")

    def test_sets(self):
        self.assertEqual(self.r.S, ["a", "b", "d"])
        self.assertEqual(self.r.C, ["b", "d"])
        self.assertEqual(self.r.L, ["b", "c", "d"])

    def test_equal_totals_for_start_and_ledger(self):
        self.assertEqual(len(self.r.S), len(self.r.L))

    def test_differences(self):
        self.assertEqual(self.r.diff("S", "L"), ["a"])
        self.assertEqual(self.r.diff("L", "S"), ["c"])
        self.assertEqual(self.r.diff("L", "C"), ["c"])
        self.assertEqual(self.r.diff("S", "C"), ["a"])

    def test_per_task_differences(self):
        t = task_rows(self.r)
        self.assertEqual(t["T1"]["S_minus_L"], 1)
        self.assertEqual(t["T2"]["S_minus_L"], -1)
        self.assertEqual((t["T1"]["S"], t["T1"]["L"], t["T2"]["S"], t["T2"]["L"]), (2, 1, 1, 2))
        self.assertEqual(sum(x["S_minus_L"] for x in self.r.per_task), 0)

    def test_call_status_and_attribution(self):
        c = calls(self.r)
        self.assertEqual(c["a"].status, "started_unmatched_pending")
        self.assertEqual(c["a"].attribution, "not_in_ledger")
        self.assertEqual(c["c"].status, "ledger_only_local_telemetry_missing")
        self.assertEqual((c["c"].attribution, c["c"].attributed_task), ("attributed", "T2"))
        self.assertEqual(c["b"].status, "matched_all")
        self.assertEqual(c["a"].run_finished, "no")  # crashed run never logged run_finished

    def test_ignores_non_model_call_events(self):
        # fixtures contain run_started / run_finished events; they must not create calls
        self.assertEqual(sorted(calls(self.r)), ["a", "b", "c", "d"])


class CleanControl(unittest.TestCase):
    def test_all_three_equal(self):
        r = res("control-clean")
        self.assertEqual((r.S, r.C, r.L), (["b", "d"], ["b", "d"], ["b", "d"]))
        self.assertFalse(r.stats["needs_review"])
        self.assertEqual(r.stats["task_label_conflicts"], 0)
        for t in r.per_task:
            self.assertEqual((t["S_minus_L"], t["C_minus_L"], t["S_minus_C"]), (0, 0, 0))


class LabelMismatch(unittest.TestCase):
    def setUp(self):
        self.r = res("label-mismatch")

    def test_ids_identical_but_flagged(self):
        self.assertEqual((self.r.S, self.r.C, self.r.L), (["b", "d"], ["b", "d"], ["b", "d"]))
        self.assertEqual(self.r.stats["task_label_conflicts"], 1)
        self.assertTrue(self.r.stats["needs_review"])
        b = calls(self.r)["b"]
        self.assertTrue(b.label_conflict)
        self.assertIn("task_label_conflict", b.flags)
        self.assertEqual((b.task_S, b.task_C, b.task_L), ("T2", "T2", "T1"))
        self.assertEqual(b.attribution, "unassigned")  # not silently resolved either way

    def test_per_task_shows_opposite_errors(self):
        t = task_rows(self.r)
        self.assertEqual((t["T1"]["S_minus_L"], t["T2"]["S_minus_L"]), (-1, 1))
        self.assertEqual(self.r.stats["attributed"] + self.r.stats["unassigned"], self.r.stats["L"])


class LateArrival(unittest.TestCase):
    def test_two_snapshots(self):
        u = synthetic_units()["late-arrival"]
        r30, r40 = snapshot(u, "30"), snapshot(u, "40")
        self.assertEqual(len(r30.L), 2)
        self.assertEqual(len(r40.L), 3)
        self.assertEqual(r30.L, ["b", "d"])
        self.assertEqual(r40.L, ["b", "c", "d"])
        self.assertEqual(len(u.results), 2)  # both versions kept
        self.assertEqual(r30.S, r40.S)

    def test_unmatched_is_pending(self):
        u = synthetic_units()["late-arrival"]
        for snap in ("30", "40"):
            r = snapshot(u, snap)
            self.assertEqual(r.stats["pending_unmatched_start"], 1)
            self.assertEqual(calls(r)["a"].status, "started_unmatched_pending")
        self.assertNotIn("c", calls(snapshot(u, "30")))  # not visible yet, nothing to assume
        self.assertEqual(snapshot(u, "30").window, (0, 30))

    def test_invariant_per_snapshot(self):
        for u in synthetic_units().values():
            for r in u.results:
                self.assertEqual(r.stats["attributed"] + r.stats["unassigned"], r.stats["L"], f"{u.exp}@{r.snapshot}")
                self.assertTrue(r.stats["invariant_attributed_plus_unassigned_eq_ledger"])


class Unattributable(unittest.TestCase):
    def test_totals_and_unassigned(self):
        u = synthetic_units()["unattributable-ledger"]
        r30, r40 = snapshot(u, "30"), snapshot(u, "40")
        self.assertEqual((len(r30.L), r30.stats["attributed"], r30.stats["unassigned"]), (2, 2, 0))
        self.assertEqual((len(r40.L), r40.stats["attributed"], r40.stats["unassigned"]), (3, 2, 1))
        c = calls(r40)["c"]
        self.assertEqual(c.attribution, "unassigned")
        self.assertIsNone(c.attributed_task)
        self.assertIsNone(c.task_L)
        self.assertNotIn("T2", c.reason)  # no guess from neighbouring records
        t = task_rows(r40)
        self.assertEqual(t["(none)"]["L"], 1)
        self.assertEqual(t["(none)"]["unassigned_L"], 1)
        self.assertEqual(t["T2"]["attributed_L"], 1)  # only d


class DuplicatesAndConflicts(unittest.TestCase):
    def test_exact_duplicates_do_not_change_counts(self):
        dup, base = res("duplicate-import"), res("counterexample-main")
        self.assertEqual((dup.S, dup.C, dup.L), (base.S, base.C, base.L))
        self.assertEqual((dup.stats["exact_duplicates_S"], dup.stats["exact_duplicates_C"], dup.stats["exact_duplicates_L"]), (2, 2, 2))
        self.assertEqual(dup.per_task, base.per_task)
        self.assertEqual(dup.stats["quarantined_keys"], 0)
        self.assertFalse(dup.stats["needs_review"])

    def test_same_key_conflicts_are_isolated_and_flagged(self):
        r = res("same-key-conflict")
        self.assertEqual(r.quarantined, ["b", "d"])
        self.assertEqual((r.S, r.C, r.L), (["a"], [], ["c"]))  # conflicted keys leave every set
        c = calls(r)
        self.assertEqual(c["b"].status, "quarantined_same_key_conflict")
        self.assertIn("task_id", c["b"].reason)
        self.assertIn("same_key_conflict_needs_review", c["b"].flags)
        self.assertEqual(c["d"].conflict_kinds, ["S"])
        self.assertTrue(r.stats["needs_review"])
        self.assertEqual(r.stats["attributed"] + r.stats["unassigned"], len(r.L))


if __name__ == "__main__":
    unittest.main()
