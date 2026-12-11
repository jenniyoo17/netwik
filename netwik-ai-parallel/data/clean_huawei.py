"""Convert Huawei gCastle alarm data to the shared alarm schema (Member 2).

    python data/clean_huawei.py --alarm alarm.csv [--topology topology.npy] \
        --dataset wireless --out data/clean/huawei_clean.csv

LAYER-MAPPING ASSUMPTION: the dataset has no layer column. We infer it from the
dataset name (wireless -> radio, microwave -> transport, default core) and
document that here. site_id = DEV-<device_id>, alarm_type = ALARM_<alarm_id>,
severity defaults to 2 (not provided). Timestamps are used as given.
Column names are auto-detected; an error lists the columns found.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.common.schema import Alarm  # noqa: E402

DATASET_LAYER = {"wireless": "radio", "microwave": "transport"}
ALIASES = {
    "alarm_id": ["alarm_id", "alarmid", "alarm", "alarm_type"],
    "device_id": ["device_id", "deviceid", "device", "ne_id", "node"],
    "start": ["start_timestamp", "start_time", "starttime", "timestamp", "ts"],
}


def _find(cols: List[str], key: str) -> str:
    low = {c.strip().lower(): c for c in cols}
    for a in ALIASES[key]:
        if a in low:
            return low[a]
    raise ValueError(f"cannot find a '{key}' column; columns found: {cols}")


def load_huawei_alarms(path: Path, dataset: str = "wireless", max_rows=None) -> List[Alarm]:
    layer = DATASET_LAYER.get(dataset.lower(), "core")
    out: List[Alarm] = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        cols = rd.fieldnames or []
        ca, cd, cs = _find(cols, "alarm_id"), _find(cols, "device_id"), _find(cols, "start")
        for i, row in enumerate(rd):
            if max_rows and i >= max_rows:
                break
            try:
                ts = float(row[cs])
            except (TypeError, ValueError):
                continue
            dev = str(row[cd]).strip()
            out.append(Alarm(ts=ts, site_id=f"DEV-{dev}", region="REG-0", layer=layer,
                             alarm_type=f"ALARM_{str(row[ca]).strip()}", severity=2,
                             message="huawei gcastle alarm", synthetic=False))
    out.sort(key=lambda a: a.ts)
    return out


def load_huawei_topology(path: Path):
    import numpy as np
    from src.rca.graph import graph_from_adjacency
    return graph_from_adjacency(np.load(path), prefix="DEV-", layer="radio")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alarm", type=Path, required=True)
    ap.add_argument("--dataset", default="wireless")
    ap.add_argument("--out", type=Path, default=Path("data/clean/huawei_clean.csv"))
    args = ap.parse_args(argv)
    alarms = load_huawei_alarms(args.alarm, args.dataset)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts", "site_id", "region", "layer", "alarm_type", "severity", "message", "synthetic"])
        for a in alarms:
            w.writerow([a.ts, a.site_id, a.region, a.layer, a.alarm_type, a.severity, a.message, int(a.synthetic)])
    print(f"wrote {len(alarms)} alarms to {args.out}")


if __name__ == "__main__":
    main()
