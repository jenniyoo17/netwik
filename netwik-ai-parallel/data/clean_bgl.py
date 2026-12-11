"""Convert Loghub BGL (Blue Gene/L supercomputer log) into the shared alarm schema.

IMPORTANT, say this in the report and the demo: BGL is SUPERCOMPUTER data, not
telecom data. It is used only to train and test the threat-vs-noise classifier
and for large-volume stress tests.

Raw line format (space separated, the message is the last field):
    <label> <unix_ts> <date> <node> <time> <node> <type> <component> <level> <message...>
label is "-" for a normal line; anything else is the alert category.

ASSUMPTIONS (documented as the plan requires, edit the dicts below to change them)
  * site_id   = node card, e.g. R02-M1-N0 (rack-midplane-nodecard)
  * region    = rack, e.g. R02
  * layer     = mapped from the BGL component (BGL has no telecom layers):
                HARDWARE, MONITOR -> power      (hardware / thermal / power monitoring)
                LINKCARD, SERV_NET, DISCOVERY -> transport  (links and networks)
                KERNEL, APP -> radio            (edge compute stand-in)
                MMCS, CMCS, BGLMASTER -> core   (control plane); unknown -> core
  * severity  = BGL level: INFO 1, WARNING 2, ERROR 3, SEVERE 4, FAILURE/FATAL 5
  * alarm_type = COMPONENT_LEVEL_<first words of the message with numbers removed>
  * label     = 1 if the BGL line is an alert, else 0 (kept in an extra CSV column)
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.common.schema import Alarm  # noqa: E402

COMPONENT_LAYER = {
    "HARDWARE": "power", "MONITOR": "power",
    "LINKCARD": "transport", "SERV_NET": "transport", "DISCOVERY": "transport",
    "KERNEL": "radio", "APP": "radio",
    "MMCS": "core", "CMCS": "core", "BGLMASTER": "core",
}
LEVEL_SEVERITY = {"INFO": 1, "WARNING": 2, "ERROR": 3, "SEVERE": 4, "FAILURE": 5, "FATAL": 5}
CSV_COLUMNS = ["ts", "site_id", "region", "layer", "alarm_type", "severity",
               "message", "synthetic", "label"]

_NUM = re.compile(r"0x[0-9a-fA-F]+|\d+")
_WORD = re.compile(r"[A-Za-z]+")


def _message_key(message: str, words: int = 4) -> str:
    cleaned = _NUM.sub(" ", message)
    toks = _WORD.findall(cleaned)[:words]
    return "_".join(t.upper() for t in toks)[:40] or "EMPTY"


def parse_bgl_line(line: str) -> Optional[Tuple[Alarm, int]]:
    """Return (Alarm, label) or None for a malformed line."""
    parts = line.rstrip("\n").split(None, 9)
    if len(parts) < 9:
        return None
    label_raw, ts_raw, _date, node = parts[0], parts[1], parts[2], parts[3]
    component, level = parts[7], parts[8]
    message = parts[9] if len(parts) > 9 else ""
    try:
        ts = float(ts_raw)
    except ValueError:
        return None
    segs = node.split(":")[0].split("-")
    site = "-".join(segs[:3]) if len(segs) >= 3 else node
    region = segs[0] if re.fullmatch(r"R\d+", segs[0]) else "UNKNOWN"
    layer = COMPONENT_LAYER.get(component, "core")
    sev = LEVEL_SEVERITY.get(level, 1)
    atype = f"{component}_{level}_{_message_key(message)}"
    alarm = Alarm(ts=ts, site_id=site, region=region, layer=layer, alarm_type=atype,
                  severity=sev, message=message[:200], synthetic=False)
    return alarm, 0 if label_raw == "-" else 1


def iter_bgl(path: Path, max_lines: Optional[int] = None,
             skip_lines: int = 0) -> Iterator[Tuple[Alarm, int]]:
    """Stream a raw BGL.log (the full file is ~700 MB, so never load it whole)."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh):
            if i < skip_lines:
                continue
            if max_lines is not None and i - skip_lines >= max_lines:
                break
            parsed = parse_bgl_line(line)
            if parsed is not None:
                yield parsed


def write_clean_csv(raw_path: Path, out_path: Path, max_lines: Optional[int] = None,
                    skip_lines: int = 0) -> Tuple[int, int]:
    """Write the cleaned schema CSV. Returns (rows_written, alert_rows)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows = alerts = 0
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_COLUMNS)
        for a, label in iter_bgl(raw_path, max_lines, skip_lines):
            w.writerow([a.ts, a.site_id, a.region, a.layer, a.alarm_type, a.severity,
                        a.message.replace("\n", " "), int(a.synthetic), label])
            rows += 1
            alerts += label
    return rows, alerts


def load_clean_csv(path: Path, max_rows: Optional[int] = None) -> Tuple[List[Alarm], np.ndarray]:
    """Read a cleaned CSV back into (alarms, labels), sorted by time."""
    import pandas as pd

    df = pd.read_csv(path, nrows=max_rows, keep_default_na=False,
                     dtype={"site_id": str, "region": str, "layer": str,
                            "alarm_type": str, "message": str})
    missing = set(CSV_COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"{path} is missing columns {sorted(missing)}")
    df = df.sort_values("ts", kind="stable")
    alarms = [Alarm(float(r.ts), r.site_id, r.region, r.layer, r.alarm_type,
                    int(r.severity), r.message, bool(int(r.synthetic)))
              for r in df.itertuples(index=False)]
    return alarms, df["label"].to_numpy(dtype=np.int8)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Clean raw BGL.log into the alarm schema CSV")
    ap.add_argument("raw", type=Path, help="path to BGL.log (or BGL_2k.log)")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "clean" / "bgl_clean.csv")
    ap.add_argument("--max-lines", type=int, default=None, help="only the first N lines")
    ap.add_argument("--skip-lines", type=int, default=0)
    args = ap.parse_args(argv)
    rows, alerts = write_clean_csv(args.raw, args.out, args.max_lines, args.skip_lines)
    pct = 100.0 * alerts / rows if rows else 0.0
    print(f"wrote {rows} rows to {args.out} ({alerts} alert rows = {pct:.2f}%)")


if __name__ == "__main__":
    main()
