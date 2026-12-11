# Interface contract

All three members code against this file. Change it only through a pull request that the other two members approve.

## 1. Alarm schema (`src/common/schema.py`)

| Field | Type | Meaning |
|---|---|---|
| `ts` | float | Event time in seconds on the dataset's own timeline (not wall clock) |
| `site_id` | str | A node id in the dependency graph (radio site, transport link, power cluster or core) |
| `region` | str | Region name |
| `layer` | str | `power`, `transport`, `radio` or `core` |
| `alarm_type` | str | e.g. `LINK_DOWN`, `CELL_UNAVAILABLE` |
| `severity` | int | 1 (info) to 5 (critical) |
| `message` | str | Free text |
| `synthetic` | bool | `True` for anything produced by the fault injector |

Cleaned real datasets are exchanged as CSV with exactly these columns, sorted or sortable by `ts`.

## 2. Function contracts

| Function | Owner | File | Notes |
|---|---|---|---|
| `replay(source, speed)` | Member 1 | `src/ingest/replay.py` | yields `Alarm` paced by their timestamps. `speed` > 0; `math.inf` = no waiting. Our UI/API use `0` for "max" and `runner.replay_speed()` converts it to `math.inf`. |
| `classify(batch)` | Member 2 | `src/ml/classifier.py` | `list[Alarm] -> list[{alarm, is_threat, confidence, p_threat}]`. Pool initializer: `init_worker`. |
| `rank_root_cause(incident, graph=None)` | Member 2 | `src/rca/ranking.py` | one best root |
| `rank_root_causes(incident, graph=None)` | Member 2 | `src/rca/ranking.py` | all roots, strongest first (concurrent faults). The pipeline uses this one. |
| `run_pipeline(source, workers, emit, topology_cfg, stop=None)` | Member 1 | `src/pipeline/__init__.py` | **not delivered yet**; `src/stubs/pipeline.py` is the stand-in |

The runner (`src/simulator/engine.py`) imports the real ones automatically:

```python
from src.ingest.replay import replay      # a MODULE called replay containing a FUNCTION called replay
from src.pipeline import run_pipeline     # Member 1, when it exists
```

`incident` is `{"alarms": [alarm dict, ...]}` (Member 2's ranker also accepts a plain list of alarms). `graph` is a NetworkX `DiGraph`, edges cause -> symptom, node attributes `layer`, `kind`, `region`, `subscribers`. The graph, its node ids and the ground truth belong to Member 2 (`src/rca/graph.py`, `src/rca/scenario_truth.py`).

Result fields the pipeline maps onto an `incident_card`: `root`, `root_layer`, `root_kind`, `confidence`, `path`, `impact_ranking` (site_id, priority, subscribers), `explanation`, `advice` (shown as `advisory`), `total_alarms`, `mechanism`.

**Common-cause changes:** the root is Member 2's pseudo-node `NMS-CONFIG`. Scenario 3 expects exactly this.

**Batches and the threat threshold (important):** Member 2's features (`type_freq`, `burst_size`, `sites_affected`) are computed from the batch passed to `classify`. Therefore (a) never cut one batch into per-worker slices, send whole batches to the pool, and (b) results depend on batch size. The pipeline calls an alarm a threat when `p_threat >= THREAT_THRESHOLD` (0.6) rather than the model's default 0.5, because dense severity-2 noise can score up to about 0.56. That value was chosen from the demo scenarios themselves, so Member 2 should re-tune it on held-out data.

`run_pipeline` returns:

```python
{"raw": int, "incidents": int, "duplicates": int, "noise": int, "threat_alarms": int,
 "runtime_s": float, "throughput_aps": float, "latencies_ms": [float, ...], "detected_roots": [str, ...]}
```

## 3. JSON events the pipeline emits (`emit(dict)`)

| `type` | Fields | Notes |
|---|---|---|
| `raw_count` | `value`, `t` | Total alarms received so far; `t` = wall seconds since the run started. Throttle to about 10 per second. |
| `filtered` | `duplicates`, `noise`, `t` | Extension: counts removed before incident building |
| `incident_card` | `incident_id`, `root`, `root_layer`, `confidence`, `path`, `affected_sites`, `alarm_count`, `synthetic`, `latency_ms`, `e2e_ms`, `explanation`, `advisory` | One per incident |
| `latency_ms` | `incident_id`, `value` | Same value as the card's `latency_ms` |
| `incident_count` | `value`, `t` | Incidents diagnosed so far |

The runner adds `scenario_started` and `scenario_done` (expected vs detected, reduction, runtime, throughput, p50/p95 latency). The dashboard and WebSocket carry all of them unchanged.

**Latency definition (must be the same for serial and parallel):** `latency_ms` is the wall time from the arrival of the alarm that closed the incident's time window to the moment the diagnosis was emitted. `e2e_ms` is the wall time from the incident's first alarm. State this definition in the report.

## 4. Scenario config (`scenarios/scenario_N.json`)

```json
{"id": 1, "name": "...", "short": "...", "description": "...", "seed": 11,
 "speed": 1, "workers": 4,
 "topology": {"regions": ["BLR", "HYD"], "segments": 3, "towers_per_segment": 20, "feeders_per_region": 4},
 "faults": [{"kind": "fiber_cut", "target": "FIB-BLR-2", "t": 5}],
 "expected_roots": ["FIB-BLR-2"], "runner": "member3"}
```

`topology` is passed to Member 2's `build_demo_topology`. Fault kinds: `fiber_cut` (target = a `FIB-*` node), `power_outage` (target = a `PWR-*` node), both with `t` and optional `silent: true` (the root raises no alarm of its own); `config_push` (`sites`, `t`), `flapping` (`sites`, `t`, `duration`), `load_burst` (`alarms`, `t`, `duration`). `expected_roots: []` means "no incident is the right answer". `speed` and `workers` are the recommended settings; the dashboard uses them until the user picks their own.

## 5. Benchmark CSV (`benchmarks/results/benchmark.csv`, written by Member 1)

Columns: `scenario, input_size, workers, runtime_s, throughput_aps, latency_ms_p50, latency_ms_p95` and optionally `speedup, efficiency`. If speedup/efficiency are missing the API computes them against the `workers=1` row with the same `input_size`. Include several `input_size` values to show the crossover point.

## 6. HTTP API

| Method and path | Purpose |
|---|---|
| `GET /api/scenarios` | Scenario list |
| `GET /api/state` | Running flag, settings, engine info, CPU count |
| `POST /api/run` `{scenario_id, speed?, workers?}` | Start a run (409 if one is running) |
| `POST /api/stop` | Stop the current run |
| `PUT /api/speed` `{speed}`, `PUT /api/workers` `{workers}` | Set defaults for the next run |
| `WS /ws` | Event stream; late clients receive the current run's history first |
| `POST /api/feedback` `{incident_id, verdict, ...}` | Log accept/reject to `logs/feedback.jsonl` (advisory only) |
| `GET /api/feedback` | Counts and recent entries |
| `GET /api/benchmarks` | Member 1's CSV rows plus quick-run rows |
| `POST /api/benchmarks/run` `{scenario_id, workers, scales}` | Quick benchmark at max speed |
