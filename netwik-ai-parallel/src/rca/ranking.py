"""Root-cause ranking (Member 2).

Team contract:

    rank_root_cause(incident, graph) -> {"root", "confidence", "path", "affected_sites", ...}

`incident` may be a list of Alarm, a dict with an "alarms" key, an object with an
`.alarms` attribute, or classifier output (dicts holding an "alarm").

How a root is chosen (all heuristics, none of it a calibrated probability):
  1. Candidates = every alarming node plus all of its ancestors in the graph.
  2. For a candidate c with footprint D = {c} + descendants(c) and alarming set A:
       coverage    = |A & D| / |A|     how much of the incident c explains
       consistency = |A & D| / |D|     how much of c's footprint really alarmed
       earliness   = did c alarm before the others (silent roots get a low neutral value)
       self-evidence, layer match (does c's layer match the layer of the earliest alarms),
       impact      = share of sites below c (tiny tie-breaker toward the upstream node)
       score = 0.60*coverage*(0.5+0.5*consistency) + 0.15*earliness + 0.10*self_evidence
               + 0.10*layer_match + 0.05*impact
  3. Bad config push: many nodes alarm in the same instant with the same alarm
     type and NO compact topological explanation -> root = NMS-CONFIG.
  4. rank_root_causes() repeats the process on the unexplained alarms so two
     unrelated faults in one incident are both found.

Pure function: it reads the graph and returns plain Python data. Safe in worker
processes; the only state is a read-only per-process cache of graph reachability.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Set

import networkx as nx
import numpy as np

from src.common.schema import Alarm
from src.rca.explain import advice_for, build_explanation, kind_label, why_not_layers
from src.rca.graph import CONFIG_NODE, SITE_KIND, get_graph, get_index

W_BASE, W_EARLY, W_SELF, W_LAYER, W_IMPACT = 0.60, 0.15, 0.10, 0.10, 0.05
SILENT_EARLINESS = 0.35
SYNC_WINDOW_S = 2.0            # config push: 90% of nodes first alarm within this many seconds
MIN_COMMON_SITES = 6
COMPACT_CONSISTENCY = 0.6
ROOT_LIKE = re.compile(r"LOS|LINK_DOWN|MAINS|POWER|FIBER|FIBRE|RECTIFIER|BGP_SESSION|HEARTBEAT", re.I)
CONFIG_LIKE = re.compile(r"CONFIG|PROVISION|COMMIT|TEMPLATE|PARAM", re.I)


# ------------------------------------------------------------------ input handling
def incident_alarms(incident: Any) -> List[Alarm]:
    if isinstance(incident, dict) and "alarms" in incident:
        items = incident["alarms"]
    elif hasattr(incident, "alarms"):
        items = incident.alarms
    else:
        items = incident
    out: List[Alarm] = []
    for a in items:
        if isinstance(a, dict) and "alarm" in a:
            a = a["alarm"]
        if isinstance(a, Alarm):
            out.append(a)
        elif isinstance(a, dict):
            out.append(Alarm.from_dict(a))
        else:
            raise TypeError(f"cannot read an alarm from {type(a).__name__}")
    return out


class _Ev:
    """Evidence collected for one alarming node."""
    __slots__ = ("first", "count", "max_sev", "types", "layers")

    def __init__(self, ts: float):
        self.first, self.count, self.max_sev = ts, 0, 0
        self.types: Counter = Counter()
        self.layers: Counter = Counter()


def _collect(alarms: Sequence[Alarm], G: nx.DiGraph):
    ev: Dict[str, _Ev] = {}
    unmapped: List[Alarm] = []
    for a in alarms:
        if a.site_id not in G:
            unmapped.append(a)
            continue
        e = ev.get(a.site_id)
        if e is None:
            e = ev[a.site_id] = _Ev(float(a.ts))
        e.first = min(e.first, float(a.ts))
        e.count += 1
        e.max_sev = max(e.max_sev, int(a.severity))
        e.types[a.alarm_type] += 1
        e.layers[str(a.layer).lower()] += 1
    return ev, unmapped


def _early_layer(alarms: Sequence[Alarm], G: nx.DiGraph) -> Optional[str]:
    mapped = [a for a in alarms if a.site_id in G]
    if not mapped:
        return None
    t0 = min(a.ts for a in mapped)
    t1 = max(a.ts for a in mapped)
    cutoff = t0 + 0.2 * (t1 - t0) + 1.0
    layers = Counter(str(a.layer).lower() for a in mapped if a.ts <= cutoff)
    return layers.most_common(1)[0][0] if layers else None


# ------------------------------------------------------------------ scoring
def _score_candidates(ev: Dict[str, _Ev], G: nx.DiGraph, early_layer: Optional[str]) -> List[Dict[str, Any]]:
    idx = get_index(G)
    A: Set[str] = set(ev)
    cands: Set[str] = set(A)
    for n in A:
        cands |= idx.ancestors[n]
    t_min = min(e.first for e in ev.values())
    span = max(e.first for e in ev.values()) - t_min
    max_sites = max((len(idx.sites_under[c]) for c in cands), default=0) or 1
    rows = []
    for c in cands:
        D = idx.descendants[c] | {c}
        covered = len(A & D)
        coverage = covered / len(A)
        consistency = covered / len(D)
        if c in ev:
            e = ev[c]
            earliness = 1.0 if span < 1e-6 else 1.0 - (e.first - t_min) / span
            root_like = 1.0 if any(ROOT_LIKE.search(t) for t in e.types) else 0.0
            self_ev = 0.7 * min(e.max_sev, 5) / 5.0 + 0.3 * root_like
        else:
            earliness, self_ev = SILENT_EARLINESS, 0.0
        layer_match = 1.0 if (early_layer and G.nodes[c].get("layer") == early_layer) else 0.0
        impact = len(idx.sites_under[c]) / max_sites
        score = (W_BASE * coverage * (0.5 + 0.5 * consistency) + W_EARLY * earliness
                 + W_SELF * self_ev + W_LAYER * layer_match + W_IMPACT * impact)
        rows.append({"node": c, "score": score, "coverage": coverage, "consistency": consistency,
                     "alarmed": c in ev, "first_ts": ev[c].first if c in ev else None})
    rows.sort(key=lambda r: (-round(r["score"], 9), -r["consistency"],
                             r["first_ts"] if r["first_ts"] is not None else 9e18, r["node"]))
    return rows


def _confidence(rows: List[Dict[str, Any]]) -> float:
    s1 = rows[0]["score"]
    s2 = rows[1]["score"] if len(rows) > 1 else 0.0
    return float(min(0.99, max(0.05, 0.45 * s1 + 0.55 * min(1.0, (s1 - s2) / 0.2))))


def _compact_cover(ev: Dict[str, _Ev], G: nx.DiGraph, max_roots: int = 3) -> float:
    """Share of alarming nodes that up to `max_roots` COMPACT footprints explain
    (a footprint is compact when at least 60% of it alarmed)."""
    idx = get_index(G)
    A = set(ev)
    remaining = set(A)
    cands: Set[str] = set(A)
    for n in A:
        cands |= idx.ancestors[n]
    cands.discard(CONFIG_NODE)
    for _ in range(max_roots):
        best, best_key = None, (0, 0.0)
        for c in cands:
            D = idx.descendants[c] | {c}
            cons = len(A & D) / len(D)
            gain = len(D & remaining)
            if cons >= COMPACT_CONSISTENCY and (gain, cons) > best_key:
                best, best_key = D, (gain, cons)
        if best is None or best_key[0] == 0:
            break
        remaining -= best
        if not remaining:
            break
    return 1.0 - len(remaining) / len(A)


def _common_cause(ev: Dict[str, _Ev], G: nx.DiGraph, best: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Detect a bad config push (see module docstring). Returns evidence or None."""
    n = len(ev)
    if n < MIN_COMMON_SITES:
        return None
    firsts = np.sort([e.first for e in ev.values()])
    spread = float(np.percentile(firsts, 90) - firsts[0])
    if spread > SYNC_WINDOW_S:
        return None
    per_type: Counter = Counter()
    for e in ev.values():
        per_type.update(set(e.types))
    dom_type, dom_n = per_type.most_common(1)[0]
    share = dom_n / n
    if share < 0.6:
        return None
    config_hint = bool(CONFIG_LIKE.search(dom_type))
    if not config_hint:
        if best["consistency"] >= COMPACT_CONSISTENCY:
            return None                       # a compact physical explanation exists
        if _compact_cover(ev, G) >= 0.9:
            return None                       # a few compact faults explain everything
    return {"dominant_type": dom_type, "share": share, "spread_s": spread, "hint": config_hint, "n": n}


# ------------------------------------------------------------------ result building
def _impact_rows(G: nx.DiGraph, sites: Sequence[str], ev: Dict[str, _Ev]) -> List[Dict[str, Any]]:
    rows = []
    for s in sites:
        subs = int(G.nodes[s].get("subscribers", 0) or 0)
        sev = ev[s].max_sev if s in ev else 3
        rows.append({"site_id": s, "priority": round(subs * (0.5 + sev / 10.0), 1),
                     "subscribers": subs, "alarmed": s in ev})
    rows.sort(key=lambda r: (-r["priority"], r["site_id"]))
    return rows


def _deepest_path(G: nx.DiGraph, root: str, ev: Dict[str, _Ev]) -> List[str]:
    idx = get_index(G)
    best, best_key = None, (-1, 0.0)
    for n in ev:
        if n == root or n in idx.descendants[root]:
            try:
                p = nx.shortest_path(G, root, n) if n != root else [root]
            except nx.NetworkXNoPath:
                continue
            key = (len(p), -ev[n].first)
            if key > best_key:
                best, best_key = p, key
    return best or [root]


def _result(G, root, conf, mechanism, ev, alarms, unmapped, rows, path, sites,
            explained, extra=None) -> Dict[str, Any]:
    attrs = G.nodes[root] if root in G else {}
    impact = _impact_rows(G, sites, ev)
    layer_counts = Counter(str(a.layer).lower() for a in alarms if a.site_id in G)
    out: Dict[str, Any] = {
        "root": root,
        "confidence": round(float(conf), 4),
        "path": list(path),
        "affected_sites": [r["site_id"] for r in impact],
        "root_kind": attrs.get("kind", "unknown"),
        "root_layer": attrs.get("layer", "unknown"),
        "mechanism": mechanism,
        "explained_nodes": sorted(explained),
        "alarmed_nodes": len(explained),
        "explained_alarms": int(sum(ev[n].count for n in explained if n in ev)),
        "total_alarms": len(alarms),
        "unmapped_alarms": len(unmapped),
        "layer_counts": dict(layer_counts),
        "impact_ranking": impact,
        "candidates": [{"node": r["node"], "score": round(r["score"], 4)} for r in (rows or [])[:3]],
        "other_roots": [],
        "advisory_only": True,
    }
    if rows:
        out.update(score=round(rows[0]["score"], 4), coverage=round(rows[0]["coverage"], 4),
                   consistency=round(rows[0]["consistency"], 4))
    if extra:
        out.update(extra)
    out["advice"] = advice_for(out["root_kind"])
    out["why_not"] = why_not_layers(out)
    out["explanation"] = build_explanation(out, G, ev)
    return out


def _rank_once(alarms: Sequence[Alarm], G: nx.DiGraph, allow_common_cause: bool) -> Dict[str, Any]:
    ev, unmapped = _collect(alarms, G)
    if not ev:                                # nothing maps onto the graph
        first = min(alarms, key=lambda a: a.ts)
        sites = sorted({a.site_id for a in alarms})
        return {"root": first.site_id, "confidence": 0.2, "path": [first.site_id],
                "affected_sites": sites, "root_kind": "unmapped", "root_layer": first.layer,
                "mechanism": "unmapped", "explained_nodes": sites, "alarmed_nodes": len(sites),
                "total_alarms": len(alarms), "unmapped_alarms": len(unmapped), "layer_counts": {},
                "impact_ranking": [], "candidates": [], "other_roots": [], "advisory_only": True,
                "advice": advice_for("unmapped"), "why_not": [],
                "explanation": (f"{len(sites)} alarming site(s) are not in the dependency graph, so no "
                                f"topological root cause can be given. Earliest alarm: {first.site_id}. "
                                "Advisory only.")}
    idx = get_index(G)
    rows = _score_candidates(ev, G, _early_layer(alarms, G))
    best = rows[0]
    if allow_common_cause:
        cc = _common_cause(ev, G, best)
        if cc:
            root = CONFIG_NODE if CONFIG_NODE in G else "COMMON-CAUSE-CHANGE"
            earliest = min(ev, key=lambda n: (ev[n].first, n))
            sites = [n for n in ev if G.nodes[n].get("kind") == SITE_KIND] or sorted(ev)
            conf = min(0.95, max(0.5, 0.55 + 0.25 * cc["share"] + 0.15 * min(1.0, cc["n"] / 20)
                                 + (0.05 if cc["hint"] else 0.0)))
            return _result(G, root, conf, "common_cause_change", ev, alarms, unmapped, rows,
                           [root, earliest], sites, set(ev), extra={"common_cause": cc})
    root = best["node"]
    footprint = idx.descendants[root] | {root}
    explained = {n for n in ev if n in footprint}
    sites = sorted(set(idx.sites_under[root]) | {n for n in explained if G.nodes[n].get("kind") == SITE_KIND})
    return _result(G, root, _confidence(rows), "topology", ev, alarms, unmapped, rows,
                   _deepest_path(G, root, ev), sites, explained)


# ------------------------------------------------------------------ public API
def rank_root_cause(incident: Any, graph: Optional[nx.DiGraph] = None) -> Dict[str, Any]:
    """Team contract. Returns the top root cause; unrelated extra faults found in
    the same incident are listed under "other_roots"."""
    G = graph if graph is not None else get_graph()
    results = rank_root_causes(incident, G)
    if not results:
        return {"root": None, "confidence": 0.0, "path": [], "affected_sites": [],
                "root_kind": "none", "root_layer": "none", "mechanism": "empty",
                "explanation": "No alarms in this incident.", "other_roots": [], "advisory_only": True}
    top = dict(results[0])
    top["other_roots"] = [{"root": r["root"], "confidence": r["confidence"], "path": r["path"],
                           "affected_sites": r["affected_sites"], "root_kind": r["root_kind"],
                           "explanation": r["explanation"]} for r in results[1:]]
    return top


def rank_root_causes(incident: Any, graph: Optional[nx.DiGraph] = None, max_roots: int = 4,
                     min_remaining: int = 3, min_remaining_frac: float = 0.10) -> List[Dict[str, Any]]:
    """All root causes in an incident, strongest first (handles concurrent faults)."""
    G = graph if graph is not None else get_graph()
    alarms = incident_alarms(incident)
    if not alarms:
        return []
    results: List[Dict[str, Any]] = []
    remaining = alarms
    total_nodes = len({a.site_id for a in alarms if a.site_id in G}) or 1
    while remaining and len(results) < max_roots:
        res = _rank_once(remaining, G, allow_common_cause=not results)
        results.append(res)
        explained = set(res["explained_nodes"])
        remaining = [a for a in remaining if a.site_id in G and a.site_id not in explained]
        left = len({a.site_id for a in remaining})
        if left < min_remaining or left < min_remaining_frac * total_nodes:
            break
    return results
