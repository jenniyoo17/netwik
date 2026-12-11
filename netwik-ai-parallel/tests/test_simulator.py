import networkx as nx
import pytest

from src.common.schema import Alarm, validate
from src.simulator.scenario import list_scenarios, load_config, load_scenario
from src.simulator.topology import build_topology

IDS = [c["id"] for c in list_scenarios()]


def test_five_scenarios_exist():
    assert IDS == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("sid", IDS)
def test_every_injected_alarm_is_synthetic_and_valid(sid):
    sc = load_scenario(sid)
    assert sc.alarms, "scenario produced no alarms"
    for a in sc.alarms:
        assert a.synthetic is True
        validate(a)
    assert [a.ts for a in sc.alarms] == sorted(a.ts for a in sc.alarms)


@pytest.mark.parametrize("sid", IDS)
def test_generation_is_deterministic(sid):
    assert load_scenario(sid).alarms == load_scenario(sid).alarms


@pytest.mark.parametrize("sid", IDS)
def test_config_has_required_fields(sid):
    cfg = load_config(sid)
    for key in ("id", "name", "topology", "faults", "expected_roots", "speed", "workers"):
        assert key in cfg


def test_expected_roots_exist_in_graph():
    for sid in IDS:
        sc = load_scenario(sid)
        for root in sc.expected_roots:
            assert root in sc.graph


def test_expected_roots_match_member2_ground_truth():
    """Contract test: Member 2 owns the ground truth. If they change it, this fails and we notice."""
    from src.rca.scenario_truth import SCENARIOS
    ours = {sid: sorted(load_scenario(sid).expected_roots) for sid in IDS}
    theirs = {i + 1: sorted(v["roots"]) for i, v in enumerate(SCENARIOS.values())}
    assert ours == theirs


def test_every_alarm_site_is_a_graph_node():
    for sid in IDS:
        sc = load_scenario(sid)
        assert {a.site_id for a in sc.alarms} <= set(sc.graph.nodes)


def test_fiber_cut_is_a_storm():
    assert len(load_scenario(1).alarms) >= 200


def test_config_push_is_one_alarm_type_in_a_short_burst():
    alarms = load_scenario(3).alarms
    assert {a.alarm_type for a in alarms} == {"CONFIG_MISMATCH"}
    assert max(a.ts for a in alarms) - min(a.ts for a in alarms) < 2.0


def test_noise_scenario_is_all_low_severity():
    assert max(a.severity for a in load_scenario(4).alarms) <= 2


def test_silent_root_really_has_no_alarm():
    sc = load_scenario(2)      # PWR-HYD-2 is configured silent
    assert "PWR-HYD-2" not in {a.site_id for a in sc.alarms}


def test_burst_scales_with_load_scale():
    assert len(load_scenario(5, 0.1).alarms) < len(load_scenario(5, 1.0).alarms) / 4


def test_topology_every_tower_has_fibre_and_power_parent():
    g = build_topology()
    for n, d in g.nodes(data=True):
        if d.get("kind") == "tower":
            assert {g.nodes[p]["kind"] for p in g.predecessors(n)} == {"fibre_segment", "power_feeder"}
    assert nx.is_directed_acyclic_graph(g)


def test_alarm_roundtrip_from_dict_strings():
    a = Alarm.from_dict({"ts": "1.5", "site_id": "S", "region": "R", "layer": "radio", "alarm_type": "X",
                         "severity": "3", "message": "m", "synthetic": "True", "extra": "ignored"})
    assert a.ts == 1.5 and a.severity == 3 and a.synthetic is True
