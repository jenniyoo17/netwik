"""Plain-language explanations (Member 2). Templates only.

Every sentence is filled from facts in the graph and the incident (root, path,
counts, alarm times). No language model is used, so nothing can be invented.
(An optional LLM could rephrase these facts later; it must never add new ones.)
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from src.common.schema import LAYERS

KIND_LABEL = {
    "fibre_segment": "Fibre segment", "power_feeder": "Power feeder", "tower": "Tower",
    "agg_switch": "Aggregation switch", "core_router": "Core router",
    "change_management": "Configuration change", "unmapped": "Unmapped element",
}
ADVICE = {
    "fibre_segment": "Check the splice box and the fibre route for digging or damage; send the nearest field team to the suspected cut.",
    "power_feeder": "Check the feeder breaker, the mains supply and diesel-generator fuel; confirm the batteries are carrying the load.",
    "tower": "Visit the site: check the radio unit, its power supply and the transport hand-off.",
    "agg_switch": "Check the aggregation switch (power, optics, uplinks) before dispatching crews to individual sites.",
    "core_router": "Escalate to the core network team: check the router and its upstream links.",
    "change_management": "Review the changes pushed in the last hour and roll back the suspect one through your normal change process.",
    "unmapped": "Add these sites to the dependency graph, then re-run the diagnosis.",
}
DEFAULT_ADVICE = "Inspect this element and the element it depends on."


def kind_label(kind: str) -> str:
    return KIND_LABEL.get(kind, kind.replace("_", " ").capitalize())


def advice_for(kind: str) -> str:
    return ADVICE.get(kind, DEFAULT_ADVICE)


def _clock(ts: float) -> str:
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%H:%M:%S UTC")
    except (OverflowError, OSError, ValueError):
        return f"t={ts:.0f}s"


def why_not_layers(result: Dict[str, Any]) -> List[str]:
    """Answer 'why not power / transport / radio / core?' from the layer counts."""
    root_layer = result.get("root_layer")
    counts = result.get("layer_counts", {})
    out = []
    for layer in LAYERS:
        if layer == root_layer:
            continue
        n = counts.get(layer, 0)
        if n == 0:
            out.append(f"{layer.capitalize()} ruled out: no {layer}-layer alarms in this incident.")
        elif result.get("mechanism") == "common_cause_change":
            continue
        else:
            out.append(f"{n} {layer}-layer alarm(s) are treated as downstream symptoms, not the cause.")
    return out


def build_explanation(result: Dict[str, Any], G, ev) -> str:
    root = result["root"]
    pct = round(100 * result["confidence"])
    n_nodes, n_sites = result["alarmed_nodes"], len(result["affected_sites"])
    advisory = " Advisory only: Netwik AI makes no change to the network."

    if result["mechanism"] == "common_cause_change":
        cc = result.get("common_cause", {})
        return (f"{n_nodes} elements raised '{cc.get('dominant_type', 'the same')}' alarms within "
                f"{cc.get('spread_s', 0):.1f} s of each other, scattered across the network with no shared "
                f"physical fault in the dependency graph. This points to a common-cause configuration "
                f"change ({root}), not a physical failure (confidence {pct}%). "
                f"{advice_for(result['root_kind'])}" + advisory)

    label, layer = kind_label(result["root_kind"]), result["root_layer"]
    parts = [f"{label} {root} ({layer} layer) is the most likely root cause (confidence {pct}%)."]
    explained = [ev[n].first for n in result["explained_nodes"] if n in ev]
    if root in ev:
        when = "first" if ev[root].first <= min(explained) + 1e-9 else f"at {_clock(ev[root].first)}"
        parts.append(f"It alarmed {when}" + (f", at {_clock(ev[root].first)}." if when == "first" else "."))
    else:
        parts.append("It raised no alarm itself, but it is the one element that explains the pattern.")
    parts.append(f"{n_nodes} alarming element(s) trace back to it, affecting {n_sites} site(s).")
    if len(result["path"]) > 1:
        parts.append("Cause-to-symptom path: " + " -> ".join(result["path"]) + ".")
    parts.extend(result.get("why_not", []))
    parts.append(advice_for(result["root_kind"]))
    return " ".join(parts) + advisory
