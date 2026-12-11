"""Ground-truth root cause + graph for the 5 demo scenarios (Member 2).

Member 3's injector should emit alarms whose site_id is a graph node id and
whose alarm_type follows the conventions below. Roots may be silent (no alarm).

ALARM CONVENTIONS (for the injector)
  fibre cut        : FIB-* silent or LOS; towers below: LINK_DOWN / LOS (transport)
  power outage     : PWR-* silent or MAINS_FAIL; towers below: POWER_LOSS (power)
  bad config push  : many unrelated nodes, same CONFIG_* type, within ~2 s
  noise flapping   : one-off LINK_FLAP / DUPLICATE alarms, no root
  concurrent faults: two of the above in different regions at once
"""
from __future__ import annotations

from typing import Dict, List

from src.rca.graph import CONFIG_NODE, build_demo_topology

SCENARIOS: Dict[str, Dict] = {
    "fiber_cut": {"roots": ["FIB-BLR-2"], "description": "Fibre segment 2 in Bangalore is cut."},
    "power_outage": {"roots": ["PWR-HYD-2"], "description": "Hyderabad power feeder 2 fails."},
    "bad_config_push": {"roots": [CONFIG_NODE], "description": "A bad configuration push hits scattered nodes."},
    "noise_flapping": {"roots": [], "description": "Flapping and duplicate alarms only; no real fault."},
    "concurrent_faults": {"roots": ["FIB-HYD-3", "PWR-BLR-3"],
                          "description": "A fibre cut and a power outage in different regions."},
}


def ground_truth(name: str) -> List[str]:
    return list(SCENARIOS[name]["roots"])


def scenario_graph():
    return build_demo_topology()
