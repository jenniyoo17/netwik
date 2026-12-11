import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import random
import networkx as nx
import numpy as np
from src.rca.graph import build_demo_topology, graph_from_adjacency, graph_from_dict, graph_to_dict
from src.rca.ranking import rank_root_cause, rank_root_causes
from src.rca.evaluation import simulate_fault, simulate_config_push
from src.rca.cooccurrence import learn_graph
from src.common.schema import Alarm

G = build_demo_topology()


def test_topology():
    assert G.number_of_nodes() == 66 and nx.is_directed_acyclic_graph(G)
    assert graph_from_dict(graph_to_dict(G)).number_of_edges() == G.number_of_edges()


def test_adjacency():
    adj = np.array([[0, 1, 0], [1, 0, 1], [0, 1, 0]])
    g = graph_from_adjacency(adj)
    assert g.number_of_nodes() == 3 and g.number_of_edges() == 2


def _run(root, seed):
    return rank_root_cause(simulate_fault(G, root, random.Random(seed)), G)


def test_fibre_and_power():
    for root in ("FIB-BLR-2", "PWR-HYD-2"):
        for s in range(10):
            r = _run(root, s)
            assert r["root"] == root and r["affected_sites"] and r["path"][0] == root
            assert 0 <= r["confidence"] <= 1 and r["explanation"]


def test_config_push():
    r = rank_root_cause(simulate_config_push(G, random.Random(3)), G)
    assert r["root"] == "NMS-CONFIG"


def test_concurrent():
    al = simulate_fault(G, "FIB-HYD-3", random.Random(1)) + simulate_fault(G, "PWR-BLR-3", random.Random(2))
    roots = {r["root"] for r in rank_root_causes(al, G)}
    assert {"FIB-HYD-3", "PWR-BLR-3"} <= roots


def test_no_mutation_and_determinism():
    al = simulate_fault(G, "FIB-BLR-1", random.Random(0))
    n = G.number_of_edges()
    assert rank_root_cause(al, G)["root"] == rank_root_cause(list(al), G)["root"]
    assert G.number_of_edges() == n


def test_learned_graph():
    al = []
    for k in range(6):
        al += [Alarm(ts=k * 100.0, site_id="A", region="R", layer="radio", alarm_type="X", severity=3),
               Alarm(ts=k * 100.0 + 6, site_id="B", region="R", layer="radio", alarm_type="X", severity=3)]
    assert ("A", "B") in learn_graph(al).edges
