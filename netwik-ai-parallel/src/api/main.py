"""FastAPI backend: control endpoints, WebSocket event stream, feedback log, benchmark endpoints."""
from __future__ import annotations

import asyncio
import csv
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.simulator.engine import engine_info, get_pipeline, get_replay
from src.simulator.runner import VALID_SPEEDS, VALID_WORKERS, replay_speed, run_scenario
from src.simulator.scenario import list_scenarios, load_scenario
from src.evaluation.holdout import get_holdout_spec, list_holdout_datasets
from src.evaluation.runner import run_holdout_evaluation

ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = ROOT / "dashboard"
RESULTS = ROOT / "benchmarks" / "results"
FEEDBACK_LOG = Path(os.environ.get("NETWIK_LOG_DIR", ROOT / "logs")) / "feedback.jsonl"
EVALUATION_LOG = Path(os.environ.get("NETWIK_LOG_DIR", ROOT / "logs")) / "holdout_evaluations.jsonl"
HISTORY_CAP = 20000
BENCH_COLUMNS = ["scenario", "input_size", "workers", "runtime_s", "speedup", "efficiency",
                 "throughput_aps", "latency_ms_p50", "latency_ms_p95"]

@asynccontextmanager
async def lifespan(_app):
    hub.loop = asyncio.get_running_loop()
    await asyncio.to_thread(engine_info)   # import numpy/scikit-learn now, not during the first page load
    yield


app = FastAPI(title="Netwik AI Parallel Alarm Engine API", lifespan=lifespan)


class Hub:
    """Fan-out of pipeline events (produced on a worker thread) to every WebSocket client."""

    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: set[asyncio.Queue] = set()
        self.history: list[dict] = []
        self.lock = threading.Lock()
        self.running = False
        self.stop = threading.Event()
        self.settings = {"speed": 10, "workers": 4}
        self.current: dict | None = None
        self.last_summary: dict | None = None
        self.bench = {"running": False, "progress": "", "error": None}

    def emit(self, event: dict) -> None:  # called from any thread
        with self.lock:
            if event["type"] == "scenario_started":
                self.history.clear()
            if len(self.history) < HISTORY_CAP:
                self.history.append(event)
        if self.loop:
            self.loop.call_soon_threadsafe(self._fanout, event)

    def _fanout(self, event: dict) -> None:
        for q in list(self.clients):
            q.put_nowait(event)


hub = Hub()
evaluation_lock = threading.Lock()
evaluation_state = {
    "running": False, "dataset_id": None, "phase": "", "workers": None,
    "raw": 0, "target": 0, "progress_pct": 0, "error": None, "result": None,
}


# ---------- models ----------
class RunRequest(BaseModel):
    scenario_id: int
    speed: int | None = None
    workers: int | None = None


class Feedback(BaseModel):
    incident_id: str
    verdict: str  # accept | reject
    scenario_id: int | None = None
    root: str | None = None
    comment: str | None = None


class BenchRequest(BaseModel):
    scenario_id: int = 5
    workers: list[int] = [1, 2, 4, 8]
    scales: list[float] = [1.0]


class EvaluationRequest(BaseModel):
    dataset_id: str
    workers: int = 2


def _check(speed, workers):
    if speed not in VALID_SPEEDS:
        raise HTTPException(422, f"speed must be one of {VALID_SPEEDS}")
    if workers not in VALID_WORKERS:
        raise HTTPException(422, f"workers must be one of {VALID_WORKERS}")


# ---------- control ----------
@app.get("/api/scenarios")
def scenarios():
    keys = ("id", "name", "short", "description", "speed", "workers", "expected_roots", "runner")
    return [{k: c.get(k) for k in keys} for c in list_scenarios()]


@app.get("/api/state")
def state():
    return {"running": hub.running, "settings": hub.settings, "current": hub.current,
            "last_summary": hub.last_summary, "engine": engine_info(), "cpu_count": os.cpu_count(),
            "valid_speeds": [s for s in VALID_SPEEDS if s], "valid_workers": VALID_WORKERS,
            "evaluation_running": evaluation_state["running"]}


@app.get("/api/settings")
def get_settings():
    return hub.settings


@app.put("/api/speed")
def set_speed(body: dict):
    _check(body.get("speed"), hub.settings["workers"])
    hub.settings["speed"] = body["speed"]
    return hub.settings


@app.put("/api/workers")
def set_workers(body: dict):
    _check(hub.settings["speed"], body.get("workers"))
    hub.settings["workers"] = body["workers"]
    return hub.settings


@app.post("/api/run")
def run(req: RunRequest):
    if hub.running or hub.bench["running"] or evaluation_state["running"]:
        raise HTTPException(409, "a run is already in progress")
    try:
        cfg_speed = load_scenario(req.scenario_id).config
    except KeyError:
        raise HTTPException(404, "unknown scenario")
    speed = req.speed if req.speed is not None else hub.settings["speed"]
    workers = req.workers if req.workers is not None else hub.settings["workers"]
    _check(speed, workers)
    hub.settings.update(speed=speed, workers=workers)
    hub.running, hub.current = True, {"scenario_id": req.scenario_id, "speed": speed, "workers": workers}
    hub.stop = threading.Event()

    def work():
        try:
            hub.last_summary = run_scenario(req.scenario_id, speed, workers, hub.emit, stop=hub.stop)
        except Exception as exc:  # surface errors in the UI instead of dying silently
            hub.emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            hub.running = False

    threading.Thread(target=work, daemon=True).start()
    return {"started": True, **hub.current}


@app.post("/api/stop")
def stop():
    hub.stop.set()
    return {"stopping": hub.running}


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    q: asyncio.Queue = asyncio.Queue()
    with hub.lock:
        snapshot = list(hub.history)
        hub.clients.add(q)
    try:
        for ev in snapshot:
            await websocket.send_json(ev)
        while True:
            await websocket.send_json(await q.get())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.clients.discard(q)


# ---------- feedback (advisory only: logged, never acted on) ----------
@app.post("/api/feedback")
def feedback(fb: Feedback):
    if fb.verdict not in ("accept", "reject"):
        raise HTTPException(422, "verdict must be accept or reject")
    FEEDBACK_LOG.parent.mkdir(parents=True, exist_ok=True)
    row = {"logged_at": time.strftime("%Y-%m-%dT%H:%M:%S"), **fb.model_dump()}
    with open(FEEDBACK_LOG, "a") as fh:
        fh.write(json.dumps(row) + "\n")
    return {"logged": True, "advisory_only": True}


@app.get("/api/feedback")
def feedback_list():
    if not FEEDBACK_LOG.exists():
        return {"total": 0, "accept": 0, "reject": 0, "recent": []}
    rows = [json.loads(line) for line in FEEDBACK_LOG.read_text().splitlines() if line.strip()]
    return {"total": len(rows), "accept": sum(r["verdict"] == "accept" for r in rows),
            "reject": sum(r["verdict"] == "reject" for r in rows), "recent": rows[-50:]}


# ---------- benchmarks ----------
def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with open(path, newline="") as fh:
        for r in csv.DictReader(fh):
            for k, v in list(r.items()):
                try:
                    r[k] = float(v) if v not in ("", None) else None
                except ValueError:
                    pass
            rows.append(r)
    base: dict = {}
    for r in rows:  # derive speedup/efficiency when the file lacks them
        if r.get("workers") == 1 and r.get("runtime_s"):
            base[r.get("input_size")] = r["runtime_s"]
    for r in rows:
        b = base.get(r.get("input_size"))
        if b and r.get("runtime_s") and r.get("speedup") is None:
            r["speedup"] = round(b / r["runtime_s"], 3)
            r["efficiency"] = round(r["speedup"] / r["workers"], 3)
    return rows


@app.get("/api/benchmarks")
def benchmarks():
    return {"member1": _read_csv(RESULTS / "benchmark.csv"), "quick": _read_csv(RESULTS / "quick_benchmark.csv"),
            "cpu_count": os.cpu_count(), "engine": engine_info(), "expected_columns": BENCH_COLUMNS,
            "status": hub.bench}


@app.post("/api/benchmarks/run")
def benchmarks_run(req: BenchRequest):
    if hub.running or hub.bench["running"] or evaluation_state["running"]:
        raise HTTPException(409, "a run is already in progress")
    if any(w not in VALID_WORKERS for w in req.workers):
        raise HTTPException(422, f"workers must be in {VALID_WORKERS}")
    hub.bench.update(running=True, progress="starting", error=None)

    def work():
        rows = []
        try:
            replay, _ = get_replay()
            pipeline, _ = get_pipeline()
            for scale in req.scales:
                sc = load_scenario(req.scenario_id, scale)
                for w in req.workers:
                    hub.bench["progress"] = f"input x{scale}, {w} worker(s)"
                    r = pipeline(replay(sc.alarms, replay_speed(0)), w, lambda e: None, sc.config["topology"])
                    lat = sorted(r["latencies_ms"])
                    rows.append({"scenario": sc.id, "input_size": r["raw"], "workers": w, "runtime_s": r["runtime_s"],
                                 "throughput_aps": r["throughput_aps"],
                                 "latency_ms_p50": lat[len(lat) // 2] if lat else "",
                                 "latency_ms_p95": lat[min(len(lat) - 1, int(.95 * len(lat)))] if lat else ""})
            RESULTS.mkdir(parents=True, exist_ok=True)
            with open(RESULTS / "quick_benchmark.csv", "w", newline="") as fh:
                wr = csv.DictWriter(fh, fieldnames=[c for c in BENCH_COLUMNS if c not in ("speedup", "efficiency")])
                wr.writeheader()
                wr.writerows(rows)
            hub.bench["progress"] = "done"
        except Exception as exc:
            hub.bench["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            hub.bench["running"] = False

    threading.Thread(target=work, daemon=True).start()
    return {"started": True}


# ---------- held-out evaluation ----------
def _evaluation_records() -> dict[str, dict]:
    latest = {}
    if not EVALUATION_LOG.exists():
        return latest
    with open(EVALUATION_LOG, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                record = json.loads(line)
                latest[record["dataset_id"]] = record
    return latest


def _append_evaluation_record(record: dict) -> None:
    EVALUATION_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(EVALUATION_LOG, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


@app.get("/api/evaluations")
def evaluations():
    records = _evaluation_records()
    datasets = list_holdout_datasets(set(records))
    for dataset in datasets:
        record = records.get(dataset["dataset_id"])
        dataset["status"] = record["status"] if record else "unseen"
        dataset["last_result"] = record.get("result") if record and record["status"] == "complete" else None
    return {
        "datasets": datasets,
        "status": dict(evaluation_state),
        "completed": [r for r in records.values() if r.get("status") == "complete"],
        "source": "synthetic_holdout",
        "real_data_available": False,
        "note": "Synthetic holdout results measure this generator and are not real-network accuracy.",
    }


@app.post("/api/evaluations/run")
def start_evaluation(req: EvaluationRequest):
    try:
        spec = get_holdout_spec(req.dataset_id)
    except KeyError:
        raise HTTPException(404, "unknown holdout dataset")
    if req.workers not in VALID_WORKERS:
        raise HTTPException(422, f"workers must be in {VALID_WORKERS}")

    with evaluation_lock:
        if hub.running or hub.bench["running"] or evaluation_state["running"]:
            raise HTTPException(409, "another simulation or evaluation is already running")
        records = _evaluation_records()
        if req.dataset_id in records:
            raise HTTPException(409, "this holdout has already been attempted; choose an unseen dataset")
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        _append_evaluation_record({
            "dataset_id": req.dataset_id, "status": "started", "started_at": now,
            "selected_workers": req.workers,
        })
        evaluation_state.update({
            "running": True, "dataset_id": req.dataset_id, "phase": "starting",
            "workers": req.workers, "raw": 0, "target": spec["alarm_count"],
            "progress_pct": 0, "error": None, "result": None,
        })

    def update_progress(progress: dict) -> None:
        phase = progress.get("phase", evaluation_state["phase"])
        raw = progress.get("raw", evaluation_state["raw"])
        target = progress.get("target", evaluation_state["target"])
        workers = progress.get("workers", evaluation_state["workers"])
        phase_offset = 50 if phase == "parallel" and req.workers > 1 else 0
        phase_scale = 50 if req.workers > 1 else 100
        percent = min(99, phase_offset + int(phase_scale * raw / target)) if target else 0
        evaluation_state.update({
            "phase": phase, "raw": raw, "target": target,
            "workers": workers, "progress_pct": percent,
        })

    def work() -> None:
        try:
            result = run_holdout_evaluation(req.dataset_id, req.workers, update_progress)
            completed_at = time.strftime("%Y-%m-%dT%H:%M:%S")
            with evaluation_lock:
                _append_evaluation_record({
                    "dataset_id": req.dataset_id, "status": "complete",
                    "completed_at": completed_at, "selected_workers": req.workers,
                    "result": result,
                })
                evaluation_state.update({
                    "running": False, "phase": "complete", "progress_pct": 100,
                    "raw": result["alarm_count"], "result": result, "error": None,
                })
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            with evaluation_lock:
                _append_evaluation_record({
                    "dataset_id": req.dataset_id, "status": "failed",
                    "failed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "selected_workers": req.workers, "error": message,
                })
                evaluation_state.update({
                    "running": False, "phase": "failed", "error": message,
                })

    threading.Thread(target=work, daemon=True).start()
    return {"started": True, "dataset_id": req.dataset_id, "workers": req.workers,
            "serial_baseline": True, "alarm_count": spec["alarm_count"]}


# ---------- pages ----------
@app.get("/")
def index():
    return FileResponse(DASHBOARD / "index.html")


@app.get("/benchmark")
def benchmark_page():
    return FileResponse(DASHBOARD / "benchmark.html")


app.mount("/static", StaticFiles(directory=DASHBOARD), name="static")
