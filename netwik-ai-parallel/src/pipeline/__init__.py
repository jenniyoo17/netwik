"""
The stages that mutate stream state (deduplication and incident windows) stay
serial.  Classification and RCA are independent operations submitted to whole
fixed-size batches, so worker count does not change Member 2 feature values.
"""
from __future__ import annotations

import multiprocessing as mp
import queue
import threading
import time
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha1
from typing import Callable

import networkx as nx

from src.common.schema import Alarm
from src.ml.classifier import classify, init_worker
from src.rca.ranking import rank_root_causes
from src.simulator.topology import build_topology

THREAT_THRESHOLD = 0.6
_GRAPH: nx.DiGraph | None = None


def _is_threat(result: dict, threshold: float = THREAT_THRESHOLD) -> bool:
    probability = result.get("p_threat")
    return result["is_threat"] if probability is None else probability >= threshold


def partition_id(site_id: str, workers: int) -> int:
    """Stable site hash for routing work across a fixed worker set."""
    if workers < 1:
        raise ValueError("workers must be at least 1")
    digest = sha1(site_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % workers


def _init_worker(topology_cfg: dict) -> None:
    global _GRAPH
    _GRAPH = build_topology(topology_cfg)
    init_worker()


def _warm(_: int) -> int:
    return 1


def _classify_task(batch: list[Alarm]) -> list[dict]:
    return classify(batch)


def _rca_task(alarm_dicts: list[dict]) -> list[dict]:
    return rank_root_causes({"alarms": alarm_dicts}, _GRAPH)


def _card(result: dict, graph: nx.DiGraph) -> dict:
    impact = result.get("impact_ranking") or [
        {"site_id": site_id} for site_id in result.get("affected_sites", [])
    ]
    affected = []
    for row in impact:
        site_id = row["site_id"]
        affected.append({
            "site_id": site_id,
            "region": graph.nodes[site_id].get("region", "") if site_id in graph else "",
            "priority": row.get("priority"),
            "subscribers": row.get("subscribers"),
        })
    return {
        "root": result["root"],
        "root_layer": result.get("root_layer", "unknown"),
        "root_kind": result.get("root_kind", ""),
        "confidence": result["confidence"],
        "path": result["path"],
        "affected_sites": affected,
        "alarm_count": result.get("total_alarms", 0),
        "explanation": result.get("explanation", ""),
        "advisory": result.get("advice", ""),
        "mechanism": result.get("mechanism", ""),
    }


def run_pipeline(
    source,
    workers,
    emit,
    topology_cfg,
    stop: threading.Event | None = None,
    window_gap: float = 8.0,
    dedup_window: float = 5.0,
    batch_size: int = 512,
    threat_threshold: float = THREAT_THRESHOLD,
    classification_observer: Callable[[Alarm, dict], None] | None = None,
    progress_observer: Callable[[dict], None] | None = None,
) -> dict:
    """Run replayed alarms through the integrated serial/parallel pipeline."""
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError("workers must be a positive integer")

    graph = build_topology(topology_cfg)
    pool: ProcessPoolExecutor | None = None
    if workers > 1:
        pool = ProcessPoolExecutor(
            workers,
            mp_context=mp.get_context("spawn"),
            initializer=_init_worker,
            initargs=(topology_cfg,),
        )
        list(pool.map(_warm, range(workers * 2)))
    else:
        _init_worker(topology_cfg)

    queue_in: queue.Queue = queue.Queue(maxsize=20000)

    def produce() -> None:
        try:
            for alarm in source:
                if stop is not None and stop.is_set():
                    break
                queue_in.put((alarm, time.perf_counter()))
        except Exception as exc:
            queue_in.put(exc)
        finally:
            queue_in.put(None)

    threading.Thread(target=produce, daemon=True).start()

    t0 = time.perf_counter()
    counts = Counter()
    last_seen: dict[tuple, float] = {}
    batch: list[tuple[Alarm, float]] = []
    classify_inflight: deque = deque()
    session: list[tuple[Alarm, float]] = []
    session_last = 0.0
    rca_pending: list[tuple[dict, object, float]] = []
    latencies: list[float] = []
    roots: list[str] = []
    incident_no = 0
    last_tick = 0.0
    max_inflight = max(2, workers * 2)

    def tick(force: bool = False) -> None:
        nonlocal last_tick
        now = time.perf_counter()
        if force or now - last_tick >= 0.1:
            last_tick = now
            elapsed = round(now - t0, 3)
            emit({"type": "raw_count", "value": counts["raw"], "t": elapsed})
            emit({"type": "filtered", "duplicates": counts["dup"],
                  "noise": counts["noise"], "t": elapsed})
            if progress_observer:
                progress_observer({
                    "raw": counts["raw"], "duplicates": counts["dup"], "noise": counts["noise"],
                    "threat_alarms": counts["threat"], "incidents": counts["incidents"],
                    "elapsed_s": elapsed,
                })

    def finish(meta: dict, results: list[dict], trigger_arrival: float) -> None:
        nonlocal incident_no
        now = time.perf_counter()
        for result in results:
            if not result.get("root"):
                continue
            incident_no += 1
            counts["incidents"] += 1
            latency = round((now - trigger_arrival) * 1000, 2)
            latencies.append(latency)
            roots.append(result["root"])
            incident_id = f"INC-{incident_no:03d}"
            emit({
                "type": "incident_card",
                "incident_id": incident_id,
                "synthetic": meta["synthetic"],
                "e2e_ms": round((now - meta["first_arrival"]) * 1000, 2),
                "latency_ms": latency,
                **_card(result, graph),
            })
            emit({"type": "latency_ms", "incident_id": incident_id, "value": latency})
            emit({"type": "incident_count", "value": counts["incidents"],
                  "t": round(now - t0, 3)})

    def drain_rca(wait: bool = False) -> None:
        remaining = []
        for meta, future, trigger_arrival in rca_pending:
            if wait or future.done():
                finish(meta, future.result(), trigger_arrival)
            else:
                remaining.append((meta, future, trigger_arrival))
        rca_pending[:] = remaining

    def close_session(trigger_arrival: float) -> None:
        nonlocal session
        if not session:
            return
        meta = {
            "first_arrival": min(arrival for _, arrival in session),
            "synthetic": all(alarm.synthetic for alarm, _ in session),
        }
        alarm_dicts = [alarm.to_dict() for alarm, _ in session]
        session = []
        if pool:
            rca_pending.append((meta, pool.submit(_rca_task, alarm_dicts), trigger_arrival))
        else:
            finish(meta, rank_root_causes({"alarms": alarm_dicts}, graph), trigger_arrival)

    def consume(items: list[tuple[Alarm, float]], results: list[dict]) -> None:
        nonlocal session_last
        for (alarm, arrived), result in zip(items, results):
            if classification_observer:
                classification_observer(alarm, result)
            if session and alarm.ts - session_last > window_gap:
                close_session(arrived)
            if _is_threat(result, threat_threshold):
                session.append((alarm, arrived))
                session_last = alarm.ts
                counts["threat"] += 1
            else:
                counts["noise"] += 1

    def drain_classify(wait_all: bool = False) -> None:
        while classify_inflight:
            future, items = classify_inflight[0]
            if not (wait_all or future.done()):
                break
            classify_inflight.popleft()
            consume(items, future.result())

    def flush() -> None:
        if not batch:
            return
        items = list(batch)
        batch.clear()
        alarms = [alarm for alarm, _ in items]
        if pool:
            classify_inflight.append((pool.submit(_classify_task, alarms), items))
            while len(classify_inflight) >= max_inflight and classify_inflight:
                future, inflight_items = classify_inflight.popleft()
                consume(inflight_items, future.result())
        else:
            consume(items, classify(alarms))
        drain_rca()

    last_arrival = t0
    try:
        while True:
            try:
                item = queue_in.get(timeout=0.05)
            except queue.Empty:
                tick()
                continue
            if item is None:
                break
            if isinstance(item, BaseException):
                raise item
            alarm, arrived = item
            last_arrival = arrived
            counts["raw"] += 1
            key = (alarm.site_id, alarm.alarm_type)
            previous = last_seen.get(key)
            last_seen[key] = alarm.ts
            if previous is not None and alarm.ts - previous < dedup_window:
                counts["dup"] += 1
            else:
                batch.append((alarm, arrived))
                if len(batch) >= batch_size:
                    flush()
            tick()
        flush()
        drain_classify(wait_all=True)
        close_session(last_arrival)
        drain_rca(wait=True)
        tick(force=True)
        runtime = time.perf_counter() - t0
    finally:
        if pool:
            pool.shutdown(wait=True, cancel_futures=True)

    return {
        "raw": counts["raw"],
        "incidents": counts["incidents"],
        "duplicates": counts["dup"],
        "noise": counts["noise"],
        "threat_alarms": counts["threat"],
        "runtime_s": round(runtime, 3),
        "throughput_aps": round(counts["raw"] / runtime, 1) if runtime else 0.0,
        "latencies_ms": latencies,
        "detected_roots": roots,
    }
