"""Generate Member 1 benchmark rows for serial vs parallel scenario runs."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.simulator.runner import run_scenario

OUTPUT = ROOT / "benchmarks" / "results" / "benchmark.csv"
COLUMNS = [
    "scenario", "input_size", "workers", "runtime_s", "throughput_aps",
    "latency_ms_p50", "latency_ms_p95", "speedup", "efficiency",
]


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))]


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for scale in (0.25, 0.5, 1.0):
        for workers in (1, 2, 4, 8):
            from src.simulator.scenario import load_scenario

            scenario = load_scenario(5, scale)
            summary = run_scenario(scenario, 0, workers, lambda event: None)
            runtime = summary["runtime_s"]
            rows.append({
                "scenario": 5,
                "input_size": summary["raw"],
                "workers": workers,
                "runtime_s": runtime,
                "throughput_aps": summary["throughput_aps"],
                "latency_ms_p50": summary["latency_ms_p50"] or "",
                "latency_ms_p95": summary["latency_ms_p95"] or "",
                "speedup": "",
                "efficiency": "",
            })

    by_input = {}
    for row in rows:
        by_input.setdefault(row["input_size"], {})[row["workers"]] = row
    for row in rows:
        serial = by_input[row["input_size"]].get(1)
        if serial:
            speedup = round(serial["runtime_s"] / row["runtime_s"], 3) if row["runtime_s"] else 0.0
            row["speedup"] = speedup
            row["efficiency"] = round(speedup / row["workers"], 3)

    with OUTPUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} benchmark rows to {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
