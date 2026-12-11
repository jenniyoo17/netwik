"""Feature extraction for the threat-vs-noise classifier (Member 2).

Pure functions. Every feature is computed from the batch that is passed in, so
the same code runs in training and inside a worker process.

All time windows are TRAILING (they look backwards from each alarm), so a
feature never uses an alarm that happened later.
"""
from __future__ import annotations

from collections import Counter
from typing import Dict, List, Sequence, Tuple

import numpy as np

from src.common.schema import LAYER_INDEX, LAYERS, Alarm, ts_seconds

WINDOW_S = 60.0          # default trailing window, seconds
SINCE_CAP_S = 3600.0     # "no previous alarm of this kind" is reported as this value

FEATURE_NAMES: List[str] = [
    "severity",
    "type_freq",           # share of the batch that has this alarm_type
    "repeat_count",        # earlier alarms, same site + type, inside the window
    "repeat_rate",         # repeat_count per minute
    "burst_size",          # alarms of any kind inside the window
    "since_last_same_s",   # seconds since the previous same site + type alarm
    "sites_affected",      # distinct sites alarming inside the window
] + [f"layer_{name}" for name in LAYERS]

N_FEATURES = len(FEATURE_NAMES)


def extract_features(alarms: Sequence[Alarm], window_s: float = WINDOW_S) -> np.ndarray:
    """Return a float32 matrix (len(alarms), N_FEATURES), rows in INPUT order."""
    n = len(alarms)
    X = np.zeros((n, N_FEATURES), dtype=np.float32)
    if n == 0:
        return X

    ts = np.fromiter((ts_seconds(a.ts) for a in alarms), dtype=np.float64, count=n)
    order = np.argsort(ts, kind="stable")
    ts_sorted = ts[order]

    # --- burst size: alarms inside [ts - window, ts] (ties counted both ways)
    left = np.searchsorted(ts_sorted, ts_sorted - window_s, side="left")
    right = np.searchsorted(ts_sorted, ts_sorted, side="right")
    burst_sorted = (right - left).astype(np.float64)

    # --- sites affected: distinct sites in the same window (two moving pointers)
    sites_sorted = [alarms[j].site_id for j in order]
    counts: Counter = Counter()
    lo = hi = 0
    sites_aff_sorted = np.zeros(n, dtype=np.float64)
    for i in range(n):
        while hi < right[i]:
            counts[sites_sorted[hi]] += 1
            hi += 1
        while lo < left[i]:
            s = sites_sorted[lo]
            counts[s] -= 1
            if counts[s] == 0:
                del counts[s]
            lo += 1
        sites_aff_sorted[i] = len(counts)

    # --- repeat count and time since the last same (site, type) alarm
    groups: Dict[Tuple[str, str], List[int]] = {}
    for pos, j in enumerate(order):
        a = alarms[j]
        groups.setdefault((a.site_id, a.alarm_type), []).append(pos)
    repeat_sorted = np.zeros(n, dtype=np.float64)
    since_sorted = np.full(n, SINCE_CAP_S, dtype=np.float64)
    for positions in groups.values():
        pos_arr = np.asarray(positions)
        g = ts_sorted[pos_arr]
        first_in_window = np.searchsorted(g, g - window_s, side="left")
        repeat_sorted[pos_arr] = np.arange(len(g)) - first_in_window
        if len(g) > 1:
            since_sorted[pos_arr[1:]] = np.minimum(np.diff(g), SINCE_CAP_S)

    # --- type frequency
    type_counts = Counter(a.alarm_type for a in alarms)

    # --- write back in INPUT order
    for pos, j in enumerate(order):
        a = alarms[j]
        X[j, 0] = float(a.severity)
        X[j, 1] = type_counts[a.alarm_type] / n
        X[j, 2] = repeat_sorted[pos]
        X[j, 3] = repeat_sorted[pos] * 60.0 / window_s
        X[j, 4] = burst_sorted[pos]
        X[j, 5] = since_sorted[pos]
        X[j, 6] = sites_aff_sorted[pos]
        idx = LAYER_INDEX.get(str(a.layer).lower())
        if idx is not None:          # unknown layer -> all zeros, never an error
            X[j, 7 + idx] = 1.0
    return X
