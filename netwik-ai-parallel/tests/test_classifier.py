import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common.schema import Alarm
from src.ml.classifier import RuleBaseline, classify, reset_classifier
from src.ml.synthetic import make_training_set


def test_classify_contract():
    reset_classifier()
    batch = [Alarm(ts=1.0, site_id="S", region="R", layer="radio", alarm_type="CELL_OUTAGE", severity=4)]
    out = classify(batch)
    assert len(out) == 1 and {"alarm", "is_threat", "confidence"} <= set(out[0])
    assert 0.0 <= out[0]["confidence"] <= 1.0 and out[0]["alarm"] is batch[0]


def test_empty_batch():
    assert classify([]) == []


def test_pure_no_mutation():
    b = [Alarm(ts=1.0, site_id="S", region="R", layer="radio", alarm_type="DOOR_OPEN", severity=1)]
    assert classify(b) == classify(b)


def test_synthetic_shapes():
    X, y, _ = make_training_set(3, 1, 60)
    assert len(X) == len(y) and set(y) <= {0, 1}
    assert RuleBaseline().p_threat(X).shape == (len(y),)
