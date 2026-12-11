"""Top-1 root-cause accuracy over simulated scenarios (Member 2).

CAVEAT: scenarios come from our own simulator, so accuracy is optimistic
compared with a real network. Report it as such.
"""
from __future__ import annotations

import random
from typing import Dict, List

import networkx as nx

from src.common.schema import Alarm
from src.rca.graph import CONFIG_NODE, build_demo_topology
from src.rca.ranking import rank_root_causes
from src.rca.scenario_truth import SCENARIOS


def _alarm(G, n, ts, atype, sev=4):
    d = G.nodes[n]
    return Alarm(ts=ts, site_id=n, region=d["region"], layer=d["layer"], alarm_type=atype,
                 severity=sev, message=f"{atype} at {n}", synthetic=True)


def simulate_fault(G, root: str, rng: random.Random, t0=1_700_000_000.0,
                   drop=0.1, silent=0.2) -> List[Alarm]:
    """Alarms propagate downstream with 1-4 s per hop; some are dropped; the root may be silent."""
    atype = {"power": "AC_MAINS_FAIL", "transport": "LOS"}.get(G.nodes[root]["layer"], "HEARTBEAT_LOST")
    out = []
    if rng.random() >= silent:
        out.append(_alarm(G, root, t0, atype))
    depth = nx.single_source_shortest_path_length(G, root)
    for n, h in depth.items():
        if n == root or rng.random() < drop:
            continue
        out.append(_alarm(G, n, t0 + h * rng.uniform(1, 4), "CELL_OUTAGE" if G.nodes[n]["layer"] == "radio" else "LINK_DOWN"))
    return out


def simulate_config_push(G, rng: random.Random, t0=1_700_000_000.0) -> List[Alarm]:
    nodes = rng.sample([n for n in G if n not in (CONFIG_NODE,)], 14)
    return [_alarm(G, n, t0 + rng.uniform(0, 1.5), "CONFIG_MISMATCH", 4) for n in nodes]


def simulate_noise(G, rng: random.Random, t0=1_700_000_000.0) -> List[Alarm]:
    towers = [n for n in G if G.nodes[n]["kind"] == "tower"]
    out = []
    for n in rng.sample(towers, 4):
        out += [_alarm(G, n, t0 + rng.uniform(0, 300) + k * 40, "LINK_FLAP", 1) for k in range(2)]
    return out


def run_scenario(name: str, G, rng: random.Random):
    s = SCENARIOS[name]
    if name == "bad_config_push":
        return simulate_config_push(G, rng)
    if name == "noise_flapping":
        return simulate_noise(G, rng)
    al = []
    for r in s["roots"]:
        al += simulate_fault(G, r, rng)
    return sorted(al, key=lambda a: a.ts)


def _threats_only(alarms):
    from src.ml.classifier import classify
    return [r["alarm"] for r in classify(alarms) if r["is_threat"]]


def evaluate(trials: int = 50, seed: int = 0) -> Dict[str, Dict]:
    G = build_demo_topology()
    rng = random.Random(seed)
    report = {}
    for name, s in SCENARIOS.items():
        hits = 0
        for _ in range(trials):
            al = run_scenario(name, G, rng)
            al = _threats_only(al)          # pipeline order: classify first, then RCA
            roots = {r["root"] for r in rank_root_causes(al, G)} if al else set()
            truth = set(s["roots"])
            hits += (not roots) if not truth else bool(truth <= roots) and len(roots) <= len(truth)
        report[name] = {"trials": trials, "top1_accuracy": round(hits / trials, 3)}
    return report


if __name__ == "__main__":
    for k, v in evaluate().items():
        print(f"{k:20s} {v['top1_accuracy']:.2f}  ({v['trials']} trials)")
