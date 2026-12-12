import importlib.util
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench import bench  # noqa: E402

CORE_PRESENT = importlib.util.find_spec("alchemy") is not None


def run_cli(*args):
    return subprocess.run(
        [sys.executable, str(ROOT / "bin" / "alchemy"), *args],
        capture_output=True, text=True, cwd=ROOT)


class SpecTest(unittest.TestCase):
    def test_spec_is_rfc_style_not_ietf_and_covers_contract(self):
        text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("not** an IETF", text)
        for topic in ("calcination", "coagulation", "Purity definition",
                      "catalyst", "staleness", "Failure taxonomy",
                      "single-pass", "Honest limits", "abuse"):
            self.assertIn(topic, text)


class NormalizeTest(unittest.TestCase):
    """Adapter unit tests on synthetic shapes -- not benchmark results."""

    def test_nested_shape(self):
        out = bench.normalize_result({
            "pipeline": {"purity": 0.9, "cost": 12.0, "failures": 3,
                         "catalyst_hits": 40, "catalyst_misses": 10},
            "baseline": {"purity": 0.8, "cost": 5.0, "failures": 7},
        })
        self.assertEqual(out["pipeline"]["purity"], 0.9)
        self.assertEqual(out["pipeline"]["catalyst_hits"], 40.0)
        self.assertEqual(out["baseline"]["failures"], 7.0)

    def test_flat_prefixed_shape(self):
        out = bench.normalize_result({
            "pipeline_purity": 0.9, "pipeline_cost": 12.0,
            "etl_purity": 0.8, "etl_cost": 5.0,
        })
        self.assertEqual(out["baseline"]["cost"], 5.0)
        self.assertIsNone(out["pipeline"]["failures"])

    def test_missing_metrics_refused_not_fabricated(self):
        with self.assertRaises(bench.CoreUnavailable):
            bench.normalize_result({"pipeline": {"purity": 0.9}})

    def test_summarize_deltas_are_computed(self):
        rows = [{"dirt_rate": 0.5, "seed": 1,
                 "pipeline": {"purity": 0.9, "cost": 12.0, "failures": 3.0,
                              "accepted": None, "catalyst_hits": 4.0,
                              "catalyst_misses": 1.0},
                 "baseline": {"purity": 0.8, "cost": 5.0, "failures": 7.0,
                              "accepted": None}}]
        (entry,) = bench.summarize(rows)
        self.assertAlmostEqual(
            entry["delta"]["purity_pipeline_minus_baseline"], 0.1)
        self.assertAlmostEqual(
            entry["delta"]["cost_pipeline_minus_baseline"], 7.0)

    def test_dirt_levels_include_clean_and_are_sorted(self):
        self.assertEqual(bench.DIRT_LEVELS[0], 0.0)
        self.assertEqual(list(bench.DIRT_LEVELS), sorted(bench.DIRT_LEVELS))


class CliTest(unittest.TestCase):
    def test_bin_alchemy_is_executable(self):
        self.assertTrue(os.access(ROOT / "bin" / "alchemy", os.X_OK))

    def test_usage_errors_exit_1(self):
        for args in ([], ["bogus"], ["demo", "extra"],
                     ["transmute", "--dirt", "2"], ["transmute", "--dirt"],
                     ["bench", "--nope"]):
            with self.subTest(args=args):
                self.assertEqual(run_cli(*args).returncode, 1)

    def test_demo_and_transmute_exit_codes(self):
        expected = 0 if CORE_PRESENT else 2
        self.assertEqual(run_cli("demo").returncode, expected)
        result = run_cli("transmute", "--dirt", "0.5", "--records", "50")
        self.assertEqual(result.returncode, expected)
        if not CORE_PRESENT:
            self.assertIn("missing or incompatible", result.stderr)

    def test_bench_refuses_without_core_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "results.json"
            result = subprocess.run(
                [sys.executable, str(ROOT / "bench" / "bench.py"),
                 "--records", "50", "--out", str(out)],
                capture_output=True, text=True, cwd=ROOT)
            if CORE_PRESENT:
                self.assertEqual(result.returncode, 0)
                self.assertTrue(out.exists())
            else:
                self.assertEqual(result.returncode, 2)
                self.assertFalse(out.exists())
                self.assertFalse((ROOT / "bench" / "results.json").exists())


if __name__ == "__main__":
    unittest.main()
