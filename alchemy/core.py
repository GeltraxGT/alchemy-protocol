"""Core transmutation pipeline for Alchemy Protocol.

Simulation, labelled as such: this models data-cleaning pipelines as
alchemical stages. "Lead" records carry quantified dirt (impurities);
each stage removes a fraction of each dirt type at a cost, may reject a
record it cannot handle, and appends to the record's provenance. The
philosopher's-stone catalyst cache memoises stage outcomes by impurity
signature so repeated dirt patterns are cheaper to refine -- at a stated
staleness risk (see :class:`CatalystCache`).

Purity definition: ``purity = 1 - impurity`` where ``impurity`` is the
mean severity across the five dirt types, each severity in ``0..1``.
Costs are abstract units in a single shared cost model, so the pipeline
and the single-pass ETL baseline in :mod:`alchemy.sim` are comparable.
Stdlib only, deterministic: no randomness lives in this module.
"""

from __future__ import annotations

import copy
from collections import OrderedDict
from dataclasses import dataclass, field

DIRT_TYPES = ("missing", "malformed", "duplicate", "outlier", "stale")

# A record whose post-coagulation impurity exceeds this is not "gold".
GOLD_MAX_IMPURITY = 0.30


def _check_severities(impurities):
    unknown = set(impurities) - set(DIRT_TYPES)
    if unknown:
        raise ValueError(f"unknown dirt type(s): {sorted(unknown)}")
    for kind, sev in impurities.items():
        if not isinstance(sev, (int, float)) or isinstance(sev, bool):
            raise ValueError(f"severity for {kind!r} must be a number")
        if not 0.0 <= float(sev) <= 1.0:
            raise ValueError(f"severity for {kind!r} must be in 0..1, got {sev}")


@dataclass
class Record:
    """A unit of raw ("lead") or refined ("gold") data.

    ``fields`` is the payload dict, ``impurities`` maps each dirt type to
    a severity in ``0..1`` (absent means 0), and ``provenance`` is the
    ordered list of stage notes the record has passed through.
    """

    id: str
    fields: dict = field(default_factory=dict)
    impurities: dict = field(default_factory=dict)
    provenance: list = field(default_factory=list)

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id:
            raise ValueError("record id must be a non-empty string")
        if not isinstance(self.fields, dict):
            raise ValueError("fields must be a dict")
        _check_severities(self.impurities)
        # Normalise: every dirt type present, float severities.
        self.impurities = {k: float(self.impurities.get(k, 0.0)) for k in DIRT_TYPES}
        self.provenance = list(self.provenance)

    @property
    def impurity(self) -> float:
        """Mean dirt severity, 0 (pure) .. 1 (all lead)."""
        return sum(self.impurities.values()) / len(DIRT_TYPES)

    @property
    def purity(self) -> float:
        return 1.0 - self.impurity

    def signature(self, quantum: float = 0.05) -> tuple:
        """Quantised impurity signature used by the catalyst cache.

        Severities are rounded to the nearest ``quantum`` so near-identical
        dirt patterns share a cache entry. That quantisation is exactly
        where the staleness risk comes from: two records with the same
        signature need not have identical severities or fields.
        """
        if quantum <= 0:
            raise ValueError("quantum must be positive")
        return tuple(round(round(self.impurities[k] / quantum) * quantum, 10)
                     for k in DIRT_TYPES)

    def clone(self) -> "Record":
        return Record(self.id, copy.deepcopy(self.fields),
                      dict(self.impurities), list(self.provenance))


@dataclass(frozen=True)
class Stage:
    """One refining stage.

    ``removal`` maps dirt type -> fraction of its severity this stage
    removes (absent = 0). ``cost`` is charged per record that enters the
    stage (cache hits pay ``CatalystCache.hit_cost_fraction`` of it).
    ``tolerance`` maps dirt type -> maximum severity the stage can
    handle; a record above tolerance on any listed type is rejected with
    a reason instead of being silently mangled. ``max_impurity_out``, if
    set, rejects records still dirtier than that after the stage.
    """

    name: str
    cost: float
    removal: dict = field(default_factory=dict)
    tolerance: dict = field(default_factory=dict)
    max_impurity_out: float | None = None
    description: str = ""

    def __post_init__(self):
        if self.cost < 0:
            raise ValueError("stage cost must be >= 0")
        for label, mapping in (("removal", self.removal), ("tolerance", self.tolerance)):
            unknown = set(mapping) - set(DIRT_TYPES)
            if unknown:
                raise ValueError(f"{label}: unknown dirt type(s) {sorted(unknown)}")
            for kind, value in mapping.items():
                if not 0.0 <= float(value) <= 1.0:
                    raise ValueError(f"{label}[{kind!r}] must be in 0..1")
        if self.max_impurity_out is not None and not 0.0 <= self.max_impurity_out <= 1.0:
            raise ValueError("max_impurity_out must be in 0..1")

    def failure_reason(self, record: Record) -> str | None:
        """Reason this stage cannot handle ``record`` on entry, or None."""
        for kind in DIRT_TYPES:
            limit = self.tolerance.get(kind)
            if limit is not None and record.impurities[kind] > limit:
                return (f"{self.name}: {kind} severity "
                        f"{record.impurities[kind]:.2f} exceeds tolerance {limit:.2f}")
        return None

    def apply(self, record: Record) -> Record:
        """Return a refined copy; the input record is never mutated."""
        out = record.clone()
        for kind in DIRT_TYPES:
            frac = float(self.removal.get(kind, 0.0))
            out.impurities[kind] = record.impurities[kind] * (1.0 - frac)
        out.provenance.append(
            f"{self.name}: impurity {record.impurity:.3f} -> {out.impurity:.3f}")
        return out


def default_stages() -> list:
    """The five classical stages, in order.

    Specialisation is the point: calcination burns malformed/outlier
    dirt, dissolution imputes missing and refreshes stale, separation
    removes duplicates, distillation polishes everything at high cost,
    coagulation finalises cheaply and enforces the gold gate. No single
    stage handles every dirt type well -- that is the honest trade-off
    against one general-purpose ETL pass.
    """
    return [
        Stage("calcination", cost=2.0,
              removal={"malformed": 0.70, "outlier": 0.40, "stale": 0.10,
                       "missing": 0.05},
              tolerance={"malformed": 0.98},
              description="Burn off malformed values and gross outliers."),
        Stage("dissolution", cost=3.0,
              removal={"missing": 0.65, "stale": 0.55, "malformed": 0.20,
                       "outlier": 0.10},
              tolerance={"missing": 0.98},
              description="Dissolve gaps: impute missing, refresh stale."),
        Stage("separation", cost=2.5,
              removal={"duplicate": 0.85, "outlier": 0.60, "malformed": 0.15},
              tolerance={"duplicate": 0.99},
              description="Separate duplicates and remaining outliers."),
        Stage("distillation", cost=5.0,
              removal={"missing": 0.50, "malformed": 0.50, "duplicate": 0.50,
                       "outlier": 0.50, "stale": 0.50},
              description="Expensive polish of every dirt type."),
        Stage("coagulation", cost=1.0,
              removal={k: 0.15 for k in DIRT_TYPES},
              max_impurity_out=GOLD_MAX_IMPURITY,
              description="Finalise; reject anything not yet gold."),
    ]


@dataclass
class Failure:
    record_id: str
    stage: str
    reason: str


@dataclass
class StageStats:
    name: str
    entered: int = 0
    passed: int = 0
    failed: int = 0
    cost: float = 0.0
    cache_hits: int = 0
    cache_misses: int = 0
    _purity_in: float = 0.0
    _purity_out: float = 0.0

    @property
    def mean_purity_in(self) -> float:
        return self._purity_in / self.entered if self.entered else 0.0

    @property
    def mean_purity_out(self) -> float:
        return self._purity_out / self.passed if self.passed else 0.0

    def to_dict(self) -> dict:
        return {"name": self.name, "entered": self.entered,
                "passed": self.passed, "failed": self.failed,
                "cost": round(self.cost, 6),
                "cache_hits": self.cache_hits, "cache_misses": self.cache_misses,
                "mean_purity_in": round(self.mean_purity_in, 6),
                "mean_purity_out": round(self.mean_purity_out, 6)}


@dataclass
class PipelineResult:
    outputs: list = field(default_factory=list)    # gold Records
    failures: list = field(default_factory=list)   # Failure objects
    stage_stats: list = field(default_factory=list)
    total_cost: float = 0.0
    input_count: int = 0

    @property
    def failure_rate(self) -> float:
        return len(self.failures) / self.input_count if self.input_count else 0.0

    @property
    def mean_output_purity(self) -> float:
        if not self.outputs:
            return 0.0
        return sum(r.purity for r in self.outputs) / len(self.outputs)

    @property
    def effective_purity(self) -> float:
        """Mean purity counting every failure as purity 0.

        This is the number that cannot be gamed by rejecting dirty
        records: a pipeline that only passes clean input scores badly.
        """
        if not self.input_count:
            return 0.0
        return sum(r.purity for r in self.outputs) / self.input_count

    @property
    def cost_per_gold(self) -> float | None:
        return self.total_cost / len(self.outputs) if self.outputs else None

    def metrics(self) -> dict:
        return {"input": self.input_count, "gold": len(self.outputs),
                "failures": len(self.failures),
                "failure_rate": round(self.failure_rate, 6),
                "mean_output_purity": round(self.mean_output_purity, 6),
                "effective_purity": round(self.effective_purity, 6),
                "total_cost": round(self.total_cost, 6),
                "cost_per_gold": (round(self.cost_per_gold, 6)
                                  if self.cost_per_gold is not None else None),
                "stages": [s.to_dict() for s in self.stage_stats]}


class CatalystCache:
    """Philosopher's stone: memoises stage outcomes by impurity signature.

    Key = ``(stage name, quantised impurity signature)``; value = the
    outcome (resulting impurities, or the failure reason) first computed
    for that signature. A hit costs ``hit_cost_fraction`` of the stage
    cost instead of the full cost.

    **Staleness risk (stated, and counted):** the signature quantises
    severities and ignores field values entirely. A hit therefore applies
    another record's outcome to this one. If this record's exact
    severities differ from the cached record's, the applied impurities
    are an approximation -- counted in ``approximate_hits`` -- and if the
    underlying fields changed meaning since the entry was stored, the
    cached outcome can be plain wrong for the new data. The cache has no
    way to know. Mitigations available here: a finer ``quantum``, a
    bounded ``capacity`` with LRU eviction, and ``clear()`` between
    batches whose dirt semantics may have drifted.
    """

    STALENESS_RISK = (
        "Cache hits apply a previous record's stage outcome to any record "
        "with the same quantised impurity signature, ignoring field values. "
        "If dirt semantics drift, cached outcomes go stale silently; "
        "approximate_hits counts hits whose exact severities differed.")

    def __init__(self, quantum: float = 0.05, capacity: int = 512,
                 hit_cost_fraction: float = 0.1):
        if quantum <= 0:
            raise ValueError("quantum must be positive")
        if capacity < 1:
            raise ValueError("capacity must be >= 1")
        if not 0.0 <= hit_cost_fraction <= 1.0:
            raise ValueError("hit_cost_fraction must be in 0..1")
        self.quantum = quantum
        self.capacity = capacity
        self.hit_cost_fraction = hit_cost_fraction
        self._entries = OrderedDict()  # key -> (exact_impurities, outcome)
        self.hits = 0
        self.misses = 0
        self.approximate_hits = 0
        self.evictions = 0

    def __len__(self):
        return len(self._entries)

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0

    def clear(self):
        self._entries.clear()

    def stats(self) -> dict:
        return {"hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hit_rate, 6),
                "approximate_hits": self.approximate_hits,
                "evictions": self.evictions, "size": len(self),
                "quantum": self.quantum, "capacity": self.capacity,
                "staleness_risk": self.STALENESS_RISK}

    def _lookup(self, stage_name, record):
        key = (stage_name, record.signature(self.quantum))
        entry = self._entries.get(key)
        if entry is None:
            self.misses += 1
            return key, None
        self._entries.move_to_end(key)
        self.hits += 1
        exact, outcome = entry
        if any(abs(exact[k] - record.impurities[k]) > 1e-9 for k in DIRT_TYPES):
            self.approximate_hits += 1
        return key, outcome

    def _store(self, key, record, outcome):
        self._entries[key] = (dict(record.impurities), outcome)
        self._entries.move_to_end(key)
        while len(self._entries) > self.capacity:
            self._entries.popitem(last=False)
            self.evictions += 1


class Pipeline:
    """Runs stages in order over records, accounting purity and cost."""

    def __init__(self, stages=None, catalyst: CatalystCache | None = None):
        self.stages = list(stages) if stages is not None else default_stages()
        if not self.stages:
            raise ValueError("pipeline needs at least one stage")
        names = [s.name for s in self.stages]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate stage names: {names}")
        self.catalyst = catalyst

    def _run_stage(self, stage, record, stats):
        """Return (record_or_None, failure_or_None); charge stats."""
        stats.entered += 1
        stats._purity_in += record.purity
        outcome = None
        key = None
        was_hit = False
        if self.catalyst is not None:
            key, outcome = self.catalyst._lookup(stage.name, record)
            if outcome is not None:
                was_hit = True
                stats.cache_hits += 1
                stats.cost += stage.cost * self.catalyst.hit_cost_fraction
            else:
                stats.cache_misses += 1
                stats.cost += stage.cost
        else:
            stats.cost += stage.cost

        if outcome is None:
            reason = stage.failure_reason(record)
            if reason is not None:
                outcome = ("fail", reason)
            else:
                refined = stage.apply(record)
                if (stage.max_impurity_out is not None
                        and refined.impurity > stage.max_impurity_out):
                    outcome = ("fail",
                               f"{stage.name}: impurity {refined.impurity:.3f} "
                               f"still above gold gate {stage.max_impurity_out:.2f}")
                else:
                    outcome = ("ok", dict(refined.impurities))
            if self.catalyst is not None:
                self.catalyst._store(key, record, outcome)

        kind, payload = outcome
        if kind == "fail":
            stats.failed += 1
            return None, Failure(record.id, stage.name, payload)
        out = record.clone()
        out.impurities = dict(payload)
        out.provenance.append(
            f"{stage.name}: impurity {record.impurity:.3f} -> {out.impurity:.3f}"
            + (" (catalyst hit)" if was_hit else ""))
        stats.passed += 1
        stats._purity_out += out.purity
        return out, None

    def transmute(self, record: Record):
        """Run one record through; return (gold_or_None, failure_or_None, stats)."""
        result = self.run([record])
        gold = result.outputs[0] if result.outputs else None
        failure = result.failures[0] if result.failures else None
        return gold, failure, result.stage_stats

    def run(self, records) -> PipelineResult:
        records = list(records)
        result = PipelineResult(input_count=len(records),
                                stage_stats=[StageStats(s.name) for s in self.stages])
        for record in records:
            current = record.clone()  # inputs are never mutated
            failure = None
            for stage, stats in zip(self.stages, result.stage_stats):
                current, failure = self._run_stage(stage, current, stats)
                if failure is not None:
                    break
            if failure is not None:
                result.failures.append(failure)
            else:
                result.outputs.append(current)
        result.total_cost = sum(s.cost for s in result.stage_stats)
        return result
