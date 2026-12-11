"""Train the threat-vs-noise classifier (Member 2).

    python -m src.ml.train                                  # synthetic data only
    python -m src.ml.train --bgl data/clean/bgl_clean.csv   # BGL + synthetic

The BGL file may be the cleaned CSV (from data/clean_bgl.py) or a raw BGL.log.
BGL is split IN TIME ORDER (first 80% of batches train, last 20% test) so the
test set is never earlier than the training set. Synthetic data uses a separate
random seed for its test set.

Outputs: models/threat_classifier.joblib, models/metrics.json, models/METRICS.md
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import sklearn

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.common.schema import Alarm  # noqa: E402
from src.ml.classifier import DEFAULT_MODEL_PATH, RuleBaseline, ThreatClassifier, new_estimator  # noqa: E402
from src.ml.features import WINDOW_S, extract_features  # noqa: E402
from src.ml.metrics import markdown_table, score_classifier  # noqa: E402
from src.ml.synthetic import make_training_set  # noqa: E402


def load_bgl(path: Path, max_rows: Optional[int]) -> Tuple[List[Alarm], np.ndarray]:
    from data.clean_bgl import iter_bgl, load_clean_csv
    if path.suffix.lower() == ".csv":
        return load_clean_csv(path, max_rows)
    pairs = list(iter_bgl(path, max_lines=max_rows))
    return [p[0] for p in pairs], np.array([p[1] for p in pairs], dtype=np.int8)


def bgl_matrices(alarms: List[Alarm], labels: np.ndarray, batch_size: int, window_s: float):
    """Cut the time-ordered stream into batches (like worker batches); return
    (X_train, y_train, X_test, y_test) with a chronological 80/20 split."""
    n_batches = max(1, len(alarms) // batch_size)
    Xs, ys = [], []
    for b in range(n_batches):
        lo, hi = b * batch_size, (b + 1) * batch_size if b < n_batches - 1 else len(alarms)
        Xs.append(extract_features(alarms[lo:hi], window_s))
        ys.append(labels[lo:hi])
    cut = max(1, int(round(0.8 * n_batches))) if n_batches > 1 else 1
    if n_batches == 1:                      # too small to split by batch: split rows
        X, y = Xs[0], ys[0]
        k = int(0.8 * len(y))
        return X[:k], y[:k], X[k:], y[k:]
    return (np.vstack(Xs[:cut]), np.concatenate(ys[:cut]),
            np.vstack(Xs[cut:]), np.concatenate(ys[cut:]))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bgl", type=Path, help="cleaned BGL CSV or raw BGL.log")
    ap.add_argument("--bgl-max-rows", type=int, default=400_000)
    ap.add_argument("--bgl-batch-size", type=int, default=2000)
    ap.add_argument("--synthetic-batches", type=int, default=150)
    ap.add_argument("--max-train-rows", type=int, default=250_000)
    ap.add_argument("--window-s", type=float, default=WINDOW_S)
    ap.add_argument("--trees", type=int, default=80)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=DEFAULT_MODEL_PATH)
    args = ap.parse_args(argv)
    t0 = time.time()

    Xtr_parts, ytr_parts, tests, used = [], [], [], []

    Xs, ys, _ = make_training_set(args.synthetic_batches, args.seed, args.window_s)
    k = int(0.8 * len(ys))                     # synthetic: first 80% of batches' rows
    Xtr_parts.append(Xs[:k]); ytr_parts.append(ys[:k])
    Xt_syn, yt_syn, _ = make_training_set(40, args.seed + 1000, args.window_s)
    tests.append(("synthetic (injected)", Xt_syn, yt_syn))
    used.append(f"synthetic x{args.synthetic_batches} batches")

    if args.bgl:
        alarms, labels = load_bgl(args.bgl, args.bgl_max_rows)
        if len(alarms) < 50:
            sys.exit(f"BGL file gave only {len(alarms)} rows; check the path and format.")
        Xa, ya, Xb, yb = bgl_matrices(alarms, labels, args.bgl_batch_size, args.window_s)
        Xtr_parts.append(Xa); ytr_parts.append(ya)
        tests.append(("BGL (later 20% of time)", Xb, yb))
        used.append(f"BGL {len(alarms)} rows")

    X, y = np.vstack(Xtr_parts), np.concatenate(ytr_parts)
    rng = np.random.default_rng(args.seed)
    if len(y) > args.max_train_rows:
        keep = rng.choice(len(y), args.max_train_rows, replace=False)
        X, y = X[keep], y[keep]
    if len(np.unique(y)) < 2:
        sys.exit("training labels contain a single class; cannot train")

    est = new_estimator(args.seed, args.trees).fit(X, y)
    model = ThreatClassifier(est, args.window_s, 0.5, meta={
        "trained_on": used, "train_rows": int(len(y)), "seed": args.seed,
        "sklearn": sklearn.__version__, "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": "Synthetic metrics describe the generator; BGL is supercomputer data, not telecom.",
    })

    baseline = RuleBaseline()
    results = []
    for name, Xt, yt in tests:
        results.append({"dataset": name, "model": "random forest", **score_classifier(yt, model.p_threat(Xt))})
        results.append({"dataset": name, "model": "rule baseline", **score_classifier(yt, baseline.p_threat(Xt))})

    model.save(args.out)
    mdir = args.out.parent
    (mdir / "metrics.json").write_text(json.dumps({"meta": model.meta, "results": results}, indent=2))
    (mdir / "METRICS.md").write_text(
        "# Classifier metrics (Member 2)\n\n" + markdown_table(results) +
        "\nPositive class = real threat. Synthetic rows describe the self-written generator. "
        "BGL rows are supercomputer logs, not telecom alarms. Report only what is measured here.\n")
    print(markdown_table(results))
    print(f"saved {args.out} ({args.out.stat().st_size/1024:.0f} KB) in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
