"""Synthetic fault injector. EVERY alarm produced here has synthetic=True.

Alarm conventions come from Member 2 (src/rca/scenario_truth.py, src/ml/synthetic.py):
  * site_id is a graph node id; severity 4 for real faults, 1-2 for noise;
  * `layer` on an alarm is the FAULT DOMAIN (transport / power / radio / core), because the root-cause
    ranker checks that the earliest alarms' layer matches the candidate root's layer;
  * the root itself may be silent (no alarm), the ranker infers it from the symptoms.
"""
from __future__ import annotations

import random

import networkx as nx

from src.common.schema import Alarm
from src.ml.synthetic import NOISE_TYPES            # {alarm_type: layer}, Member 2's noise vocabulary
from .topology import towers, towers_below

NOISE_LIST = sorted(NOISE_TYPES)


def _a(g, ts, node, typ, sev, layer, msg) -> Alarm:
    return Alarm(ts=round(ts, 3), site_id=node, region=g.nodes[node]["region"], layer=layer,
                 alarm_type=typ, severity=sev, message=msg, synthetic=True)


def fiber_cut(g: nx.DiGraph, segment: str, t0: float, rng: random.Random, silent: bool = False) -> list[Alarm]:
    out = [] if silent else [_a(g, t0, segment, "LOS", 4, "transport", f"Loss of signal on {segment} (synthetic fibre cut)")]
    for n in sorted(nx.descendants(g, segment)):
        if g.nodes[n].get("kind") != "tower":       # downstream fibre segments
            out.append(_a(g, t0 + rng.uniform(0.3, 1.0), n, "LINK_DOWN", 4, "transport", f"Link down at {n}"))
    for tw in towers_below(g, segment):
        out.append(_a(g, t0 + rng.uniform(0.2, 1.5), tw, "LOS", 4, "transport", f"LOS at {tw}"))
        out.append(_a(g, t0 + rng.uniform(0.2, 1.5), tw, "LINK_DOWN", 4, "transport", f"Backhaul down at {tw}"))
        for typ in ("CELL_OUTAGE", "S1_SETUP_FAIL", "RRU_UNREACHABLE", "SYNC_LOSS"):
            out.append(_a(g, t0 + rng.uniform(1.5, 5.0), tw, typ, 4, "radio", f"{typ} at {tw}"))
    return out


def power_outage(g: nx.DiGraph, feeder: str, t0: float, rng: random.Random, silent: bool = False) -> list[Alarm]:
    out = [] if silent else [_a(g, t0, feeder, "AC_MAINS_FAIL", 4, "power", f"Mains failure on {feeder} (synthetic)")]
    for tw in towers_below(g, feeder):
        for typ in ("POWER_LOSS", "AC_MAINS_FAIL", "RECTIFIER_FAIL"):
            out.append(_a(g, t0 + rng.uniform(0.2, 1.5), tw, typ, 4, "power", f"{typ} at {tw}"))
        for typ in ("CELL_OUTAGE", "RRU_UNREACHABLE", "SYNC_LOSS"):
            out.append(_a(g, t0 + rng.uniform(1.5, 5.0), tw, typ, 4, "radio", f"{typ} at {tw}"))
    return out


def config_push(g: nx.DiGraph, nodes: list[str], t0: float, rng: random.Random) -> list[Alarm]:
    """Scattered nodes, same CONFIG_* alarm, all within ~1.5 s, no compact topological explanation."""
    return [_a(g, t0 + rng.uniform(0, 1.5), n, "CONFIG_MISMATCH", 4, g.nodes[n]["layer"],
               f"Parameter set rejected at {n} after change window (synthetic)") for n in nodes]


def flapping(g: nx.DiGraph, sites: list[str], t0: float, duration: float, rng: random.Random) -> list[Alarm]:
    out = []
    for site in sites:
        typ = rng.choice(NOISE_LIST)
        t = t0 + rng.uniform(0, 2)
        while t < t0 + duration:
            out.append(_a(g, t, site, typ, 1, NOISE_TYPES[typ], f"{typ} at {site} (flapping, synthetic)"))
            t += rng.uniform(0.5, 2.5)
    return out


def load_burst(g: nx.DiGraph, n: int, t0: float, duration: float, rng: random.Random) -> list[Alarm]:
    pool = towers(g)
    out = []
    for _ in range(n):
        typ = rng.choice(NOISE_LIST)
        out.append(_a(g, t0 + rng.uniform(0, duration), rng.choice(pool), typ, rng.choice([1, 1, 2]),
                      NOISE_TYPES[typ], "background noise (synthetic load burst)"))
    return out


FAULTS = {"fiber_cut": fiber_cut, "power_outage": power_outage}
