"""Scenario topology = Member 2's graph (src/rca/graph.py). Member 2 OWNS the graph; this is a thin wrapper.

Node ids (from Member 2): CORE-1, NMS-CONFIG, AGG-<R>, FIB-<R>-<n>, PWR-<R>-<n>, TWR-<R>-<nn>.
Edges point upstream -> downstream (cause -> symptom).
"""
from __future__ import annotations

import networkx as nx

from src.rca.graph import SITE_KIND, build_demo_topology

# 20 towers per fibre segment so that one fibre cut really is an alarm storm (200+ alarms).
DEFAULT_TOPOLOGY = {"regions": ["BLR", "HYD"], "segments": 3, "towers_per_segment": 20, "feeders_per_region": 4}


def build_topology(cfg: dict | None = None) -> nx.DiGraph:
    cfg = {**DEFAULT_TOPOLOGY, **(cfg or {})}
    return build_demo_topology(regions=tuple(cfg["regions"]), segments=cfg["segments"],
                               towers_per_segment=cfg["towers_per_segment"],
                               feeders_per_region=cfg["feeders_per_region"])


def towers(g: nx.DiGraph) -> list[str]:
    return sorted(n for n, d in g.nodes(data=True) if d.get("kind") == SITE_KIND)


def towers_below(g: nx.DiGraph, node: str) -> list[str]:
    return sorted(n for n in nx.descendants(g, node) | {node} if g.nodes[n].get("kind") == SITE_KIND)
