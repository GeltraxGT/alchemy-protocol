"""Seeded dirty-input generator, single-pass ETL baseline, scenario runner.

Simulation, labelled: dirt is generated from parameterised rates with a
seeded RNG, so every number is reproducible per seed and nothing is
fabricated. The baseline is one general-purpose cleaning pass charged
under the same cost model as the pipeline stages -- it is cheaper per
record and removes less of every dirt type, which is the honest
trade-off the benchmark (Slice B) measures.
"""

from __future__ import annotations

import random

from .core import DIRT_TYPES, CatalystCache, Pipeline, Record, Stage

# One generalist pass: cheaper than the five specialist stages combined
# (13.5 units/record before failures), weaker on every dirt type, and
# with a looser gold gate -- it ships dirtier output rather than
# rejecting as much. Both effects show up in effective_purity.
BASELINE_STAGE = Stage(
    "single-pass-etl", cost=4.0,
    removal={"missing": 0.45, "malformed": 0.45, "duplicate": 0.40,
             "outlier": 0.35, "stale": 0.30},
    tolerance={"malformed": 0.98, "missing": 0.98},
    max_impurity_out=0.45,
    description="One general-purpose cleaning pass (baseline).")


def _rates(dirt_rates, level):
    if dirt_rates is not None and level is not None:
        raise ValueError("pass dirt_rates or level, not both")
    if dirt_rates is not None:
        unknown = set(dirt_rates) - set(DIRT_TYPES)
        if unknown:
            raise ValueError(f"unknown dirt type(s): {sorted(unknown)}")
        rates = {k: float(dirt_rates.get(k, 0.0)) for k in DIRT_TYPES}
    else:
        lvl = 0.3 if level is None else float(level)
        rates = {k: lvl for k in DIRT_TYPES}
    for kind, rate in rates.items():
        if not 0.0 <= rate <= 1.0:
            raise ValueError(f"dirt rate for {kind!r} must be in 0..1")
    return rates


def generate_dirty(n: int, seed: int = 0, dirt_rates: dict | None = None,
                   level: float | None = None) -> list:
    """Generate ``n`` lead records deterministically from ``seed``.

    Each dirt type strikes independently with its rate; a struck type
    gets severity uniform in 0.3..1.0, an unstruck type a small residual
    severity uniform in 0..0.1 (real data is never perfectly clean).
    Field values are dirtied to match: missing -> ``None``, malformed ->
    unparseable age/email, duplicate -> shared email + ``duplicate_of``,
    outlier -> extreme amount, stale -> large ``updated_days_ago``.
    """
    if n < 0:
        raise ValueError("n must be >= 0")
    rates = _rates(dirt_rates, level)
    rng = random.Random(seed)
    records = []
    for i in range(n):
        impurities = {}
        struck = {}
        for kind in DIRT_TYPES:
            struck[kind] = rng.random() < rates[kind]
            impurities[kind] = (rng.uniform(0.3, 1.0) if struck[kind]
                                else rng.uniform(0.0, 0.1))
        fields = {
            "name": f"user-{i}",
            "email": f"user{i}@example.com",
            "age": rng.randint(18, 80),
            "amount": round(rng.uniform(1.0, 500.0), 2),
            "updated_days_ago": rng.randint(0, 30),
        }
        if struck["missing"]:
            fields[rng.choice(["name", "email", "age"])] = None
        if struck["malformed"]:
            fields["age"] = "not-a-number"
            if fields["email"] is not None:
                fields["email"] = fields["email"].replace("@", " at ")
        if struck["duplicate"] and i > 0:
            fields["email"] = records[0].fields.get("email") or fields["email"]
            fields["duplicate_of"] = records[0].id
        if struck["outlier"]:
            fields["amount"] = round(fields["amount"] * rng.uniform(50, 500), 2)
        if struck["stale"]:
            fields["updated_days_ago"] = rng.randint(365, 3000)
        records.append(Record(id=f"rec-{i}", fields=fields,
                              impurities=impurities,
                              provenance=["generated:lead"]))
    return records


def single_pass_etl(records):
    """Run the one-pass baseline; returns a PipelineResult for comparison."""
    return Pipeline(stages=[BASELINE_STAGE]).run(records)


def run_scenario(n: int = 500, seed: int = 0, dirt_rates: dict | None = None,
                 level: float | None = None, use_catalyst: bool = False,
                 catalyst_quantum: float = 0.05) -> dict:
    """Run pipeline and baseline over the *same* generated input.

    Returns purity/cost/failure metrics for both, plus the input's mean
    purity so improvements are stated against where the data started.
    With ``use_catalyst`` the pipeline gets a fresh philosopher's stone
    and its hit/miss/staleness accounting is included.
    """
    records = generate_dirty(n, seed=seed, dirt_rates=dirt_rates, level=level)
    rates = _rates(dirt_rates, level)
    catalyst = CatalystCache(quantum=catalyst_quantum) if use_catalyst else None
    pipeline_result = Pipeline(catalyst=catalyst).run(records)
    baseline_result = single_pass_etl(records)
    out = {
        "n": n, "seed": seed, "dirt_rates": rates,
        "input_mean_purity": round(
            sum(r.purity for r in records) / len(records), 6) if records else 0.0,
        "pipeline": pipeline_result.metrics(),
        "baseline": baseline_result.metrics(),
        "catalyst": catalyst.stats() if catalyst is not None else None,
    }
    return out
