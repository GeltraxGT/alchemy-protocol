#!/usr/bin/env python3
"""Benchmark: staged transmutation pipeline vs single-pass ETL.

Runs seeded scenarios from the core package (``alchemy.sim``) across
dirt levels and writes ``bench/results.json``.  All input is simulated;
see SPEC.md sections 10 and 13 for methodology and honest limits.

If the core package is absent or incompatible this script refuses:
exit status 2, nothing written.  Results are never fabricated.

Usage:
    python3 bench/bench.py [--records N] [--out PATH]
    bin/alchemy bench
"""

from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

DIRT_LEVELS = (0.0, 0.1, 0.25, 0.5, 0.75)
SEEDS = (20261213, 20261214, 20261215)
DEFAULT_RECORDS = 500
RESULTS_PATH = Path(__file__).resolve().parent / "results.json"

_RUNNER_NAMES = ("run_scenario", "run_scenarios", "scenario", "simulate",
                 "run_benchmark", "evaluate", "run")


class CoreUnavailable(Exception):
    """Core package missing or incompatible; caller exits 2."""


def _load_runner():
    """Return the core scenario runner callable, or raise CoreUnavailable."""
    try:
        from alchemy import sim
    except Exception as exc:
        raise CoreUnavailable(
            "core 'alchemy' package is missing or incompatible (%r); "
            "benchmark not run, no results written." % (exc,))
    for name in _RUNNER_NAMES:
        fn = getattr(sim, name, None)
        if callable(fn):
            return fn
    raise CoreUnavailable(
        "alchemy.sim exposes no scenario runner (looked for %s); "
        "benchmark not run, no results written." % (", ".join(_RUNNER_NAMES),))


def _call_runner(runner, seed, dirt_rate, n_records):
    """Call runner passing only the parameters it declares (by synonym)."""
    wanted = {
        "seed": seed,
        "dirt_rate": dirt_rate, "dirt": dirt_rate, "dirt_level": dirt_rate,
        "rate": dirt_rate, "level": dirt_rate, "use_catalyst": True,
        "n_records": n_records, "records": n_records, "count": n_records,
        "n": n_records, "size": n_records,
    }
    try:
        params = inspect.signature(runner).parameters
    except (TypeError, ValueError):
        params = {}
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        kwargs = {"seed": seed, "dirt_rate": dirt_rate, "n_records": n_records}
    else:
        kwargs = {k: v for k, v in wanted.items() if k in params}
        # One synonym per concept at most.
        seen = set()
        for key in list(kwargs):
            concept = ("seed" if key == "seed" else
                       "dirt" if key in ("dirt_rate", "dirt", "dirt_level", "rate", "level")
                       else "catalyst" if key == "use_catalyst" else "n")
            if concept in seen:
                del kwargs[key]
            seen.add(concept)
    if not kwargs:
        raise CoreUnavailable(
            "scenario runner %r declares no recognised parameters; "
            "refusing to guess its calling convention." % (runner,))
    return runner(**kwargs)


def _as_dict(obj):
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "__dict__"):
        return vars(obj)
    return None


def _pick(mapping, names):
    for name in names:
        value = mapping.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


_PURITY = ("effective_purity", "mean_output_purity", "purity", "mean_purity", "avg_purity", "final_purity",
           "accepted_purity", "mean_accepted_purity")
_COST = ("cost", "total_cost", "mean_cost", "cost_per_record",
         "cost_per_input", "avg_cost")
_FAILURES = ("failures", "failure_count", "failed", "failed_count",
             "rejected", "rejected_count", "rejections")
_ACCEPTED = ("accepted", "accepted_count", "output_count", "succeeded",
             "gold", "gold_count")


def _metrics(mapping, prefix=None):
    """Extract purity/cost/failures from a mapping (optionally prefixed)."""
    if mapping is None:
        return None
    if prefix:
        mapping = {k[len(prefix):]: v for k, v in mapping.items()
                   if k.startswith(prefix)}
    purity = _pick(mapping, _PURITY)
    cost = _pick(mapping, _COST)
    if purity is None or cost is None:
        return None
    return {
        "purity": purity,
        "cost": cost,
        "failures": _pick(mapping, _FAILURES),
        "accepted": _pick(mapping, _ACCEPTED),
    }


def normalize_result(raw):
    """Normalise a core scenario result to pipeline/baseline metrics.

    Accepts nested ({'pipeline': {...}, 'baseline': {...}}) or flat
    prefixed ({'pipeline_purity': ..., 'etl_cost': ...}) shapes.
    Raises CoreUnavailable if purity+cost for both sides cannot be
    found -- numbers are never invented to fill a gap.
    """
    data = _as_dict(raw)
    if data is None:
        raise CoreUnavailable("scenario runner returned %r, not a mapping; "
                              "refusing to fabricate metrics." % (type(raw),))
    pipeline = baseline = None
    for key in ("pipeline", "alchemy", "transmutation", "staged"):
        pipeline = _metrics(_as_dict(data.get(key))) or pipeline
    for key in ("baseline", "etl", "single_pass", "singlepass"):
        baseline = _metrics(_as_dict(data.get(key))) or baseline
    if pipeline is None:
        for prefix in ("pipeline_", "alchemy_", "staged_"):
            pipeline = _metrics(data, prefix) or pipeline
    if baseline is None:
        for prefix in ("baseline_", "etl_", "single_pass_"):
            baseline = _metrics(data, prefix) or baseline
    if pipeline is None or baseline is None:
        raise CoreUnavailable(
            "scenario result lacks purity/cost for %s; refusing to "
            "fabricate metrics. Keys seen: %s"
            % ("pipeline" if pipeline is None else "baseline",
               sorted(str(k) for k in data)))
    catalyst_src = _as_dict(data.get("catalyst")) or _as_dict(data.get("cache")) \
        or _as_dict(data.get("pipeline")) or data
    pipeline["catalyst_hits"] = _pick(
        catalyst_src, ("catalyst_hits", "cache_hits", "hits"))
    pipeline["catalyst_misses"] = _pick(
        catalyst_src, ("catalyst_misses", "cache_misses", "misses"))
    return {"pipeline": pipeline, "baseline": baseline}


def run_one(dirt_rate, seed=SEEDS[0], n_records=DEFAULT_RECORDS, runner=None):
    """Run one real scenario through the core; raise CoreUnavailable if absent."""
    runner = runner or _load_runner()
    return normalize_result(_call_runner(runner, seed, dirt_rate, n_records))


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def summarize(rows):
    """Aggregate per-run rows by dirt level; deltas computed, not asserted."""
    by_level = {}
    for row in rows:
        by_level.setdefault(row["dirt_rate"], []).append(row)
    summary = []
    for dirt in sorted(by_level):
        group = by_level[dirt]
        entry = {"dirt_rate": dirt, "runs": len(group)}
        for side in ("pipeline", "baseline"):
            entry[side] = {
                metric: _mean([r[side][metric] for r in group])
                for metric in ("purity", "cost", "failures", "accepted")
            }
        entry["pipeline"]["catalyst_hits"] = _mean(
            [r["pipeline"]["catalyst_hits"] for r in group])
        entry["pipeline"]["catalyst_misses"] = _mean(
            [r["pipeline"]["catalyst_misses"] for r in group])
        entry["delta"] = {
            "purity_pipeline_minus_baseline":
                entry["pipeline"]["purity"] - entry["baseline"]["purity"],
            "cost_pipeline_minus_baseline":
                entry["pipeline"]["cost"] - entry["baseline"]["cost"],
        }
        summary.append(entry)
    return summary


def run_benchmark(n_records=DEFAULT_RECORDS, dirt_levels=DIRT_LEVELS,
                  seeds=SEEDS):
    runner = _load_runner()
    rows = []
    for dirt in dirt_levels:
        for seed in seeds:
            result = run_one(dirt, seed=seed, n_records=n_records,
                             runner=runner)
            rows.append({"dirt_rate": dirt, "seed": seed, **result})
    return {
        "benchmark": "alchemy-protocol: staged pipeline vs single-pass ETL",
        "simulation": True,
        "note": "Seeded simulated dirt; invented costs/profiles. "
                "See SPEC.md sections 10 and 13.",
        "records_per_run": n_records,
        "dirt_levels": list(dirt_levels),
        "seeds": list(seeds),
        "summary_by_dirt_level": summarize(rows),
        "runs": rows,
    }


def format_table(summary):
    lines = [
        "%-8s | %-28s | %-28s" % ("dirt", "pipeline (staged)", "single-pass ETL"),
        "%-8s | %-28s | %-28s" % ("", "purity / cost / failures",
                                   "purity / cost / failures"),
    ]
    for entry in summary:
        def cell(side):
            m = entry[side]
            fail = "n/a" if m["failures"] is None else "%.1f" % m["failures"]
            return "%.4f / %.2f / %s" % (m["purity"], m["cost"], fail)
        lines.append("%-8.2f | %-28s | %-28s"
                     % (entry["dirt_rate"], cell("pipeline"), cell("baseline")))
    return "\n".join(lines)


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # usage errors are exit 1; 2 means core absent
        self.print_usage(sys.stderr)
        print("error: %s" % message, file=sys.stderr)
        raise SystemExit(1)


def main(argv=None):
    parser = _Parser(
        prog="bench.py",
        description="Staged pipeline vs single-pass ETL (simulated).")
    parser.add_argument("--records", type=int, default=DEFAULT_RECORDS)
    parser.add_argument("--out", type=Path, default=RESULTS_PATH)
    args = parser.parse_args(argv)
    if args.records <= 0:
        parser.error("--records must be positive")
    try:
        results = run_benchmark(n_records=args.records)
    except CoreUnavailable as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print("Alchemy Protocol benchmark (seeded simulation, not real data)")
    print(format_table(results["summary_by_dirt_level"]))
    print("wrote %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
