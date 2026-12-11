"""End-to-end: scenario -> replay -> pipeline (stand-in or real) -> events. Run at max speed."""
import pytest

from src.simulator.runner import run_scenario

CONTRACT_EVENTS = {"scenario_started", "raw_count", "incident_count", "incident_card", "latency_ms", "scenario_done"}


def run(sid, workers):
    events = []
    summary = run_scenario(sid, 0, workers, events.append)
    return summary, events


@pytest.mark.parametrize("sid", [1, 2, 3, 4])
def test_scenarios_1_to_4_detect_expected_root(sid):
    summary, _ = run(sid, 1)
    assert summary["match"], (summary["expected_roots"], summary["detected_roots"])
    assert summary["incidents"] < summary["raw"]


def test_events_follow_contract():
    _, events = run(1, 1)
    assert CONTRACT_EVENTS <= {e["type"] for e in events}
    card = next(e for e in events if e["type"] == "incident_card")
    for key in ("incident_id", "root", "confidence", "path", "affected_sites", "latency_ms", "advisory"):
        assert key in card
    assert 0 <= card["confidence"] <= 1
    assert all(isinstance(s, dict) and "site_id" in s for s in card["affected_sites"])
    assert card["synthetic"] is True
    assert all("priority" in s for s in card["affected_sites"])


def test_storm_collapses_to_one_incident():
    summary, _ = run(1, 1)
    assert summary["raw"] >= 200 and summary["incidents"] == 1 and summary["detected_roots"] == ["FIB-BLR-2"]


def test_noise_scenario_yields_no_incident():
    summary, _ = run(4, 1)
    assert summary["incidents"] == 0 and summary["detected_roots"] == []


def test_two_unrelated_faults_give_two_incidents():
    summary, _ = run(5, 1)
    assert summary["incidents"] == 2 and summary["match"]


@pytest.mark.parametrize("workers", [2, 4])
def test_parallel_result_equals_serial_result(workers):
    serial, _ = run(5, 1)
    parallel, _ = run(5, workers)
    for key in ("raw", "incidents", "duplicates", "noise", "match"):
        assert serial[key] == parallel[key]
    assert sorted(serial["detected_roots"]) == sorted(parallel["detected_roots"])


def test_real_member_code_is_wired_in_not_the_fallbacks():
    """Green tests are not enough: make sure we are really running Member 1's replay and Member 2's code."""
    from src.simulator.engine import engine_info, get_replay
    info = engine_info()
    assert info["replay"] == "member1", "adapter fell back to the stand-in replay (module/function name trap?)"
    assert callable(get_replay()[0]) and get_replay()[0].__module__ == "src.ingest.replay"
    assert info["pipeline"] == "member1", "adapter is still using the stand-in pipeline"


def test_real_pipeline_matches_serial_across_worker_counts():
    serial, _ = run(5, 1)
    for workers in (2, 4, 8):
        parallel, _ = run(5, workers)
        assert serial["detected_roots"] == parallel["detected_roots"]
        assert serial["incidents"] == parallel["incidents"]
        assert serial["raw"] == parallel["raw"]


def test_replay_accepts_infinite_speed_used_for_max():
    import math
    from src.ingest.replay import replay
    from src.simulator.runner import replay_speed
    assert replay_speed(0) == math.inf and replay_speed(50) == 50.0
    assert len(list(replay(__import__("src.simulator.scenario", fromlist=["x"]).load_scenario(2).alarms, math.inf))) == 90


def test_noise_threshold_blocks_weak_false_positives():
    """Dense severity-2 noise can score 0.50-0.56; the pipeline's 0.6 operating point must not call it a threat."""
    from src.stubs.pipeline import THREAT_THRESHOLD, _is_threat
    assert _is_threat({"is_threat": True, "p_threat": 0.55}, THREAT_THRESHOLD) is False
    assert _is_threat({"is_threat": True, "p_threat": 0.71}, THREAT_THRESHOLD) is True
    assert _is_threat({"is_threat": True}, THREAT_THRESHOLD) is True        # no p_threat: trust is_threat


def test_rejects_bad_settings():
    with pytest.raises(ValueError):
        run_scenario(1, 7, 1, lambda e: None)
    with pytest.raises(ValueError):
        run_scenario(1, 10, 3, lambda e: None)
