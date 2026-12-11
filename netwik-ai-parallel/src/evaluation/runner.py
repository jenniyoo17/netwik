"""Evaluate one held-out alarm stream with serial and parallel pipeline runs."""
from __future__ import annotations

import math
import time
from collections import Counter
from typing import Callable

from src.ingest.replay import replay
from src.pipeline import THREAT_THRESHOLD, run_pipeline
from .holdout import get_holdout_spec, iter_alarms


def _is_ground_truth_threat(scenario_id: int, alarm) -> bool:
    if scenario_id == 4:
        return False
    return not ("background noise" in alarm.message or "flapping" in alarm.message)


def _new_confusion() -> Counter:
    return Counter(tp=0, tn=0, fp=0, fn=0)


def _observe(confusion: Counter, scenario_id: int):
    def observe(alarm, prediction: dict) -> None:
        actual = _is_ground_truth_threat(scenario_id, alarm)
        probability = prediction.get("p_threat")
        guessed = prediction["is_threat"] if probability is None else probability >= THREAT_THRESHOLD
        confusion[("tp" if guessed else "fn") if actual else ("fp" if guessed else "tn")] += 1
    return observe


def _classifier_metrics(confusion: Counter) -> dict:
    tp, tn, fp, fn = (confusion[key] for key in ("tp", "tn", "fp", "fn"))
    total = tp + tn + fp + fn
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "alarms_scored": total,
        "accuracy_pct": round(100 * (tp + tn) / total, 3) if total else 0.0,
        "precision_pct": round(100 * precision, 3),
        "recall_pct": round(100 * recall, 3),
        "f1_pct": round(200 * precision * recall / (precision + recall), 3) if precision + recall else 0.0,
        "true_positive": tp,
        "true_negative": tn,
        "false_positive": fp,
        "false_negative": fn,
        "scope": "unique alarms passed to the classifier after deduplication",
    }


def _percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(quantile * len(ordered)))], 2)


def _run_once(spec: dict, workers: int, observer: Callable, progress: Callable[[dict], None]) -> tuple[dict, float]:
    graph_cfg = spec["config"]["topology"]
    started = time.perf_counter()
    result = run_pipeline(
        replay(iter_alarms(spec), speed=math.inf, presorted=True),
        workers,
        lambda _event: None,
        graph_cfg,
        classification_observer=observer,
        progress_observer=progress,
    )
    return result, time.perf_counter() - started


def run_holdout_evaluation(dataset_id: str, workers: int, progress: Callable[[dict], None]) -> dict:
    """Run the same deterministic stream once serially and once at `workers`."""
    spec = get_holdout_spec(dataset_id)
    scenario_id = spec["scenario_id"]
    serial_confusion = _new_confusion()
    parallel_confusion = _new_confusion()

    progress({"phase": "serial", "workers": 1, "raw": 0, "target": spec["alarm_count"]})
    serial, serial_wall_s = _run_once(
        spec, 1, _observe(serial_confusion, scenario_id),
        lambda counts: progress({"phase": "serial", "workers": 1, **counts}),
    )

    if workers == 1:
        parallel, parallel_wall_s = serial, serial_wall_s
        parallel_confusion = serial_confusion.copy()
    else:
        progress({"phase": "parallel", "workers": workers, "raw": 0, "target": spec["alarm_count"]})
        parallel, parallel_wall_s = _run_once(
            spec, workers, _observe(parallel_confusion, scenario_id),
            lambda counts: progress({"phase": "parallel", "workers": workers, **counts}),
        )

    expected_roots = sorted(spec["expected_roots"])
    detected_roots = sorted(parallel["detected_roots"])
    speedup = serial_wall_s / parallel_wall_s if parallel_wall_s else 0.0
    latencies = parallel["latencies_ms"]
    return {
        "dataset_id": spec["dataset_id"],
        "scenario_id": scenario_id,
        "scenario_name": spec["scenario_name"],
        "source": "synthetic_holdout",
        "alarm_count": parallel["raw"],
        "selected_workers": workers,
        "classifier": _classifier_metrics(parallel_confusion),
        "serial_classifier": _classifier_metrics(serial_confusion),
        "classifier_results_match": serial_confusion == parallel_confusion,
        "expected_roots": expected_roots,
        "detected_roots": detected_roots,
        "root_cause_exact_match": expected_roots == detected_roots,
        "incidents": parallel["incidents"],
        "duplicates_removed": parallel["duplicates"],
        "noise_filtered": parallel["noise"],
        "threat_alarms": parallel["threat_alarms"],
        "serial_wall_s": round(serial_wall_s, 3),
        "parallel_wall_s": round(parallel_wall_s, 3),
        "serial_pipeline_s": serial["runtime_s"],
        "parallel_pipeline_s": parallel["runtime_s"],
        "speedup": round(speedup, 3),
        "efficiency_pct": round(100 * speedup / workers, 2) if workers else 0.0,
        "throughput_alarms_per_s": round(parallel["raw"] / parallel_wall_s, 1) if parallel_wall_s else 0.0,
        "latency_p50_ms": _percentile(latencies, 0.5),
        "latency_p95_ms": _percentile(latencies, 0.95),
        "measurement_note": "Wall time includes generation, replay, and worker startup; raw alarms are regenerated from the same seed for both passes.",
    }
