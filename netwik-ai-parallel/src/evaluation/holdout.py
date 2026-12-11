"""Deterministic, labeled synthetic holdout streams for evaluation."""
from __future__ import annotations

import heapq
import random
from collections.abc import Iterator

from src.common.schema import Alarm
from src.ml.synthetic import NOISE_TYPES
from src.simulator.scenario import generate_labeled_alarms, load_config
from src.simulator.topology import build_topology, towers

ALARMS_PER_DATASET = 1_000_000
DATASETS_PER_SCENARIO = 10
SEED_BASE = 900_000
NOISE_TYPES_SORTED = tuple(sorted(NOISE_TYPES))
NOISE_SPAN_SECONDS = 70.0


def _scenario_name(scenario_id: int) -> str:
    return load_config(scenario_id)["name"]


def _dataset_id(scenario_id: int, replicate: int) -> str:
    return f"S{scenario_id}-D{replicate:02d}"


def list_holdout_datasets(tested_ids: set[str] | None = None) -> list[dict]:
    tested_ids = tested_ids or set()
    datasets = []
    for scenario_id in range(1, 6):
        for replicate in range(1, DATASETS_PER_SCENARIO + 1):
            dataset_id = _dataset_id(scenario_id, replicate)
            datasets.append({
                "dataset_id": dataset_id,
                "scenario_id": scenario_id,
                "scenario_name": _scenario_name(scenario_id),
                "replicate": replicate,
                "alarm_count": ALARMS_PER_DATASET,
                "source": "synthetic_holdout",
                "tested": dataset_id in tested_ids,
            })
    return datasets


def get_holdout_spec(dataset_id: str) -> dict:
    for dataset in list_holdout_datasets():
        if dataset["dataset_id"] == dataset_id:
            config = load_config(dataset["scenario_id"])
            return {
                **dataset,
                "seed": SEED_BASE + dataset["scenario_id"] * 100 + dataset["replicate"],
                "config": config,
                "expected_roots": list(config.get("expected_roots", [])),
            }
    raise KeyError(f"unknown holdout dataset {dataset_id!r}")


def _background_noise(graph, count: int, seed: int) -> Iterator[tuple[Alarm, bool]]:
    if count <= 0:
        return
    rng = random.Random(seed ^ 0x5EED5EED)
    sites = towers(graph)
    span = NOISE_SPAN_SECONDS
    for index in range(count):
        ts = span * (index + rng.random()) / count
        site_id = rng.choice(sites)
        alarm_type = rng.choice(NOISE_TYPES_SORTED)
        layer = NOISE_TYPES[alarm_type]
        yield Alarm(
            ts=round(ts, 3),
            site_id=site_id,
            region=graph.nodes[site_id]["region"],
            layer=layer,
            alarm_type=alarm_type,
            severity=rng.choice((1, 1, 2)),
            message="background noise (held-out synthetic)",
            synthetic=True,
        ), False


def iter_labeled_alarms(spec: dict, alarm_count: int | None = None) -> Iterator[tuple[Alarm, bool]]:
    """Yield a time-sorted labeled dataset without retaining its million rows."""
    scenario_id = spec["scenario_id"]
    seed = spec["seed"]
    config = spec["config"]
    base = generate_labeled_alarms(config, seed=seed)
    target_count = max(alarm_count or spec["alarm_count"], len(base))
    graph = build_topology(config.get("topology"))
    noise = _background_noise(graph, target_count - len(base), seed)
    yield from heapq.merge(base, noise, key=lambda item: item[0].ts)


def iter_alarms(spec: dict, alarm_count: int | None = None) -> Iterator[Alarm]:
    for alarm, _ in iter_labeled_alarms(spec, alarm_count):
        yield alarm
