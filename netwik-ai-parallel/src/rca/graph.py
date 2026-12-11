"""Dependency graph builder (Member 2), NetworkX instead of Neo4j.

EDGE DIRECTION: an edge u -> v means "v depends on u", so a failure of u can
cause alarms at v. Root causes sit upstream, symptoms downstream.

Node attributes: layer (power/transport/radio/core), kind, region, name,
subscribers (towers only). Alarm.site_id must equal the node id.

Three ways to get a graph:
  1. build_demo_topology()        manual topology used by all five scenarios
  2. graph_from_adjacency(...)    Huawei/gCastle topology.npy (undirected -> oriented)
  3. src.rca.cooccurrence         learned from alarm history (optional)

get_graph() returns one cached graph per PROCESS, so worker processes load the
topology once and never share mutable state.
"""
from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path
from typing import Any, Dict, FrozenSet, Optional, Sequence

import networkx as nx
import numpy as np

CONFIG_NODE = "NMS-CONFIG"          # pseudo node used as the root of a bad config push
CORE_NODE = "CORE-1"
SITE_KIND = "tower"                 # nodes of this kind are the customer-facing "sites"


def build_demo_topology(regions: Sequence[str] = ("BLR", "HYD"), segments: int = 3,
                        towers_per_segment: int = 8, feeders_per_region: int = 4) -> nx.DiGraph:
    """Core -> aggregation -> chain of fibre segments -> towers, plus power
    feeders. Each tower depends on ONE fibre segment and ONE power feeder.
    Feeder blocks deliberately straddle segment boundaries, so a power outage
    and a fibre cut never hit exactly the same set of towers.

    Default size: 2 regions x (1 agg + 3 fibre + 4 feeders + 24 towers) + core + config = 66 nodes.
    """
    G = nx.DiGraph(name="netwik-demo-topology")
    G.add_node(CORE_NODE, layer="core", kind="core_router", region="CORE", name="Core router", subscribers=0)
    G.add_node(CONFIG_NODE, layer="core", kind="change_management", region="CORE",
               name="Network management / configuration push", subscribers=0)
    total = segments * towers_per_segment
    block = math.ceil(total / feeders_per_region)
    for r in regions:
        agg = f"AGG-{r}"
        G.add_node(agg, layer="transport", kind="agg_switch", region=r, name=f"Aggregation switch {r}", subscribers=0)
        G.add_edge(CORE_NODE, agg)
        for f in range(1, feeders_per_region + 1):
            G.add_node(f"PWR-{r}-{f}", layer="power", kind="power_feeder", region=r,
                       name=f"Power feeder {r}-{f}", subscribers=0)
        prev = agg
        for s in range(1, segments + 1):
            seg = f"FIB-{r}-{s}"
            G.add_node(seg, layer="transport", kind="fibre_segment", region=r,
                       name=f"Fibre segment {r}-{s}", subscribers=0)
            G.add_edge(prev, seg)
            prev = seg
        for i in range(total):
            tw = f"TWR-{r}-{i + 1:02d}"
            seg, feeder = f"FIB-{r}-{i // towers_per_segment + 1}", f"PWR-{r}-{i // block + 1}"
            G.add_node(tw, layer="radio", kind=SITE_KIND, region=r, name=f"Tower {r}-{i + 1:02d}",
                       subscribers=500 + (i * 137) % 1500)      # fixed demo numbers, not real data
            G.add_edge(seg, tw)
            G.add_edge(feeder, tw)
    return G


def graph_from_adjacency(adj: np.ndarray, prefix: str = "DEV-", layer: str = "radio",
                         root: Optional[int] = None) -> nx.DiGraph:
    """Turn an UNDIRECTED topology (Huawei topology.npy) into a directed
    dependency graph by orienting every edge away from `root` (default: the
    highest-degree device) with a breadth-first search.

    ASSUMPTION (document in the report): the dataset gives neighbours, not the
    direction of dependency, so the orientation is a modelling choice.
    """
    adj = np.asarray(adj)
    if adj.ndim != 2 or adj.shape[0] != adj.shape[1]:
        raise ValueError(f"topology must be a square matrix, got shape {adj.shape}")
    n = adj.shape[0]
    sym = (adj != 0) | (adj.T != 0)
    np.fill_diagonal(sym, False)
    G = nx.DiGraph(name="huawei-topology")
    for i in range(n):
        G.add_node(f"{prefix}{i}", layer=layer, kind=SITE_KIND, region="REG-0", name=f"Device {i}", subscribers=1000)
    seen = np.zeros(n, dtype=bool)
    degree = sym.sum(axis=1)
    order = ([root] if root is not None else []) + [int(i) for i in np.argsort(-degree, kind="stable")]
    comp = 0
    for start in order:
        if seen[start]:
            continue
        seen[start] = True
        q = deque([start])
        members = []
        while q:
            u = q.popleft()
            members.append(u)
            for v in np.flatnonzero(sym[u]):
                if not seen[v]:
                    seen[v] = True
                    G.add_edge(f"{prefix}{u}", f"{prefix}{int(v)}")
                    q.append(int(v))
        for m in members:
            G.nodes[f"{prefix}{m}"]["region"] = f"REG-{comp}"
        comp += 1
    return G


def graph_to_dict(G: nx.DiGraph) -> Dict[str, Any]:
    """JSON-friendly form (for the dashboard to draw the topology)."""
    return {"nodes": [{"id": n, **{k: v for k, v in d.items()}} for n, d in G.nodes(data=True)],
            "edges": [[u, v] for u, v in G.edges()]}


def graph_from_dict(d: Dict[str, Any]) -> nx.DiGraph:
    G = nx.DiGraph()
    for node in d["nodes"]:
        attrs = {k: v for k, v in node.items() if k != "id"}
        G.add_node(node["id"], **attrs)
    G.add_edges_from(tuple(e) for e in d["edges"])
    return G


def save_graph(G: nx.DiGraph, path: Path) -> None:
    Path(path).write_text(json.dumps(graph_to_dict(G), indent=1))


def load_graph(path: Path) -> nx.DiGraph:
    return graph_from_dict(json.loads(Path(path).read_text()))


# ---------------------------------------------------------------- cached index
class GraphIndex:
    """Precomputed reachability so ranking does not re-walk the graph for each
    incident. Rebuilt automatically if the node/edge count changes."""

    def __init__(self, G: nx.DiGraph):
        self.key = (G.number_of_nodes(), G.number_of_edges())
        self.descendants: Dict[str, FrozenSet[str]] = {n: frozenset(nx.descendants(G, n)) for n in G}
        self.ancestors: Dict[str, FrozenSet[str]] = {n: frozenset(nx.ancestors(G, n)) for n in G}
        self.sites_under: Dict[str, FrozenSet[str]] = {
            n: frozenset(x for x in self.descendants[n] | {n} if G.nodes[x].get("kind") == SITE_KIND)
            for n in G}


def get_index(G: nx.DiGraph) -> GraphIndex:
    idx = G.graph.get("_index")
    if idx is None or idx.key != (G.number_of_nodes(), G.number_of_edges()):
        idx = GraphIndex(G)
        G.graph["_index"] = idx
    return idx


_GRAPH: Optional[nx.DiGraph] = None


def get_graph() -> nx.DiGraph:
    """Per-process cached demo topology (also builds its index once)."""
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_demo_topology()
        get_index(_GRAPH)
    return _GRAPH


def set_graph(G: nx.DiGraph) -> None:
    """Replace this process's graph (e.g. a Huawei topology) before processing."""
    global _GRAPH
    _GRAPH = G
    get_index(G)
