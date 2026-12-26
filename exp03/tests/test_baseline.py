"""Criterion 1: recompute the archived baseline from raw records."""

import unittest

import support
from support import ARCHIVED_SUBSET, archive_run, calls, load_archive, reconcile_group, zip_path


def totals(run):
    S = C = L = 0
    for u in run.units:
        r = u.results[0]
        S += len(r.S); C += len(r.C); L += len(r.L)
    return S, C, L


class BaselineFromRepoResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        archive_run()  # skips the whole class if experiment 01 results are not available

    def test_totals_and_groups(self):
        run = archive_run()
        self.assertEqual(run.archive_status, "ok")
        self.assertEqual(len(run.units), 16)  # 8 result dirs x variants A/B
        self.assertEqual(totals(run), (43, 41, 43))

    def test_s_equals_l_in_every_group(self):
        for u in archive_run().units:
            r = u.results[0]
            self.assertEqual(r.S, r.L, f"{u.exp}/{u.variant}")
            self.assertEqual(r.stats["needs_review"], False)

    def test_crash_window_a_and_b(self):
        by = {(u.exp, u.variant): u.results[0] for u in archive_run().units if u.exp.startswith("crash-after")}
        a, b = by[("crash-after-model-call-001", "A")], by[("crash-after-model-call-001", "B")]
        self.assertEqual((len(a.S), len(a.C), len(a.L)), (5, 4, 5))
        self.assertEqual((len(b.S), len(b.C), len(b.L)), (2, 1, 2))
        self.assertEqual(b.diff("S", "C"), ["mc-eb8c182e95d54d81"])
        self.assertEqual(len(a.diff("S", "C")), 1)
        missing_a = a.diff("S", "C")[0]
        self.assertTrue(calls(a)[missing_a].in_L)
        self.assertEqual(calls(a)[missing_a].run_finished, "no")
        self.assertEqual(calls(b)["mc-eb8c182e95d54d81"].run_finished, "no")
        # B: the second call is a separate real call of the same task
        other = calls(b)["mc-a42cb522f8b6407d"]
        self.assertEqual(other.status, "matched_all")
        self.assertEqual(other.task_L, calls(b)["mc-eb8c182e95d54d81"].task_L)

    def test_costs_are_null(self):
        run = archive_run()
        self.assertEqual(run.archive.cost_nonnull, 0)
        for u in run.units:
            for c in u.results[0].calls:
                self.assertIsNone(c.actual_cost)

    def test_ledger_jsonl_matches_service_sqlite(self):
        for u in archive_run().units:
            self.assertIsNotNone(u.ledger_ids_sqlite)
            self.assertEqual(sorted(u.ledger_ids_sqlite), sorted(u.results[0].L))


class BaselineFromArchivedMockSubset(unittest.TestCase):
    def test_subset_directory(self):
        load = load_archive(ARCHIVED_SUBSET)
        self.assertEqual(load.missing, [])
        res = {k: reconcile_group(g.exp, g.variant, g.recs, g.finished_runs, g.started_runs) for k, g in load.groups.items()}
        self.assertEqual({k: (len(r.S), len(r.C), len(r.L)) for k, r in res.items()},
                         {("crash-after-model-call-001", "A"): (5, 4, 5), ("crash-after-model-call-001", "B"): (2, 1, 2)})


class BaselineFromZip(unittest.TestCase):
    def test_zip_matches_handoff_table(self):
        zp = zip_path()
        if zp is None:
            self.skipTest("agent-finops-exp01-results.zip not found next to the repo")
        from agent_finops_exp03.pipeline import execute
        run = execute(zp, None)
        self.assertEqual(run.missing, [])
        self.assertEqual(len(run.units), 16)
        self.assertEqual(totals(run), (43, 41, 43))
        same_as_repo = {(u.exp, u.variant): u.results[0].S for u in archive_run().units}
        self.assertEqual({(u.exp, u.variant): u.results[0].S for u in run.units}, same_as_repo)


class NoHardcoding(unittest.TestCase):
    def test_source_does_not_embed_archive_ids_or_names(self):
        for f in sorted((support.SRC / "agent_finops_exp03").glob("*.py")):
            text = f.read_text(encoding="utf-8")
            for needle in ("mc-eb8c", "mc-4dfff", "mc-a42c", "crash-after", "pending-order", "= 43", "= 41"):
                self.assertNotIn(needle, text, f"{f.name} contains {needle!r}")


if __name__ == "__main__":
    unittest.main()
