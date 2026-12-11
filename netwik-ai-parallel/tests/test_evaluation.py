from itertools import islice

from src.evaluation.holdout import get_holdout_spec, list_holdout_datasets
from src.evaluation.holdout import iter_labeled_alarms
from src.simulator.scenario import generate, generate_labeled_alarms, load_config


def test_holdout_catalog_has_ten_unseen_datasets_per_scenario():
    datasets = list_holdout_datasets()
    assert len(datasets) == 50
    assert all(row["alarm_count"] >= 1_000_000 and not row["tested"] for row in datasets)
    assert [sum(row["scenario_id"] == sid for row in datasets) for sid in range(1, 6)] == [10] * 5


def test_labeled_scenario_generation_preserves_seeded_alarm_data():
    config = load_config(3)
    expected = generate(config)
    labeled = generate_labeled_alarms(config)
    assert [alarm for alarm, _ in labeled] == expected.alarms
    assert all(is_threat for _, is_threat in labeled)


def test_small_holdout_stream_is_sorted_deterministic_and_labeled():
    spec = get_holdout_spec("S3-D01")
    first = list(iter_labeled_alarms(spec, alarm_count=100))
    second = list(iter_labeled_alarms(spec, alarm_count=100))
    assert len(first) == 100
    assert first == second
    assert [alarm.ts for alarm, _ in first] == sorted(alarm.ts for alarm, _ in first)
    assert sum(is_threat for _, is_threat in first) == 50
    assert all(alarm.synthetic for alarm, _ in first)


def test_stream_does_not_materialize_requested_alarm_count():
    spec = get_holdout_spec("S4-D01")
    alarms = islice(iter_labeled_alarms(spec), 10)
    assert len(list(alarms)) == 10
