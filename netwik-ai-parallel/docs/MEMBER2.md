# Netwik AI - Member 2 (ML + RCA)

Folders: `data/` (download + cleaning scripts), `src/ml/` (features, classifier, training),
`src/rca/` (graph, ranking, explanations, scenario truth, evaluation), `tests/`, `models/`.
Member 1 and Member 3 code is untouched. `src/common/schema.py` is shared: agree it with the team.

## Run
    pip install -r requirements-member2.txt
    python -m src.ml.train                      # synthetic only; model + METRICS.md in models/
    python data/download_data.py --bgl          # needs network; verify URLs/licences first
    python data/clean_bgl.py ...                # see its --help
    python -m src.ml.train --bgl data/clean/bgl_clean.csv   # retrain with BGL
    python -m src.rca.evaluation                # top-1 root-cause accuracy per scenario
    python -m pytest tests

## Contracts for Member 1 / Member 3
- `from src.ml.classifier import classify, init_worker` -> `classify(batch)` returns
  `[{alarm, is_threat, confidence, p_threat}]`. Use `initializer=init_worker` in the pool
  (loads model and graph once per worker; no shared mutable state).
- `from src.rca.ranking import rank_root_cause` -> `rank_root_cause(incident, graph=None)` returns
  `{root, confidence, path, affected_sites, ...}` plus explanation, impact_ranking, mechanism.
  `rank_root_causes` returns several roots (concurrent faults).
- Injector (Member 3): `site_id` must be a graph node id (`src/rca/graph.py`, 66 nodes:
  `TWR-BLR-01`, `FIB-BLR-1`, `PWR-HYD-2`, `AGG-BLR`, `CORE-1`, `NMS-CONFIG`).
  Alarm types: use the classifier vocabulary in `src/ml/synthetic.py`
  (e.g. LOS, LINK_DOWN, CELL_OUTAGE, AC_MAINS_FAIL, CONFIG_MISMATCH; noise: LINK_FLAP-style minor/info types).
  Severity 4 for real faults. See `src/rca/scenario_truth.py` for ground truth of the 5 scenarios.
- Run classify first, then RCA on the threat alarms (as `evaluation.py` does).

## Metrics (measured here)
Synthetic test set only (see `models/METRICS.md`). RCA top-1 accuracy per scenario:
`python -m src.rca.evaluation` (50 trials each, own simulator, so optimistic).

## Honest caveats
- BGL is supercomputer data, not telecom; its layer mapping is an assumption.
- The demo is a replay of public data, not a live network.
- Real BGL and Huawei data were NOT downloaded or tested in the build sandbox (no network).
  The shipped model is trained on synthetic data; retrain with BGL for real BGL metrics.
- Dataset URLs in `download_data.py` are unverified; check them and licences (`data/DATASETS.md`).
- Learned dependencies from co-occurrence are correlations, not proven dependencies.

## Real-time suitability (what Member 2 owns)
The streaming loop, injector, 5 scenario playback, API and dashboard belong to Members 1 and 3.
Member 2's functions are built to sit inside that loop:
- Measured here (small demo batches, one process): `classify` ~7 ms per batch of ~15 alarms
  (first call slower while loading), `rank_root_cause` ~1-4 ms per incident. Your machine will differ; re-measure.
- Both accept `Alarm` objects or JSON dicts, any order, and never mutate inputs or global state.
- Empty input: `classify([]) -> []`; `rank_root_cause([])` returns `root: None`, `confidence: 0.0`, empty lists.
- Unknown site ids are returned with `mechanism: "unmapped"` and low confidence.
- Works with `fork` and `spawn` pools (Windows/macOS) when `initializer=init_worker` is used.
- Call from the project root, or add it to `PYTHONPATH`; the model path is resolved from the package location.
