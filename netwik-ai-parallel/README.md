# Netwik AI Parallel Alarm Engine

A streaming engine that receives telecom-style alarms, processes them in parallel, separates real threats from noise, and traces each real incident to one root cause. A live console shows an alarm storm collapsing into a few incidents; a benchmark page shows serial vs parallel speed.

> **Honest scope.** The data is a *replay* of recorded or synthetic alarms at 1x to 100x speed. It is not a live operator network. Injected alarms are always tagged `synthetic=True` and labelled as synthetic in the UI. Suggestions are advisory only: nothing is acted on automatically. Dashboard polish, pricing and go-to-market are out of scope.

## Run it

```bash
docker compose up --build        # then open http://localhost:8000
```

Without Docker (Python 3.11+):

```bash
pip install -r requirements.txt
make run                         # uvicorn src.api.main:app --port 8000
make test                        # 100+ tests across all three members
```

Pages: `/` live console, `/benchmark` charts, `/docs` auto-generated API docs. Fonts and Chart.js are bundled, so the demo works offline.

## Architecture

```mermaid
flowchart LR
  D[Dataset or scenario] --> R[Replay producer<br/>speed 1x-100x]
  R --> P[Partitioner<br/>site/region hash]
  P --> W[Window + dedup workers]
  W --> C[Parallel classifier<br/>process pool]
  C --> I[Incident builder]
  I --> X[Parallel root-cause workers<br/>one incident per task]
  X --> E[JSON events]
  E --> A[FastAPI + WebSocket]
  A --> U[Live console]
  B[benchmark.csv] --> A
  A --> K[Benchmark page]
  U -- accept / reject --> L[(feedback.jsonl)]
```

| Folder | Owner | Contents |
|---|---|---|
| `src/common/` | all | Alarm schema |
| `src/simulator/` | Member 3 | Topology, fault injector, scenario loader, shared runner, replay fallback, engine adapter |
| `src/api/` | Member 3 | FastAPI app, WebSocket hub, feedback log, benchmark endpoints |
| `dashboard/` | Member 3 | Live console, benchmark page (plain HTML, JS, bundled Chart.js) |
| `scenarios/` | Member 3 | The five scenario configs |
| `src/stubs/` | Member 3 | Compatibility stand-in retained for reference; the engine prefers `src/pipeline` when it exists |
| `src/ingest/`, `src/pipeline/`, `benchmarks/` | Member 1 | Replay, parallel engine, and benchmark tooling |
| `src/ml/`, `src/rca/`, `data/` | Member 2 | Classifier, graph, root-cause ranking, dataset scripts |
| `docs/` | Member 3 compiles | Interfaces, demo script, slide outline |

## What is integrated and what is still missing

| Part | Status |
|---|---|
| Replay producer (Member 1) | Integrated and used automatically |
| Threat classifier and root-cause ranker (Member 2) | Integrated, used by the stand-in pipeline |
| Dependency graph and ground truth (Member 2) | Integrated; scenarios run on it |
| **Parallel pipeline `run_pipeline` (Member 1)** | Integrated. Uses fixed whole-batch classification tasks and process-pool RCA, with serial deduplication and incident-window stages |
| `benchmarks/results/benchmark.csv` (Member 1) | Generated through `python tools/benchmark.py`; the benchmark page also offers a quick run |

See `docs/INTEGRATION_GUIDE.md` for how the merge was done and why.

## The five scenarios

| # | Name | Expected root | Notes |
|---|---|---|---|
| 1 | Fiber cut storm | `FIB-BLR-2` | 242 alarms collapse to 1 incident |
| 2 | Tower power outage | `PWR-HYD-2` | The feeder is silent; the engine infers it from the towers' alarms |
| 3 | Bad config push | `NMS-CONFIG` | 50 scattered towers, same alarm, no physical fault |
| 4 | Noise and flapping | none | Zero incidents is the correct answer |
| 5 | Concurrent faults + load burst | `FIB-HYD-3`, `PWR-BLR-3` | 24k alarms; run at 50x-100x with 1, 2, 4, 8 workers (Member 1 owns this run) |

## What the stand-in pipeline is (and is not)

`src/stubs/pipeline.py` is a working pipeline (dedup, batching, classification, incident windows, root cause) that calls Member 2's real functions. It exists so the UI, API and tests work before Member 1's parallel engine lands. It is not the final engine, so do not present its speedup numbers as the project's parallel results.

## Testing

`pytest` covers the injector (synthetic tagging, determinism, storm size), every scenario end to end, serial-vs-parallel equivalence, the WebSocket stream, validation, feedback logging and benchmark parsing. Add tests for your own folders in `tests/`.

The Performance page also provides 50 on-demand, one-million-alarm synthetic holdouts (10 per scenario), with labeled classifier metrics and a serial-versus-selected-worker timing comparison. Results are saved to `logs/holdout_evaluations.jsonl`; raw holdout alarms are regenerated from reserved seeds, not stored. These metrics evaluate the synthetic generator only; real labeled telecom data has not been supplied. See [docs/HELDOUT_EVALUATION.md](docs/HELDOUT_EVALUATION.md) for definitions and caveats.

For a Colab GPU experiment, open [notebooks/netwik_colab_gpu.ipynb](notebooks/netwik_colab_gpu.ipynb). It compares CPU scikit-learn and GPU cuML classifiers on the same one-million-alarm synthetic holdout after CPU generation, deduplication, and feature extraction. It is not a GPU implementation of the complete pipeline; root-cause analysis remains CPU-based, and GPU inference may not be faster on the reduced classifier batch.

## Team rules

`main` is protected. Every change goes through a pull request (template in `.github/`), another member reviews it, and each member commits only to their own folders unless agreed. Never commit raw datasets; `data/download_data.py` fetches them.

## Cautions for the report

* Speedup will not be linear; report measured numbers and explain overhead and Amdahl's law.
* On small inputs the parallel run can be slower; show the crossover point.
* Quick benchmarks depend on the machine's core count (shown on the benchmark page).
* BGL is supercomputer data, not telecom; label it as such. Check every dataset license before use.
* The 90% alarm-reduction and 85% accuracy figures are goals. Report only what you measure.
