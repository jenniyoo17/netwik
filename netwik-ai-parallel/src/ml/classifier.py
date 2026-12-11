"""Threat-vs-noise classifier with a confidence score (Member 2).

Public contract (agreed in the team plan):

    classify(batch: list[Alarm]) -> list[{"alarm", "is_threat", "confidence"}]

Worker-process safety:
  * classify() is a pure function of its argument plus a model that is loaded
    ONCE per process (lazy singleton, or eagerly through init_worker()).
  * No shared mutable state between processes. The model is read-only.
  * The forest is forced to n_jobs=1 so a pool of workers never nests
    parallelism inside parallelism.

Member 1: pass `init_worker` as the `initializer=` of ProcessPoolExecutor to
load the model and the graph once per worker instead of at the first call.
"""
from __future__ import annotations

import os
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier

from src.common.schema import Alarm
from src.ml.features import FEATURE_NAMES, WINDOW_S, extract_features

MODEL_ENV = "NETWIK_MODEL_PATH"
REQUIRE_ENV = "NETWIK_REQUIRE_MODEL"     # set to 1 to fail instead of using the rule fallback
DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "threat_classifier.joblib"


def new_estimator(seed: int = 42, n_estimators: int = 80) -> RandomForestClassifier:
    """The model type used for training (small enough to commit to GitHub)."""
    return RandomForestClassifier(
        n_estimators=n_estimators, max_depth=12, min_samples_leaf=5,
        class_weight="balanced", n_jobs=1, random_state=seed,
    )


class ThreatClassifier:
    """Wraps a fitted scikit-learn model together with its feature settings."""

    kind = "random_forest"

    def __init__(self, estimator, window_s: float = WINDOW_S, threshold: float = 0.5,
                 meta: Optional[Dict[str, Any]] = None):
        self.estimator = estimator
        self.window_s = float(window_s)
        self.threshold = float(threshold)
        self.meta = dict(meta or {})
        if hasattr(self.estimator, "n_jobs"):
            self.estimator.set_params(n_jobs=1)
        classes = list(self.estimator.classes_)
        self._pos = classes.index(1) if 1 in classes else None

    def p_threat(self, X: np.ndarray) -> np.ndarray:
        if len(X) == 0:
            return np.zeros(0)
        if self._pos is None:                       # model only ever saw noise
            return np.zeros(len(X))
        return self.estimator.predict_proba(X)[:, self._pos]

    def predict_batch(self, alarms: Sequence[Alarm]) -> List[Dict[str, Any]]:
        X = extract_features(alarms, self.window_s)
        return _package(alarms, self.p_threat(X), self.threshold)

    def save(self, path: os.PathLike) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        joblib.dump({"estimator": self.estimator, "window_s": self.window_s,
                     "threshold": self.threshold, "meta": self.meta,
                     "feature_names": FEATURE_NAMES}, path, compress=3)

    @classmethod
    def load(cls, path: os.PathLike) -> "ThreatClassifier":
        blob = joblib.load(path)
        if blob.get("feature_names") != FEATURE_NAMES:
            raise ValueError("model was trained with different features; retrain with src/ml/train.py")
        return cls(blob["estimator"], blob["window_s"], blob["threshold"], blob.get("meta"))


class RuleBaseline:
    """Transparent fallback and comparison baseline (no training needed)."""

    kind = "rule_baseline"
    window_s = WINDOW_S
    meta: Dict[str, Any] = {"note": "rule baseline, not a trained model"}

    def p_threat(self, X: np.ndarray) -> np.ndarray:
        if len(X) == 0:
            return np.zeros(0)
        sev, repeat, burst, sites = X[:, 0], X[:, 2], X[:, 4], X[:, 6]
        score = 0.15 + 0.14 * (sev - 1)                    # 0.15 .. 0.71 from severity
        score += 0.20 * ((burst >= 10) & (sites >= 5) & (sev >= 3))   # storm member
        score -= 0.30 * (repeat >= 4)                        # flapping / duplicates
        return np.clip(score, 0.02, 0.98)

    def predict_batch(self, alarms: Sequence[Alarm]) -> List[Dict[str, Any]]:
        return _package(alarms, self.p_threat(extract_features(alarms, self.window_s)), 0.5)


def _package(alarms: Sequence[Alarm], p: np.ndarray, threshold: float) -> List[Dict[str, Any]]:
    out = []
    for alarm, pt in zip(alarms, p):
        pt = float(pt)
        out.append({"alarm": alarm, "is_threat": pt >= threshold,
                    "confidence": round(max(pt, 1.0 - pt), 4), "p_threat": round(pt, 4)})
    return out


# ---------------------------------------------------------------- per-process singleton
_CLF = None


def get_classifier():
    """Load the model once per process. Falls back to the rule baseline (with a
    warning) if no trained model file exists, unless NETWIK_REQUIRE_MODEL=1."""
    global _CLF
    if _CLF is not None:
        return _CLF
    path = Path(os.environ.get(MODEL_ENV, DEFAULT_MODEL_PATH))
    try:
        _CLF = ThreatClassifier.load(path)
    except Exception as exc:                          # missing / incompatible file
        if os.environ.get(REQUIRE_ENV) == "1":
            raise
        warnings.warn(f"Could not load model {path} ({exc}); using the rule baseline. "
                      f"Run: python -m src.ml.train", RuntimeWarning)
        _CLF = RuleBaseline()
    return _CLF


def reset_classifier() -> None:
    global _CLF
    _CLF = None


def classify(batch: List[Alarm]) -> List[Dict[str, Any]]:
    """Team contract. Returns one dict per input alarm, in input order."""
    if not batch:
        return []
    batch = [a if isinstance(a, Alarm) else Alarm.from_dict(a) for a in batch]   # accept JSON dicts too
    return get_classifier().predict_batch(batch)


def init_worker() -> None:
    """Pool initializer: load the model and the topology once in each worker."""
    get_classifier()
    from src.rca.graph import get_graph
    get_graph()
