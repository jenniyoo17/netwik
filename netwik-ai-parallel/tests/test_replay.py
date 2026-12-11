import math
import pickle
import time

import pytest

from src.common.schema import Alarm
from src.ingest.replay import load_csv, replay


def mk(ts, site="S1", **kw):
    base = dict(ts=ts, site_id=site, region="R1", layer="radio",
                alarm_type="LINK_DOWN", severity=3)
    base.update(kw)
    return Alarm(**base)


class FakeClock:
    """Virtual time: sleep() advances the clock instantly."""
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def __call__(self):
        return self.t

    def sleep(self, d):
        self.sleeps.append(d)
        self.t += d


def run(source, speed, clock, **kw):
    return list(replay(source, speed, clock=clock, sleep=clock.sleep, **kw))


def test_sorts_unsorted_input():
    out = run([mk(5), mk(1), mk(3)], math.inf, FakeClock())
    assert [a.ts for a in out] == [1, 3, 5]


def test_ties_keep_original_order():
    out = run([mk(1, "A"), mk(1, "B"), mk(1, "C")], math.inf, FakeClock())
    assert [a.site_id for a in out] == ["A", "B", "C"]


@pytest.mark.parametrize("speed", [1, 10, 50, 100])
def test_duration_scales_with_speed(speed):
    clock = FakeClock()
    run([mk(100), mk(105), mk(110)], speed, clock)
    assert clock.t == pytest.approx(10 / speed)


def test_infinite_speed_never_sleeps():
    clock = FakeClock()
    run([mk(0), mk(1000)], math.inf, clock)
    assert clock.sleeps == []


def test_equal_timestamps_do_not_sleep():
    clock = FakeClock()
    run([mk(5), mk(5), mk(5)], 1, clock)
    assert clock.sleeps == []


def test_slow_consumer_never_gets_negative_sleep():
    clock = FakeClock()
    for _ in replay([mk(0), mk(1), mk(2), mk(3)], 1, clock=clock, sleep=clock.sleep):
        clock.t += 100          # consumer takes far longer than the gaps
    assert all(d > 0 for d in clock.sleeps)


def test_first_alarm_is_immediate():
    clock = FakeClock()
    next(replay([mk(1_000_000), mk(1_000_010)], 1, clock=clock, sleep=clock.sleep))
    assert clock.sleeps == []


def test_empty_source():
    assert run([], 1, FakeClock()) == []


@pytest.mark.parametrize("bad", [0, -1, float("nan"), "fast", None, True])
def test_invalid_speed_raises_immediately(bad):
    with pytest.raises(ValueError):
        replay([mk(0)], bad)       # no next() needed


def test_presorted_out_of_order_raises():
    with pytest.raises(ValueError, match="not sorted"):
        run([mk(5), mk(1)], math.inf, FakeClock(), presorted=True)


def test_accepts_dict_records():
    rows = [{"ts": "2", "site_id": "A", "region": "r", "layer": "core",
             "alarm_type": "X", "severity": "major"}]
    (a,) = run(rows, math.inf, FakeClock())
    assert a.ts == 2.0 and a.severity == 3 and a.synthetic is False


def test_load_csv_sample(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text(
        "ts,site_id,region,layer,alarm_type,severity,message,synthetic\n"
        "2005-06-03T15:42:50,S1,r,power,AC_FAIL,critical,boom,TRUE\n"
        "1117838570,S2,r,radio,LOS,2,,false\n"
    )
    a, b = load_csv(p)
    assert a.synthetic is True and a.severity == 5 and a.ts == 1117813370.0
    assert b.message == "" and b.synthetic is False


def test_csv_missing_column(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("ts,site_id\n1,S1\n")
    with pytest.raises(ValueError, match="missing column"):
        load_csv(p)


def test_csv_bad_row_reports_line(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("ts,site_id,region,layer,alarm_type,severity\n"
                 "1,S1,r,radio,X,3\n"
                 "2,S2,r,satellite,X,3\n")
    with pytest.raises(ValueError, match=r"a\.csv:3"):
        load_csv(p)


def test_replay_from_csv_path_and_sample_file():
    out = list(replay("data/sample_alarms.csv", math.inf))
    assert len(out) == 12 and all(a.synthetic for a in out)
    assert [a.ts for a in out] == sorted(a.ts for a in out)


def test_alarm_pickles_for_multiprocessing():
    a = mk(1.5, message="hi")
    assert pickle.loads(pickle.dumps(a)) == a


@pytest.mark.parametrize("kw", [dict(layer="x"), dict(severity=9), dict(site_id=""),
                                dict(ts=float("inf"))])
def test_alarm_validation(kw):
    with pytest.raises(ValueError):
        mk(**{"ts": 1, **kw})


def test_real_time_pacing_100x():
    t0 = time.perf_counter()
    list(replay([mk(0), mk(1), mk(2)], 100))      # 2 s of data at 100x = ~0.02 s
    elapsed = time.perf_counter() - t0
    assert 0.015 <= elapsed < 0.5
