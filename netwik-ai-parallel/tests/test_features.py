import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from src.common.schema import Alarm
from src.ml.features import FEATURE_NAMES, extract_features


def A(ts, site="S1", t="LOS", sev=4):
    return Alarm(ts=ts, site_id=site, region="R", layer="transport", alarm_type=t, severity=sev)


def test_shape_and_order():
    X = extract_features([A(0), A(1, "S2"), A(2)], 60)
    assert X.shape == (3, len(FEATURE_NAMES)) and np.isfinite(X).all()
    assert X[0, 0] == 4


def test_repeat_and_sites():
    X = extract_features([A(0), A(1, "S2"), A(2)], 60)
    i = FEATURE_NAMES.index("repeat_count")
    assert X[2, i] >= X[0, i]
    assert X[2, FEATURE_NAMES.index("sites_affected")] == 2


def test_empty():
    assert extract_features([], 60).shape == (0, len(FEATURE_NAMES))
