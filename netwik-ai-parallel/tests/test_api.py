import time

import pytest
from fastapi.testclient import TestClient

from src.api import main


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "FEEDBACK_LOG", tmp_path / "feedback.jsonl")
    monkeypatch.setattr(main, "EVALUATION_LOG", tmp_path / "holdout_evaluations.jsonl")
    monkeypatch.setattr(main, "RESULTS", tmp_path)
    with TestClient(main.app) as c:
        yield c


def wait_idle(client, timeout=60):
    end = time.time() + timeout
    while client.get("/api/state").json()["running"]:
        assert time.time() < end, "run did not finish"
        time.sleep(0.05)


def test_pages_and_static(client):
    assert client.get("/").status_code == 200
    assert client.get("/benchmark").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/vendor/chart.umd.js").status_code == 200


def test_scenarios_listed(client):
    assert [s["id"] for s in client.get("/api/scenarios").json()] == [1, 2, 3, 4, 5]


def test_run_streams_events_over_websocket(client):
    with client.websocket_connect("/ws") as ws:
        assert client.post("/api/run", json={"scenario_id": 1, "speed": 0, "workers": 1}).status_code == 200
        types = []
        while True:
            ev = ws.receive_json()
            types.append(ev["type"])
            if ev["type"] == "scenario_done":
                break
    assert {"scenario_started", "raw_count", "incident_card", "latency_ms", "incident_count"} <= set(types)
    assert ev["match"] is True


def test_late_websocket_client_gets_history(client):
    client.post("/api/run", json={"scenario_id": 3, "speed": 0, "workers": 1})
    wait_idle(client)
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "scenario_started"


def test_second_run_is_rejected_while_running(client):
    assert client.post("/api/run", json={"scenario_id": 4, "speed": 1, "workers": 1}).status_code == 200
    assert client.post("/api/run", json={"scenario_id": 1, "speed": 0, "workers": 1}).status_code == 409
    client.post("/api/stop")
    wait_idle(client)


def test_validation(client):
    assert client.post("/api/run", json={"scenario_id": 1, "speed": 7, "workers": 1}).status_code == 422
    assert client.post("/api/run", json={"scenario_id": 1, "speed": 10, "workers": 3}).status_code == 422
    assert client.post("/api/run", json={"scenario_id": 99}).status_code == 404
    assert client.put("/api/speed", json={"speed": 50}).json()["speed"] == 50
    assert client.put("/api/workers", json={"workers": 8}).json()["workers"] == 8
    assert client.put("/api/workers", json={"workers": 5}).status_code == 422


def test_feedback_is_logged_only(client):
    r = client.post("/api/feedback", json={"incident_id": "INC-001", "verdict": "accept", "scenario_id": 1})
    assert r.json() == {"logged": True, "advisory_only": True}
    client.post("/api/feedback", json={"incident_id": "INC-002", "verdict": "reject"})
    assert client.post("/api/feedback", json={"incident_id": "x", "verdict": "maybe"}).status_code == 422
    s = client.get("/api/feedback").json()
    assert (s["total"], s["accept"], s["reject"]) == (2, 1, 1)


def test_benchmarks_derive_speedup_and_efficiency(client, tmp_path):
    (tmp_path / "benchmark.csv").write_text(
        "scenario,input_size,workers,runtime_s,throughput_aps,latency_ms_p50,latency_ms_p95\n"
        "5,1000,1,10,100,5,9\n5,1000,4,4,250,3,6\n")
    rows = client.get("/api/benchmarks").json()["member1"]
    assert rows[1]["speedup"] == 2.5 and rows[1]["efficiency"] == 0.625


def test_benchmarks_empty_without_files(client):
    d = client.get("/api/benchmarks").json()
    assert d["member1"] == [] and d["quick"] == [] and "cpu_count" in d


def test_holdout_catalog_lists_fifty_unseen_synthetic_datasets(client):
    response = client.get("/api/evaluations")
    assert response.status_code == 200
    data = response.json()
    assert len(data["datasets"]) == 50
    assert all(row["status"] == "unseen" and row["alarm_count"] == 1_000_000 for row in data["datasets"])
    assert data["real_data_available"] is False


def test_holdout_evaluation_records_dataset_and_prevents_reuse(client, monkeypatch):
    original_state = main.evaluation_state.copy()

    def fake_evaluation(dataset_id, workers, progress):
        progress({"phase": "serial", "workers": 1, "raw": 1_000_000, "target": 1_000_000})
        return {
            "dataset_id": dataset_id, "scenario_id": 1, "scenario_name": "Fiber cut storm",
            "source": "synthetic_holdout", "alarm_count": 1_000_000,
            "selected_workers": workers, "root_cause_exact_match": True,
        }

    monkeypatch.setattr(main, "run_holdout_evaluation", fake_evaluation)
    try:
        started = client.post("/api/evaluations/run", json={"dataset_id": "S1-D01", "workers": 2})
        assert started.status_code == 200 and started.json()["serial_baseline"] is True
        deadline = time.time() + 2
        while client.get("/api/evaluations").json()["status"]["running"]:
            assert time.time() < deadline
            time.sleep(0.01)
        data = client.get("/api/evaluations").json()
        dataset = next(row for row in data["datasets"] if row["dataset_id"] == "S1-D01")
        assert dataset["status"] == "complete"
        assert client.post("/api/evaluations/run", json={"dataset_id": "S1-D01", "workers": 2}).status_code == 409
    finally:
        main.evaluation_state.update(original_state)
