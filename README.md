# Alchemy Protocol

Transmutation pipelines: raw **lead** records — missing fields, malformed
values, duplicates, outliers, stale copies — refined through five stages
(calcination, dissolution, separation, distillation, coagulation) into
**gold**. A philosopher's-stone catalyst cache memoises stage outcomes by
impurity signature; records too impure for a vessel are rejected as slag,
counted with reasons, never quietly dropped.

Crazy Concepts slate 7 · [Live demo](https://geltraxgt.github.io/alchemy-protocol/) · [SPEC.md](SPEC.md)

![Alchemy lab demo](docs/screenshots/demo.png)
![Transmuting batches](docs/screenshots/transmute.gif)

## Design

- Five specialist stages, each with a cost, a removal profile per dirt type,
  and a tolerance limit. Distillation is the expensive generalist;
  coagulation is the cheap gold gate (impurity ≤ 0.30).
- **Effective purity** counts failures as 0, so rejecting everything dirty
  cannot game the score. Purity, yield, failures and cost are reported
  jointly, always.
- **Philosopher's stone**: stage outcomes memoised by quantised impurity
  signature; hits pay 10% of stage cost. Staleness is counted, not hidden —
  `approximate_hits` tracks hits whose exact severities differed from the
  cached record (the signature ignores field values).
- Single-pass ETL baseline under the same cost model: one cleaning pass,
  weaker removal, looser gate, cost 4/record vs the pipeline's ~13.5.

## Benchmark (real run, `bench/results.json`, 500 records × 3 seeds)

| dirt | pipeline purity | ETL purity | pipeline cost | ETL cost | pipeline failures | ETL failures |
|---:|---:|---:|---:|---:|---:|---:|
| 0.00 | 0.9958 | 0.9696 | **1,286** | 2,000 | 0.0 | 0.0 |
| 0.10 | 0.9853 | 0.9301 | 2,998 | **2,000** | 1.7 | 2.7 |
| 0.25 | 0.9675 | 0.8620 | 4,828 | **2,000** | 5.3 | 9.3 |
| 0.50 | 0.9462 | 0.7672 | 6,209 | **2,000** | 8.0 | 14.7 |
| 0.75 | 0.9169 | 0.6448 | 6,403 | **2,000** | 14.7 | 41.7 |

Honest reading: staged refinement buys purity and yield, at roughly
**3× the cost** once dirt is real — purity is bought, not saved. The one
cheap regime is clean input, where the catalyst cache hits almost
everything (2,211 hits vs 289 misses) and the pipeline undercuts even
single-pass. That is also the warning: the stone is fastest exactly when
it has least to check, and most of its hits are approximate — if dirt
semantics drift, cached outcomes go stale silently. At dirt 0.75 the
pipeline still fails 14.7 records per 500; no stage sequence fixes input
that is mostly slag.

## Run it

```bash
./bin/alchemy demo
./bin/alchemy bench        # writes bench/results.json
./bin/alchemy transmute --dirt 0.5 --seed 42 --records 200
python3 -m unittest discover -s tests
```

Exit codes: 0 success, 2 core missing/incompatible, 1 usage.

## Honest limits

Simulation with invented dirt, costs and removal profiles — numbers measure
the mechanism, not a real pipeline. Purity measures impurity the stages
know how to see; dirt of a kind no vessel recognises sails through as
"gold". Catalyst signature ignores field values, so approximate hits can
apply the wrong outcome. No real data, schema evolution, or streaming.
The demo is a labelled in-browser simulation mirroring the stage model,
not byte-identical to the Python core.

MIT licence.
