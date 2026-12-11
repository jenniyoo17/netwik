"""Classifier metrics (Member 2): precision, recall, F1, plus a markdown table."""
from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                             precision_score, recall_score, roc_auc_score)


def score_classifier(y_true: np.ndarray, p_threat: np.ndarray, threshold: float = 0.5) -> Dict[str, Any]:
    """Metrics for the positive class (1 = real threat). Safe on one-class data."""
    y_true = np.asarray(y_true).astype(int)
    y_pred = (np.asarray(p_threat) >= threshold).astype(int)
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    out = {
        "n": int(len(y_true)),
        "threat_share": round(float(y_true.mean()), 4) if len(y_true) else 0.0,
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "confusion_matrix": {"tn": int(cm[0, 0]), "fp": int(cm[0, 1]),
                             "fn": int(cm[1, 0]), "tp": int(cm[1, 1])},
    }
    out["roc_auc"] = (round(float(roc_auc_score(y_true, p_threat)), 4)
                      if len(np.unique(y_true)) == 2 else None)
    return out


def markdown_table(results: List[Dict[str, Any]]) -> str:
    """results: [{"dataset": str, "model": str, **score_classifier(...)}]"""
    head = "| Dataset | Model | N | Threat share | Precision | Recall | F1 | ROC-AUC |\n"
    head += "|---|---|---|---|---|---|---|---|\n"
    rows = []
    for r in results:
        auc = "n/a" if r["roc_auc"] is None else f"{r['roc_auc']:.3f}"
        rows.append(f"| {r['dataset']} | {r['model']} | {r['n']} | {r['threat_share']:.3f} | "
                    f"{r['precision']:.3f} | {r['recall']:.3f} | {r['f1']:.3f} | {auc} |")
    return head + "\n".join(rows) + "\n"
