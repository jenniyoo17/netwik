"""Scenario configs -> alarm streams.  Config schema is documented in docs/INTERFACES.md."""
from __future__ import annotations

import csv
import json
import random
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx

from src.common.schema import Alarm, validate
from . import injector
from .topology import build_topology, towers

SCENARIO_DIR = Path(__file__).resolve().parents[2] / "scenarios"


@dataclass
class Scenario:
    config: dict
    graph: nx.DiGraph
    alarms: list[Alarm]
    expected_roots: list[str] = field(default_factory=list)

    @property
    def id(self) -> int:
        return self.config["id"]


def list_scenarios(directory: Path = SCENARIO_DIR) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(directory.glob("scenario_*.json"))]


def load_config(scenario_id: int, directory: Path = SCENARIO_DIR) -> dict:
    for cfg in list_scenarios(directory):
        if cfg["id"] == scenario_id:
            return cfg
    raise KeyError(f"unknown scenario {scenario_id}")


def load_csv_alarms(path: str | Path) -> list[Alarm]:
    """Cleaned real-dataset alarms in schema form (Member 2's output), sorted by time."""
    with open(path, newline="") as fh:
        alarms = [Alarm.from_dict(row) for row in csv.DictReader(fh)]
    for a in alarms:
        validate(a)
    return sorted(alarms, key=lambda a: a.ts)


def generate_labeled_alarms(cfg: dict, load_scale: float = 1.0, seed: int | None = None) -> list[tuple[Alarm, bool]]:
    """Generate sorted alarms paired with their fault/noise ground-truth label."""
    rng = random.Random(cfg.get("seed", 0) if seed is None else seed)
    g = build_topology(cfg.get("topology"))
    labeled: list[tuple[Alarm, bool]] = []
    for f in cfg.get("faults", []):
        kind, t0 = f["kind"], f["t"]
        if kind in injector.FAULTS:
            alarms = injector.FAULTS[kind](g, f["target"], t0, rng, silent=f.get("silent", False))
        elif kind == "config_push":
            alarms = injector.config_push(g, rng.sample(towers(g), f.get("sites", 30)), t0, rng)
        elif kind == "flapping":
            alarms = injector.flapping(g, rng.sample(towers(g), f.get("sites", 20)), t0, f["duration"], rng)
        elif kind == "load_burst":
            alarms = injector.load_burst(g, int(f["alarms"] * load_scale), t0, f["duration"], rng)
        else:
            raise ValueError(f"unknown fault kind {kind!r}")
        is_threat = kind in injector.FAULTS or kind == "config_push"
        labeled.extend((alarm, is_threat) for alarm in alarms)

    labeled.sort(key=lambda item: item[0].ts)
    for alarm, _ in labeled:
        validate(alarm)
        assert alarm.synthetic, "injector must tag every alarm synthetic=True"
    return labeled


def generate(cfg: dict, load_scale: float = 1.0) -> Scenario:
    g = build_topology(cfg.get("topology"))
    labeled = generate_labeled_alarms(cfg, load_scale)
    alarms = [alarm for alarm, _ in labeled]
    return Scenario(config=cfg, graph=g, alarms=alarms, expected_roots=list(cfg.get("expected_roots", [])))


def load_scenario(scenario_id: int, load_scale: float = 1.0) -> Scenario:
    return generate(load_config(scenario_id), load_scale)
