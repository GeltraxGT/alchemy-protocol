import unittest

from alchemy import (DIRT_TYPES, CatalystCache, Pipeline, Record, Stage,
                     default_stages, generate_dirty, run_scenario,
                     single_pass_etl)
from alchemy.core import GOLD_MAX_IMPURITY
from alchemy.sim import BASELINE_STAGE


def dirty(rid="r1", **imp):
    return Record(rid, {"name": "x", "email": "x@example.com"}, imp)


class RecordTest(unittest.TestCase):
    def test_purity_and_impurity(self):
        r = dirty(missing=0.5, stale=0.5)
        self.assertAlmostEqual(r.impurity, 0.2)
        self.assertAlmostEqual(r.purity, 0.8)

    def test_absent_dirt_defaults_zero_and_all_types_present(self):
        r = dirty()
        self.assertEqual(set(r.impurities), set(DIRT_TYPES))
        self.assertEqual(r.purity, 1.0)

    def test_invalid_severity_rejected(self):
        for bad in ({"missing": 1.5}, {"missing": -0.1}, {"bogus": 0.5},
                    {"missing": "lots"}, {"missing": True}):
            with self.assertRaises(ValueError):
                dirty(**bad)

    def test_invalid_id_and_fields_rejected(self):
        with self.assertRaises(ValueError):
            Record("", {})
        with self.assertRaises(ValueError):
            Record("r", fields=["not", "a", "dict"])

    def test_signature_quantises(self):
        a = dirty(missing=0.51)
        b = dirty("r2", missing=0.52)
        self.assertEqual(a.signature(0.05), b.signature(0.05))
        self.assertNotEqual(a.signature(0.001), b.signature(0.001))
        with self.assertRaises(ValueError):
            a.signature(0)

    def test_clone_is_independent(self):
        r = dirty(missing=0.5)
        c = r.clone()
        c.fields["name"] = "y"
        c.impurities["missing"] = 0.0
        c.provenance.append("z")
        self.assertEqual(r.fields["name"], "x")
        self.assertEqual(r.impurities["missing"], 0.5)
        self.assertEqual(r.provenance, [])


class StageTest(unittest.TestCase):
    def test_default_stages_order_and_specialisation(self):
        stages = default_stages()
        self.assertEqual([s.name for s in stages],
                         ["calcination", "dissolution", "separation",
                          "distillation", "coagulation"])
        by = {s.name: s for s in stages}
        # Each specialist beats the others on its dirt type.
        self.assertEqual(max(stages, key=lambda s: s.removal.get("duplicate", 0)).name,
                         "separation")
        self.assertEqual(max(stages, key=lambda s: s.removal.get("missing", 0)).name,
                         "dissolution")
        self.assertEqual(max(stages, key=lambda s: s.removal.get("malformed", 0)).name,
                         "calcination")
        # Distillation is the expensive generalist; coagulation gates gold.
        self.assertEqual(max(stages, key=lambda s: s.cost).name, "distillation")
        self.assertEqual(by["coagulation"].max_impurity_out, GOLD_MAX_IMPURITY)
        for s in stages:
            self.assertTrue(s.description)

    def test_stage_validation(self):
        with self.assertRaises(ValueError):
            Stage("x", cost=-1)
        with self.assertRaises(ValueError):
            Stage("x", cost=1, removal={"bogus": 0.5})
        with self.assertRaises(ValueError):
            Stage("x", cost=1, removal={"missing": 2})
        with self.assertRaises(ValueError):
            Stage("x", cost=1, max_impurity_out=2)

    def test_apply_removes_fraction_without_mutating(self):
        stage = Stage("s", cost=1, removal={"missing": 0.5})
        r = dirty(missing=0.8, stale=0.4)
        out = stage.apply(r)
        self.assertAlmostEqual(out.impurities["missing"], 0.4)
        self.assertAlmostEqual(out.impurities["stale"], 0.4)
        self.assertEqual(r.impurities["missing"], 0.8)
        self.assertEqual(len(out.provenance), 1)
        self.assertIn("s:", out.provenance[0])

    def test_failure_reason_names_type_and_tolerance(self):
        stage = Stage("s", cost=1, tolerance={"malformed": 0.9})
        self.assertIsNone(stage.failure_reason(dirty(malformed=0.9)))
        reason = stage.failure_reason(dirty(malformed=0.95))
        self.assertIn("malformed", reason)
        self.assertIn("0.90", reason)


class PipelineTest(unittest.TestCase):
    def test_clean_record_becomes_gold_with_provenance(self):
        result = Pipeline().run([dirty()])
        self.assertEqual(len(result.outputs), 1)
        self.assertEqual(result.failures, [])
        self.assertEqual(len(result.outputs[0].provenance), 5)
        self.assertEqual(result.total_cost, sum(s.cost for s in default_stages()))

    def test_inputs_never_mutated(self):
        records = generate_dirty(20, seed=3, level=0.5)
        before = [(dict(r.impurities), list(r.provenance)) for r in records]
        Pipeline(catalyst=CatalystCache()).run(records)
        single_pass_etl(records)
        self.assertEqual([(dict(r.impurities), list(r.provenance)) for r in records],
                         before)

    def test_per_stage_accounting(self):
        result = Pipeline().run(generate_dirty(100, seed=1, level=0.4))
        stats = result.stage_stats
        self.assertEqual(stats[0].entered, 100)
        for prev, nxt in zip(stats, stats[1:]):
            self.assertEqual(nxt.entered, prev.passed)
        for s in stats:
            self.assertEqual(s.entered, s.passed + s.failed)
            if s.passed:
                self.assertGreaterEqual(s.mean_purity_out, s.mean_purity_in - 1e-9)
        self.assertEqual(len(result.outputs), stats[-1].passed)
        self.assertEqual(len(result.failures), sum(s.failed for s in stats))
        self.assertAlmostEqual(result.total_cost, sum(s.cost for s in stats))

    def test_tolerance_failure_rejected_with_reason_and_counted(self):
        result = Pipeline().run([dirty(malformed=0.99)])
        self.assertEqual(result.outputs, [])
        self.assertEqual(len(result.failures), 1)
        f = result.failures[0]
        self.assertEqual((f.record_id, f.stage), ("r1", "calcination"))
        self.assertIn("malformed", f.reason)
        # Failed at stage 1: only calcination's cost was charged.
        self.assertEqual(result.total_cost, default_stages()[0].cost)
        self.assertEqual(result.failure_rate, 1.0)
        self.assertEqual(result.effective_purity, 0.0)
        self.assertIsNone(result.cost_per_gold)

    def test_gold_gate_rejects_still_dirty_record(self):
        # A weak custom pipeline cannot reach the gold gate.
        weak = Pipeline(stages=[Stage("coagulation", cost=1,
                                      removal={k: 0.15 for k in DIRT_TYPES},
                                      max_impurity_out=GOLD_MAX_IMPURITY)])
        result = weak.run([dirty(**{k: 0.9 for k in DIRT_TYPES})])
        self.assertEqual(len(result.failures), 1)
        self.assertIn("gold gate", result.failures[0].reason)

    def test_empty_input(self):
        result = Pipeline().run([])
        self.assertEqual(result.metrics()["input"], 0)
        self.assertEqual(result.effective_purity, 0.0)
        self.assertEqual(result.failure_rate, 0.0)

    def test_pipeline_validation(self):
        with self.assertRaises(ValueError):
            Pipeline(stages=[])
        with self.assertRaises(ValueError):
            Pipeline(stages=[Stage("x", 1), Stage("x", 1)])

    def test_transmute_single(self):
        gold, failure, stats = Pipeline().transmute(dirty(missing=0.5))
        self.assertIsNotNone(gold)
        self.assertIsNone(failure)
        self.assertEqual(len(stats), 5)
        gold, failure, _ = Pipeline().transmute(dirty(missing=0.99, malformed=0.99))
        self.assertIsNone(gold)
        self.assertIsNotNone(failure)

    def test_deterministic(self):
        records = generate_dirty(50, seed=7, level=0.6)
        a = Pipeline().run(records).metrics()
        b = Pipeline().run(records).metrics()
        self.assertEqual(a, b)

    def test_purity_improves_monotonically_per_record(self):
        for record in generate_dirty(30, seed=2, level=0.8):
            gold, failure, _ = Pipeline().transmute(record)
            if gold is not None:
                self.assertGreaterEqual(gold.purity, record.purity)
                self.assertLessEqual(gold.impurity, GOLD_MAX_IMPURITY)


class CatalystTest(unittest.TestCase):
    def test_identical_signatures_hit_and_cost_less(self):
        records = [dirty(f"r{i}", missing=0.5, stale=0.25) for i in range(10)]
        plain = Pipeline().run(records)
        cache = CatalystCache()
        catalysed = Pipeline(catalyst=cache).run(records)
        self.assertGreater(cache.hits, 0)
        self.assertLess(catalysed.total_cost, plain.total_cost)
        # Identical records: cached outcomes are exact, purity unchanged.
        self.assertAlmostEqual(catalysed.mean_output_purity,
                               plain.mean_output_purity)
        self.assertEqual(cache.approximate_hits, 0)
        self.assertTrue(any("catalyst hit" in note
                            for note in catalysed.outputs[-1].provenance))

    def test_approximate_hits_counted_as_staleness_risk(self):
        # Same quantised signature, different exact severities.
        records = [dirty("a", missing=0.51), dirty("b", missing=0.52)]
        cache = CatalystCache(quantum=0.05)
        Pipeline(catalyst=cache).run(records)
        self.assertGreater(cache.approximate_hits, 0)
        self.assertIn("stale", cache.stats()["staleness_risk"].lower())

    def test_failures_are_cached_too(self):
        records = [dirty(f"r{i}", malformed=0.99) for i in range(3)]
        cache = CatalystCache()
        result = Pipeline(catalyst=cache).run(records)
        self.assertEqual(len(result.failures), 3)
        self.assertGreater(cache.hits, 0)
        self.assertTrue(all("malformed" in f.reason for f in result.failures))

    def test_capacity_evicts_lru(self):
        cache = CatalystCache(capacity=4)
        records = [dirty(f"r{i}", missing=i / 20) for i in range(20)]
        Pipeline(catalyst=cache).run(records)
        self.assertLessEqual(len(cache), 4)
        self.assertGreater(cache.evictions, 0)

    def test_clear_and_validation(self):
        cache = CatalystCache()
        Pipeline(catalyst=cache).run([dirty(missing=0.5)])
        self.assertGreater(len(cache), 0)
        cache.clear()
        self.assertEqual(len(cache), 0)
        for kwargs in ({"quantum": 0}, {"capacity": 0},
                       {"hit_cost_fraction": 1.5}):
            with self.assertRaises(ValueError):
                CatalystCache(**kwargs)

    def test_hit_rate_and_stage_cache_accounting(self):
        cache = CatalystCache()
        result = Pipeline(catalyst=cache).run(
            [dirty(f"r{i}", missing=0.5) for i in range(5)])
        self.assertEqual(sum(s.cache_hits for s in result.stage_stats), cache.hits)
        self.assertEqual(sum(s.cache_misses for s in result.stage_stats), cache.misses)
        self.assertGreater(cache.hit_rate, 0.5)


class SimTest(unittest.TestCase):
    def test_generator_deterministic_per_seed(self):
        a = generate_dirty(30, seed=42, level=0.5)
        b = generate_dirty(30, seed=42, level=0.5)
        c = generate_dirty(30, seed=43, level=0.5)
        self.assertEqual([r.impurities for r in a], [r.impurities for r in b])
        self.assertEqual([r.fields for r in a], [r.fields for r in b])
        self.assertNotEqual([r.impurities for r in a], [r.impurities for r in c])

    def test_generator_rates_and_validation(self):
        clean = generate_dirty(50, seed=1, level=0.0)
        self.assertTrue(all(r.impurity <= 0.1 for r in clean))
        filthy = generate_dirty(50, seed=1, level=1.0)
        self.assertTrue(all(r.impurity >= 0.3 for r in filthy))
        only_missing = generate_dirty(20, seed=1, dirt_rates={"missing": 1.0})
        self.assertTrue(all(r.impurities["missing"] >= 0.3 for r in only_missing))
        self.assertTrue(all(r.impurities["stale"] <= 0.1 for r in only_missing))
        with self.assertRaises(ValueError):
            generate_dirty(-1)
        with self.assertRaises(ValueError):
            generate_dirty(1, level=1.5)
        with self.assertRaises(ValueError):
            generate_dirty(1, dirt_rates={"bogus": 0.5})
        with self.assertRaises(ValueError):
            generate_dirty(1, level=0.5, dirt_rates={"missing": 0.5})
        self.assertEqual(generate_dirty(0), [])

    def test_generator_dirties_fields_to_match(self):
        records = generate_dirty(50, seed=5, level=1.0)
        self.assertTrue(any(r.fields["age"] == "not-a-number" for r in records))
        self.assertTrue(any(r.fields["updated_days_ago"] >= 365 for r in records))
        self.assertTrue(any("duplicate_of" in r.fields for r in records))
        self.assertTrue(all(r.provenance == ["generated:lead"] for r in records))

    def test_baseline_same_cost_model_cheaper_and_dirtier(self):
        records = generate_dirty(300, seed=1, level=0.5)
        pipe = Pipeline().run(records)
        base = single_pass_etl(records)
        self.assertEqual(base.stage_stats[0].name, BASELINE_STAGE.name)
        self.assertLess(base.total_cost, pipe.total_cost)
        self.assertLess(base.effective_purity, pipe.effective_purity)

    def test_scenario_runner_shape_and_determinism(self):
        a = run_scenario(n=200, seed=9, level=0.4, use_catalyst=True)
        b = run_scenario(n=200, seed=9, level=0.4, use_catalyst=True)
        self.assertEqual(a, b)
        for side in ("pipeline", "baseline"):
            for key in ("gold", "failures", "failure_rate",
                        "mean_output_purity", "effective_purity",
                        "total_cost", "cost_per_gold", "stages"):
                self.assertIn(key, a[side])
        self.assertIsNotNone(a["catalyst"])
        self.assertGreater(a["pipeline"]["effective_purity"],
                           a["baseline"]["effective_purity"])
        self.assertGreater(a["pipeline"]["total_cost"],
                           a["baseline"]["total_cost"])
        self.assertLess(a["input_mean_purity"],
                        a["baseline"]["effective_purity"])

    def test_scenario_without_catalyst_and_empty(self):
        s = run_scenario(n=50, seed=0, dirt_rates={"stale": 0.8})
        self.assertIsNone(s["catalyst"])
        self.assertEqual(s["dirt_rates"]["stale"], 0.8)
        empty = run_scenario(n=0, seed=0)
        self.assertEqual(empty["pipeline"]["input"], 0)
        self.assertEqual(empty["input_mean_purity"], 0.0)

    def test_catalyst_scenario_cheaper_than_plain(self):
        plain = run_scenario(n=300, seed=4, level=0.3)
        catalysed = run_scenario(n=300, seed=4, level=0.3, use_catalyst=True)
        self.assertLess(catalysed["pipeline"]["total_cost"],
                        plain["pipeline"]["total_cost"])
        self.assertGreater(catalysed["catalyst"]["hits"], 0)


if __name__ == "__main__":
    unittest.main()
