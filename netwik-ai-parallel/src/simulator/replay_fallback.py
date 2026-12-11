"""Fallback replay used until Member 1's src/ingest replay() exists.

Same contract:  replay(source, speed) -> yields Alarm, paced by the alarms' own timestamps.
speed: 1, 10, 50, 100 ... ; speed in (0, None) means "as fast as possible" (benchmarks).
"""
from __future__ import annotations

import time
from typing import Iterable, Iterator

from src.common.schema import Alarm


def replay(source: Iterable[Alarm], speed: float | None = 1) -> Iterator[Alarm]:
    start_wall = time.perf_counter()
    first_ts = None
    for alarm in source:
        if first_ts is None:
            first_ts = alarm.ts
        if speed:
            delay = start_wall + (alarm.ts - first_ts) / speed - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
        yield alarm
