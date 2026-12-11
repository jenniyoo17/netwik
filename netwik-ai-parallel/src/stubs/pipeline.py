"""STAND-IN streaming pipeline (until Member 1's src/pipeline/run_pipeline exists), using the REAL
Member 2 classifier and root-cause ranker.

    run_pipeline(source, workers, emit, topology_cfg, stop=None) -> summary dict

source : iterable of Alarm, already paced by replay()
workers: 1 = serial baseline (no pool); N>1 = ProcessPoolExecutor with N processes
emit   : callable(dict) receiving the JSON events listed in docs/INTERFACES.md

Stages
  1. ingest + duplicate removal      main process (stateful, so this part stays serial: Amdahl's law)
  2. classify                        ONE WHOLE BATCH per pool task
  3. incident windows                main process, stream-time session windows
  4. root cause                      ONE WINDOW per pool task

Why whole batches? Member 2's features (type_freq, burst_size, sites_affected) are computed from the batch
they receive. Cutting a batch into per-worker slices would change the features, so the result would depend
on the number of workers. Batch boundaries here do not depend on `workers`, so serial == parallel.
"""
from __future__ import annotations

import multiprocessing as mp
import queue
import threading
import time
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor

import networkx as nx

from src.common.schema import Alarm
from src.ml.classifier import classify, init_worker
from src.rca.ranking import rank_root_causes
from src.simulator.topology import build_topology

_G: nx.DiGraph | None = None


# Operating point for "real threat". Member 2's model returns p_threat; its default cut is 0.5, but under
# a very dense noise burst a few severity-2 alarms score 0.50-0.56. On the five demo scenarios real faults
# score >= 0.67, so 0.6 separates them. CAVEAT: chosen by looking at these same scenarios, so it is optimistic.
# Member 2 should tune it on held-out data. See docs/INTEGRATION_GUIDE.md.
THREAT_THRESHOLD = 0.6


def _is_threat(r: dict, threshold: float) -> bool:
    p = r.get("p_threat")
    return r["is_threat"] if p is None else p >= threshold


def _init_worker(topology_cfg):
    global _G
    _G = build_topology(topology_cfg)   # graph built once per worker process
    init_worker()                       # Member 2: loads the model once per worker process


def _warm(_):
    return 1


def _classify_task(batch):
    return classify(batch)


def _rca_task(alarm_dicts):
    return rank_root_causes({"alarms": alarm_dicts}, _G)


def _card(res: dict, graph: nx.DiGraph) -> dict:
    """Map Member 2's result onto the dashboard's incident_card fields."""
    impact = res.get("impact_ranking") or [{"site_id": s} for s in res.get("affected_sites", [])]
    sites = [{"site_id": r["site_id"], "region": graph.nodes[r["site_id"]].get("region", "") if r["site_id"] in graph else "",
              "priority": r.get("priority"), "subscribers": r.get("subscribers")} for r in impact]
    return {"root": res["root"], "root_layer": res.get("root_layer", "unknown"), "root_kind": res.get("root_kind", ""),
            "confidence": res["confidence"], "path": res["path"], "affected_sites": sites,
            "alarm_count": res.get("total_alarms", 0), "explanation": res.get("explanation", ""),
            "advisory": res.get("advice", ""), "mechanism": res.get("mechanism", "")}


def run_pipeline(source, workers, emit, topology_cfg, stop: threading.Event | None = None,
                 window_gap: float = 8.0, dedup_window: float = 5.0, batch_size: int = 512,
                 threat_threshold: float = THREAT_THRESHOLD) -> dict:
    graph = build_topology(topology_cfg)
    pool = None
    if workers > 1:
        pool = ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn"),
                                   initializer=_init_worker, initargs=(topology_cfg,))
        list(pool.map(_warm, range(workers * 2)))      # warm-up: model loading is not part of the timings
    else:
        _init_worker(topology_cfg)

    q: queue.Queue = queue.Queue(maxsize=20000)

    def produce():
        try:
            for a in source:
                if stop is not None and stop.is_set():
                    break
                q.put((a, time.perf_counter()))
        finally:
            q.put(None)

    threading.Thread(target=produce, daemon=True).start()

    t0 = time.perf_counter()
    c = Counter()
    last_seen: dict[tuple, float] = {}
    batch: list[tuple[Alarm, float]] = []
    inflight: deque = deque()                 # (future | None, batch, results | None) in submission order
    session: list[tuple[Alarm, float]] = []
    session_last = 0.0
    pending: list[tuple[dict, object, float]] = []
    latencies: list[float] = []
    roots: list[str] = []
    last_tick = [0.0]
    incident_no = [0]
    max_inflight = max(2, workers * 2)

    def tick(force=False):
        now = time.perf_counter()
        if force or now - last_tick[0] >= 0.1:
            last_tick[0] = now
            t = round(now - t0, 3)
            emit({"type": "raw_count", "value": c["raw"], "t": t})
            emit({"type": "filtered", "duplicates": c["dup"], "noise": c["noise"], "t": t})

    def finish(meta, results, trigger_arrival):
        now = time.perf_counter()
        for res in results:
            if not res.get("root"):
                continue
            incident_no[0] += 1
            c["incidents"] += 1
            lat = round((now - trigger_arrival) * 1000, 2)
            latencies.append(lat)
            roots.append(res["root"])
            inc_id = f"INC-{incident_no[0]:03d}"
            emit({"type": "incident_card", "incident_id": inc_id, "synthetic": meta["synthetic"],
                  "e2e_ms": round((now - meta["first_arrival"]) * 1000, 2), "latency_ms": lat, **_card(res, graph)})
            emit({"type": "latency_ms", "incident_id": inc_id, "value": lat})
            emit({"type": "incident_count", "value": c["incidents"], "t": round(now - t0, 3)})

    def drain_rca(wait=False):
        keep = []
        for meta, fut, trig in pending:
            if wait or fut.done():
                finish(meta, fut.result(), trig)
            else:
                keep.append((meta, fut, trig))
        pending[:] = keep

    def close_session(trigger_arrival):
        nonlocal session
        if not session:
            return
        meta = {"first_arrival": min(t for _, t in session), "synthetic": all(a.synthetic for a, _ in session)}
        dicts = [a.to_dict() for a, _ in session]
        session = []
        if pool:
            pending.append((meta, pool.submit(_rca_task, dicts), trigger_arrival))
        else:
            finish(meta, rank_root_causes({"alarms": dicts}, graph), trigger_arrival)

    def consume(batch_items, results):
        nonlocal session_last
        for (a, arrived), r in zip(batch_items, results):
            if session and a.ts - session_last > window_gap:
                close_session(arrived)
            if _is_threat(r, threat_threshold):
                session.append((a, arrived))
                session_last = a.ts
                c["threat"] += 1
            else:
                c["noise"] += 1

    def drain_classify(block_until_below=None, wait_all=False):
        while inflight:
            fut, items = inflight[0]
            if not (wait_all or fut.done() or (block_until_below is not None and len(inflight) >= block_until_below)):
                break
            inflight.popleft()
            consume(items, fut.result())

    def flush():
        if not batch:
            return
        items = list(batch)
        batch.clear()
        alarms = [a for a, _ in items]
        if pool:
            inflight.append((pool.submit(_classify_task, alarms), items))
            drain_classify(block_until_below=max_inflight)
        else:
            consume(items, classify(alarms))
        drain_rca()

    last_arrival = t0
    try:
        while True:
            try:
                item = q.get(timeout=0.05)
            except queue.Empty:
                flush(); tick(); continue
            if item is None:
                break
            a, arrived = item
            last_arrival = arrived
            c["raw"] += 1
            key = (a.site_id, a.alarm_type)
            prev = last_seen.get(key)
            last_seen[key] = a.ts
            if prev is not None and a.ts - prev < dedup_window:
                c["dup"] += 1
            else:
                batch.append((a, arrived))
                if len(batch) >= batch_size:
                    flush()
            tick()
        flush()
        drain_classify(wait_all=True)
        close_session(last_arrival)
        drain_rca(wait=True)
        tick(force=True)
        runtime = time.perf_counter() - t0      # stop the clock BEFORE tearing the pool down
    finally:
        if pool:
            pool.shutdown(wait=True, cancel_futures=True)

    return {"raw": c["raw"], "incidents": c["incidents"], "duplicates": c["dup"], "noise": c["noise"],
            "threat_alarms": c["threat"], "runtime_s": round(runtime, 3),
            "throughput_aps": round(c["raw"] / runtime, 1) if runtime else 0.0,
            "latencies_ms": latencies, "detected_roots": roots}
