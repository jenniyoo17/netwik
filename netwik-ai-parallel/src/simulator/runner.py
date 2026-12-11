"""Shared scenario runner: scenario (or cleaned real dataset) -> replay -> pipeline -> JSON events."""
from __future__ import annotations

import math
import threading
from typing import Callable

from .engine import engine_info, get_pipeline, get_replay
from .scenario import Scenario, load_csv_alarms, load_scenario
from .topology import DEFAULT_TOPOLOGY

VALID_SPEEDS = (0, 1, 10, 50, 100)   # 0 = as fast as possible (benchmarks only)
VALID_WORKERS = (1, 2, 4, 8)


def replay_speed(speed: int) -> float:
    """Our UI/API uses 0 for 'as fast as possible'; Member 1's replay() wants math.inf for that."""
    return math.inf if not speed else float(speed)


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(q * len(s)))], 2)


def _normalise(event: dict) -> dict:
    """Accept affected_sites as plain ids (contract) or dicts (richer) and always emit dicts."""
    if event.get("type") == "incident_card":
        event["affected_sites"] = [s if isinstance(s, dict) else {"site_id": s, "priority": None, "alarms": None}
                                   for s in event.get("affected_sites", [])]
    return event


def csv_scenario(path: str, topology: dict | None = None, name: str = "Real dataset replay") -> Scenario:
    alarms = load_csv_alarms(path)
    cfg = {"id": 0, "name": name, "topology": topology or DEFAULT_TOPOLOGY, "expected_roots": []}
    from .topology import build_topology
    return Scenario(config=cfg, graph=build_topology(cfg["topology"]), alarms=alarms)


def run_scenario(scenario: Scenario | int, speed: int, workers: int, emit: Callable[[dict], None],
                 stop: threading.Event | None = None, load_scale: float = 1.0) -> dict:
    if speed not in VALID_SPEEDS or workers not in VALID_WORKERS:
        raise ValueError(f"speed must be in {VALID_SPEEDS}, workers in {VALID_WORKERS}")
    sc = load_scenario(scenario, load_scale) if isinstance(scenario, int) else scenario
    replay, _ = get_replay()
    pipeline, _ = get_pipeline()
    engine = engine_info()

    emit({"type": "scenario_started", "scenario_id": sc.id, "name": sc.config["name"], "speed": speed,
          "workers": workers, "alarm_total": len(sc.alarms), "stream_seconds": round(sc.alarms[-1].ts - sc.alarms[0].ts, 1),
          "expected_roots": sc.expected_roots, "synthetic": all(a.synthetic for a in sc.alarms), "engine": engine})

    result = pipeline(replay(sc.alarms, replay_speed(speed)), workers, lambda e: emit(_normalise(e)), sc.config["topology"], stop=stop)

    detected = result["detected_roots"]
    summary = {
        "type": "scenario_done", "scenario_id": sc.id, "name": sc.config["name"], "speed": speed, "workers": workers,
        "expected_roots": sc.expected_roots, "detected_roots": detected,
        "match": sorted(detected) == sorted(sc.expected_roots),
        "raw": result["raw"], "incidents": result["incidents"], "duplicates": result["duplicates"],
        "noise": result["noise"],
        "reduction_pct": round(100 * (1 - result["incidents"] / result["raw"]), 2) if result["raw"] else 0.0,
        "runtime_s": result["runtime_s"], "throughput_aps": result["throughput_aps"],
        "latency_ms_p50": _pct(result["latencies_ms"], 0.5), "latency_ms_p95": _pct(result["latencies_ms"], 0.95),
        "stopped": bool(stop and stop.is_set()), "engine": engine,
    }
    emit(summary)
    return summary
