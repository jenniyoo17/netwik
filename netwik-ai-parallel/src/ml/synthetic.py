"""Synthetic labelled alarms for classifier training (Member 2).

Purpose: the plan says to train "on BGL labels and on injected data". This
module is the injected-data part. It is NOT the demo scenario injector (that is
Member 3's src/simulator). Every alarm here has synthetic=True.

Labels come from the generating process (storm member / isolated critical =
threat; flapping / duplicate / background chatter = noise). A small share of
labels is flipped on purpose so the metrics are not trivially perfect.
Metrics measured on this data describe the generator, not a real network.
"""
from __future__ import annotations

from typing import List, Tuple

import numpy as np

from src.common.schema import Alarm
from src.ml.features import WINDOW_S, extract_features

THREAT_TYPES = {
    "LINK_DOWN": "transport", "LOS": "transport", "BGP_SESSION_DOWN": "core",
    "AC_MAINS_FAIL": "power", "RECTIFIER_FAIL": "power",
    "CELL_OUTAGE": "radio", "S1_SETUP_FAIL": "radio", "RRU_UNREACHABLE": "radio",
    "SYNC_LOSS": "radio", "HEARTBEAT_LOST": "core", "CONFIG_MISMATCH": "core",
}
NOISE_TYPES = {
    "TEMP_HIGH_WARN": "power", "FAN_SPEED_WARN": "power", "BATTERY_LOW_INFO": "power",
    "CRC_ERRORS_MINOR": "transport", "LINK_UTIL_HIGH": "transport",
    "DOOR_OPEN": "radio", "CLOCK_DRIFT_MINOR": "radio", "CONFIG_SAVED_INFO": "core",
}
REGIONS = ["BLR", "HYD", "CHN", "PNE"]


def _site(rng: np.random.Generator, n_sites: int) -> Tuple[str, str]:
    region = REGIONS[int(rng.integers(len(REGIONS)))]
    return f"{region}-S{int(rng.integers(n_sites)):03d}", region


def make_batch(rng: np.random.Generator, n_sites: int = 120, span_s: float = 900.0,
               label_noise: float = 0.03) -> Tuple[List[Alarm], np.ndarray]:
    """One batch (about 10-20 minutes of alarms) and its labels (1 = threat)."""
    rows: List[Tuple[Alarm, int]] = []

    def add(ts, site, region, atype, layer, sev, label, msg):
        rows.append((Alarm(float(ts), str(site), str(region), str(layer), str(atype),
                           int(sev), str(msg), True), int(label)))

    # 1. background chatter: sparse, low severity, mostly noise
    for _ in range(int(rng.integers(80, 260))):
        site, reg = _site(rng, n_sites)
        t = rng.choice(list(NOISE_TYPES))
        add(rng.uniform(0, span_s), site, reg, t, NOISE_TYPES[t], rng.integers(1, 3), 0, "background")

    # 2. flapping: the same site + type repeating every few seconds -> noise
    for _ in range(int(rng.integers(2, 8))):
        site, reg = _site(rng, n_sites)
        pool = {**NOISE_TYPES, **{k: v for k, v in THREAT_TYPES.items() if rng.random() < 0.3}}
        t = rng.choice(list(pool))
        t0, period = rng.uniform(0, span_s * 0.6), rng.uniform(2, 12)
        for k in range(int(rng.integers(12, 50))):
            add(t0 + k * period + rng.normal(0, 0.3), site, reg, t, pool[t], rng.integers(1, 4), 0, "flap")

    # 3. duplicates: same alarm repeated within about a second -> noise
    for _ in range(int(rng.integers(3, 10))):
        site, reg = _site(rng, n_sites)
        t = rng.choice(list(NOISE_TYPES) + ["LINK_DOWN", "CELL_OUTAGE"])
        layer = {**NOISE_TYPES, **THREAT_TYPES}[t]
        t0 = rng.uniform(0, span_s)
        for k in range(int(rng.integers(3, 9))):
            add(t0 + rng.uniform(0, 1.0), site, reg, t, layer, rng.integers(1, 3), 0, "duplicate")

    # 4. fault storms: many sites alarm together with high severity -> threat
    for _ in range(int(rng.integers(1, 4))):
        t0 = rng.uniform(0, span_s * 0.7)
        for _ in range(int(rng.integers(6, 70))):
            site, reg = _site(rng, n_sites)
            t = rng.choice(list(THREAT_TYPES))
            add(t0 + rng.exponential(4.0), site, reg, t, THREAT_TYPES[t], rng.integers(3, 6), 1, "storm")
        for _ in range(int(rng.integers(0, 6))):      # minor symptoms inside a storm
            site, reg = _site(rng, n_sites)
            t = rng.choice(list(NOISE_TYPES))
            add(t0 + rng.exponential(6.0), site, reg, t, NOISE_TYPES[t], rng.integers(2, 4), 1, "storm-minor")

    # 5. isolated critical alarms -> threat (a single real failure matters)
    for _ in range(int(rng.integers(2, 10))):
        site, reg = _site(rng, n_sites)
        t = rng.choice(list(THREAT_TYPES))
        add(rng.uniform(0, span_s), site, reg, t, THREAT_TYPES[t], rng.integers(4, 6), 1, "isolated")

    rows.sort(key=lambda r: r[0].ts)
    alarms = [r[0] for r in rows]
    y = np.array([r[1] for r in rows], dtype=np.int8)
    flip = rng.random(len(y)) < label_noise
    y[flip] = 1 - y[flip]
    return alarms, y


def make_training_set(n_batches: int = 120, seed: int = 0, window_s: float = WINDOW_S):
    """Return (X, y, batches) where X stacks per-batch features."""
    rng = np.random.default_rng(seed)
    Xs, ys, batches = [], [], []
    for _ in range(n_batches):
        alarms, y = make_batch(rng)
        Xs.append(extract_features(alarms, window_s))
        ys.append(y)
        batches.append(alarms)
    return np.vstack(Xs), np.concatenate(ys), batches
