"""Optional learned dependencies from alarm co-occurrence (Member 2).

Nodes whose alarms repeatedly follow another node's alarms within `lag_s`
are linked u -> v ("v tends to alarm after u"). This is correlation, not proof
of dependency; use it only when no topology exists.

cooccurrence_block() computes a row block so Member 1 can parallelise it:
    C[i0:i1, :]  =  sum over bins t of  B[t-1][:, i0:i1].T @ B[t]
"""
from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

import networkx as nx
import numpy as np

from src.common.schema import Alarm, ts_seconds


def binary_matrix(alarms: Sequence[Alarm], bin_s: float = 5.0) -> Tuple[np.ndarray, List[str]]:
    """(n_bins, n_nodes) 0/1 matrix: did node alarm in this time bin?"""
    nodes = sorted({a.site_id for a in alarms})
    if not alarms:
        return np.zeros((0, 0), dtype=np.float32), nodes
    idx = {n: i for i, n in enumerate(nodes)}
    t0 = min(ts_seconds(a.ts) for a in alarms)
    nb = int((max(ts_seconds(a.ts) for a in alarms) - t0) // bin_s) + 1
    B = np.zeros((nb, len(nodes)), dtype=np.float32)
    for a in alarms:
        B[int((ts_seconds(a.ts) - t0) // bin_s), idx[a.site_id]] = 1.0
    return B, nodes


def cooccurrence_block(B: np.ndarray, i0: int, i1: int) -> np.ndarray:
    """Rows i0:i1 of the lagged co-occurrence matrix. Pure function."""
    if B.shape[0] < 2:
        return np.zeros((i1 - i0, B.shape[1]), dtype=np.float32)
    return (B[:-1, i0:i1].T @ B[1:]).astype(np.float32)


def cooccurrence_matrix(B: np.ndarray, block: int = 64) -> np.ndarray:
    n = B.shape[1]
    return np.vstack([cooccurrence_block(B, i, min(i + block, n)) for i in range(0, n, block)]) \
        if n else np.zeros((0, 0), dtype=np.float32)


def learn_graph(alarms: Sequence[Alarm], bin_s: float = 5.0, min_count: int = 3,
                min_conf: float = 0.6) -> nx.DiGraph:
    """Edge u->v when P(v alarms in next bin | u alarmed) >= min_conf, count >= min_count,
    and u->v is stronger than v->u. Node attrs are copied from the alarms."""
    B, nodes = binary_matrix(alarms, bin_s)
    G = nx.DiGraph(name="learned-from-cooccurrence")
    meta: Dict[str, Alarm] = {a.site_id: a for a in alarms}
    for n in nodes:
        a = meta[n]
        G.add_node(n, layer=a.layer, kind="tower", region=a.region, name=n, subscribers=0)
    if not nodes:
        return G
    C = cooccurrence_matrix(B)
    occ = np.maximum(B[:-1].sum(axis=0), 1) if B.shape[0] > 1 else np.ones(len(nodes))
    for i in range(len(nodes)):
        for j in range(len(nodes)):
            if i != j and C[i, j] >= min_count and C[i, j] / occ[i] >= min_conf and C[i, j] > C[j, i]:
                G.add_edge(nodes[i], nodes[j], weight=float(C[i, j]))
    return G
