"""Replay producer: turns a recorded alarm dataset into a live stream.

    replay(source, speed) -> iterator of Alarm

The gaps between alarms follow the dataset's own timestamps divided by `speed`
(1x = original timing, 100x = 100 times faster). `speed=math.inf` disables
pacing, which is what the benchmarks use.

Pacing is deadline-based: each alarm has an absolute due time, so rounding in
sleep() never accumulates, and a slow consumer simply catches up afterwards.
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import time
from typing import Callable, Iterable, Iterator, Mapping, Union

from src.common.schema import Alarm

REQUIRED_COLUMNS = ("ts", "site_id", "region", "layer", "alarm_type", "severity")

Source = Union[str, "os.PathLike[str]", Iterable[Union[Alarm, Mapping]]]


def load_csv(path: Union[str, "os.PathLike[str]"]) -> list[Alarm]:
    """Read a CSV in the shared schema. Errors name the file and line."""
    alarms: list[Alarm] = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: missing column(s): {', '.join(missing)}")
        for row in reader:
            try:
                alarms.append(Alarm.from_dict(row))
            except ValueError as exc:
                raise ValueError(f"{path}:{reader.line_num}: {exc}") from None
    return alarms


def _check_speed(speed: float) -> float:
    if isinstance(speed, bool) or not isinstance(speed, (int, float)):
        raise ValueError(f"speed must be a number, got {speed!r}")
    if math.isnan(speed) or speed <= 0:
        raise ValueError(f"speed must be > 0, got {speed!r}")
    return float(speed)


def _open_source(source: Source) -> Iterator[Alarm]:
    if isinstance(source, (str, os.PathLike)):
        yield from load_csv(source)
        return
    for item in source:
        yield item if isinstance(item, Alarm) else Alarm.from_dict(item)


def _pace(
    alarms: Iterable[Alarm],
    speed: float,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> Iterator[Alarm]:
    first_ts = prev_ts = start = None
    for alarm in alarms:
        if first_ts is None:
            first_ts = prev_ts = alarm.ts
            start = clock()          # the stream's clock starts at the first alarm
        else:
            if alarm.ts < prev_ts:
                raise ValueError(
                    "source is not sorted by ts "
                    f"({alarm.ts} after {prev_ts}); drop presorted=True"
                )
            prev_ts = alarm.ts
            if speed != math.inf:
                delay = start + (alarm.ts - first_ts) / speed - clock()
                if delay > 0:
                    sleep(delay)
        yield alarm


def replay(
    source: Source,
    speed: float = 1.0,
    *,
    presorted: bool = False,
    clock: Callable[[], float] = time.perf_counter,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[Alarm]:
    """Yield alarms from `source` at original timing divided by `speed`.

    source     CSV path, or any iterable of Alarm / dicts in the shared schema.
    speed      > 0; 1 = real time, 100 = 100x faster, math.inf = no waiting.
    presorted  True streams lazily (for huge files) and raises if the data is
               out of order; False (default) sorts by ts first.
    clock/sleep  injectable for tests.

    Arguments are validated immediately, not on the first next().
    """
    speed = _check_speed(speed)
    alarms: Iterable[Alarm] = _open_source(source)
    if not presorted:
        alarms = sorted(alarms, key=lambda a: a.ts)   # stable: ties keep file order
    return _pace(alarms, speed, clock, sleep)


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay an alarm CSV as a live stream.")
    parser.add_argument("csv_path")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--limit", type=int, default=0, help="stop after N alarms (0 = all)")
    args = parser.parse_args()

    t0 = time.perf_counter()
    count = 0
    for alarm in replay(args.csv_path, args.speed):
        count += 1
        print(f"{time.perf_counter() - t0:8.3f}s  ts={alarm.ts:.1f}  "
              f"{alarm.site_id:<8} {alarm.layer:<9} {alarm.alarm_type}")
        if args.limit and count >= args.limit:
            break
    print(f"-- {count} alarms in {time.perf_counter() - t0:.3f}s at {args.speed}x")


if __name__ == "__main__":
    main()
