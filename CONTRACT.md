# Alchemy Protocol — binding contract

Transmutation pipelines: raw "lead" records refined through stages
(calcination, dissolution, separation, distillation, coagulation) into
"gold", with a philosopher's-stone catalyst cache, failed transmutations,
and per-stage purity accounting. Python stdlib only. Simulation, labelled.

## Slice A — core (`alchemy/` package, `tests/test_core.py`)
- `alchemy/core.py`: `Record` (fields dict, impurity score 0..1, provenance
  list), `Stage` definitions with cost + impurity-removal profile per dirt
  type (missing, malformed, duplicate, outlier, stale), `Pipeline` running
  stages in order, per-stage purity + cost accounting, failure when a stage
  cannot handle a record (record rejected with reason, counted), catalyst
  cache: philosopher's stone memoises stage outcomes for identical impurity
  signatures, with hit/miss accounting and a stated staleness risk.
- `alchemy/sim.py`: seeded dirty-input generator (dirt rates parameterised),
  single-pass ETL baseline (one cleaning pass, same cost model), scenario
  runner returning purity/cost/failure metrics for both.
- Deterministic per seed. No fabricated numbers anywhere.

## Slice B — SPEC + bench + CLI (`SPEC.md`, `bench/`, `bin/alchemy`, `tests/test_bench_cli.py`)
- RFC-style SPEC (explicitly not IETF): stage model, purity definition,
  catalyst cache semantics + staleness, failure taxonomy, honest limits.
- `bench/bench.py` runs real scenarios vs single-pass ETL across dirt levels,
  writes `bench/results.json`; refuses (exit 2) if core absent — never fabricate.
- CLI `bin/alchemy demo|bench|transmute`, exit 0/2/1.

## Slice C — demo (`web/`, `index.html`, `tests/test_demo.py`)
- Self-contained alchemy lab: stages as vessels, records flowing lead→gold,
  dirt slider, catalyst toggle, purity/cost counters in words, failed
  transmutations shown, labelled in-browser simulation, loading state,
  keyboard + reduced-motion, zero external resources.

## Integration
Real benchmark numbers in README with honest losses, screenshots/GIF,
fresh-clone verification, CI green, Pages 200, exec-bit fix if API push drops it.
