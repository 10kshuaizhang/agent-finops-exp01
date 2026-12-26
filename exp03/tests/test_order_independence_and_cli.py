"""Shuffled input order gives identical results; CLI behaviour; fixtures match their builder."""

import csv
import filecmp
import importlib.util
import json
import random
import shutil
import unittest
from pathlib import Path

import support
from support import (ARCHIVED_SUBSET, EXP03, SYNTHETIC, cli, load_archive, load_synthetic_case, reconcile_group,
                     tmpdir, to_plain)


def read_rows(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def window_of(cfg):
    return tuple(cfg["window"]) if cfg.get("window") else None


class ShuffleInvariance(unittest.TestCase):
    def test_in_memory_shuffles_synthetic(self):
        for case_dir in sorted(p for p in SYNTHETIC.iterdir() if p.is_dir()):
            load, cfg = load_synthetic_case(case_dir)
            for (exp, variant), g in load.groups.items():
                for snap in cfg.get("snapshots") or [None]:
                    ref = to_plain(reconcile_group(exp, variant, g.recs, g.finished_runs, g.started_runs, snap, window_of(cfg)))
                    for seed in range(12):
                        recs = list(g.recs)
                        random.Random(seed).shuffle(recs)
                        got = to_plain(reconcile_group(exp, variant, recs, g.finished_runs, g.started_runs, snap, window_of(cfg)))
                        self.assertEqual(got, ref, f"{case_dir.name} snap={snap} seed={seed}")

    def test_in_memory_shuffles_archive_subset(self):
        load = load_archive(ARCHIVED_SUBSET)
        for (exp, variant), g in load.groups.items():
            ref = to_plain(reconcile_group(exp, variant, g.recs, g.finished_runs, g.started_runs))
            for seed in range(12):
                recs = list(g.recs)
                random.Random(seed).shuffle(recs)
                self.assertEqual(to_plain(reconcile_group(exp, variant, recs, g.finished_runs, g.started_runs)), ref)

    def test_shuffled_files_give_identical_outputs(self):
        tmp = tmpdir()
        syn, arch = tmp / "syn", tmp / "arch"
        shutil.copytree(SYNTHETIC, syn)
        shutil.copytree(ARCHIVED_SUBSET, arch)
        for f in list(syn.rglob("*.jsonl")) + list(arch.rglob("*.jsonl")):
            lines = f.read_text(encoding="utf-8").splitlines()
            random.Random(7).shuffle(lines)
            f.write_text("\n".join(lines) + "\n", encoding="utf-8")
        out1, out2 = tmp / "o1", tmp / "o2"
        p1 = cli("--input", ARCHIVED_SUBSET, "--output", out1)
        p2 = cli("--input", arch, "--fixtures", syn, "--output", out2)
        self.assertEqual((p1.returncode, p2.returncode), (0, 0), p1.stderr + p2.stderr)
        for name in ("by_call.csv", "by_task.csv", "snapshots.csv", "report.md"):
            self.assertEqual((out1 / name).read_bytes(), (out2 / name).read_bytes(), name)


class CliBehaviour(unittest.TestCase):
    def test_outputs_columns_and_null_costs(self):
        out = tmpdir() / "o"
        p = cli("--input", ARCHIVED_SUBSET, "--output", out)
        self.assertEqual(p.returncode, 0, p.stderr)
        for name in ("manifest.json", "by_call.csv", "by_task.csv", "snapshots.csv", "report.md"):
            self.assertTrue((out / name).is_file(), name)
        rows = read_rows(out / "by_call.csv")
        for col in ("source", "snapshot", "in_S", "in_C", "in_L", "task_id_S", "task_id_C", "task_id_L", "attribution", "reason"):
            self.assertIn(col, rows[0])
        self.assertEqual({r["source"] for r in rows}, {"archived_mock", "synthetic"})
        self.assertTrue(all(r["actual_cost"] == "null" for r in rows))
        task_cols = list(read_rows(out / "by_task.csv")[0].keys())
        for col in ("S", "C", "L", "S_minus_L", "C_minus_L"):
            self.assertIn(col, task_cols)
        man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(man["ledger_rows_with_nonnull_cost_or_tokens"], 0)
        report = (out / "report.md").read_text(encoding="utf-8")
        for needle in ("archived_mock", "synthetic fault injection", "Only if the ledger is complete", "Limits"):
            self.assertIn(needle, report)

    def test_refuses_to_overwrite(self):
        out = tmpdir() / "o"
        self.assertEqual(cli("--input", ARCHIVED_SUBSET, "--output", out).returncode, 0)
        p = cli("--input", ARCHIVED_SUBSET, "--output", out)
        self.assertEqual(p.returncode, 5)

    def test_rerun_is_byte_identical(self):
        tmp = tmpdir()
        cli("--input", ARCHIVED_SUBSET, "--output", tmp / "a")
        cli("--input", ARCHIVED_SUBSET, "--output", tmp / "b")
        for name in ("by_call.csv", "by_task.csv", "snapshots.csv", "report.md", "manifest.json"):
            self.assertEqual((tmp / "a" / name).read_bytes(), (tmp / "b" / name).read_bytes(), name)

    def test_missing_input_names_path_and_synthetic_still_runs(self):
        tmp = tmpdir()
        ghost = tmp / "no-such-results.zip"
        p = cli("--input", ghost, "--output", tmp / "o")
        self.assertEqual(p.returncode, 3)
        self.assertIn(str(ghost), p.stderr)
        rows = read_rows(tmp / "o" / "snapshots.csv")
        self.assertTrue(rows)
        self.assertEqual({r["source"] for r in rows}, {"synthetic"})
        man = json.loads((tmp / "o" / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn(str(ghost), " ".join(man["missing_inputs"]))

    def test_incomplete_group_reports_exact_file(self):
        tmp = tmpdir()
        arch = tmp / "arch"
        shutil.copytree(ARCHIVED_SUBSET, arch)
        gone = arch / "results" / "crash-after-model-call-001" / "B" / "model_calls.jsonl"
        gone.unlink()
        p = cli("--input", arch, "--no-synthetic", "--output", tmp / "o")
        self.assertEqual(p.returncode, 3)
        self.assertIn("crash-after-model-call-001/B/model_calls.jsonl", p.stderr)
        rows = read_rows(tmp / "o" / "snapshots.csv")
        self.assertEqual([r["variant"] for r in rows], ["A"])  # the intact group is still reconciled

    def test_synthetic_only_without_input(self):
        out = tmpdir() / "o"
        p = cli("--output", out)
        self.assertEqual(p.returncode, 0, p.stderr)


class FixturesMatchBuilder(unittest.TestCase):
    def test_committed_fixtures_equal_builder_output(self):
        spec = importlib.util.spec_from_file_location("build_synthetic", EXP03 / "fixtures" / "build_synthetic.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        tmp = tmpdir() / "synthetic"
        mod.OUT = tmp
        mod.build()
        cmp = filecmp.dircmp(tmp, SYNTHETIC)
        self.assertEqual((cmp.left_only, cmp.right_only, cmp.diff_files), ([], [], []))
        for case in tmp.iterdir():
            for f in case.rglob("*"):
                if f.is_file():
                    self.assertEqual(f.read_bytes(), (SYNTHETIC / f.relative_to(tmp)).read_bytes(), str(f))


if __name__ == "__main__":
    unittest.main()
