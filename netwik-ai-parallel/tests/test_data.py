import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from data.clean_bgl import parse_bgl_line
from data.clean_huawei import load_huawei_alarms
from data.download_data import fetch

LINE = "KERNDTLB 1117838570 2005.06.03 R02-M1-N0-C:J12-U11 2005-06-03-15.42.50.675872 R02-M1-N0-C:J12-U11 RAS KERNEL INFO data TLB error interrupt"
OK = "- 1117838570 2005.06.03 R02-M1-N0-C:J12-U11 2005-06-03-15.42.50.675872 R02-M1-N0-C:J12-U11 RAS KERNEL INFO instruction cache parity"


def test_bgl_alert_and_normal():
    a, label = parse_bgl_line(LINE)
    assert label == 1 and a.layer == "radio" and a.site_id.startswith("R02-M1-N0")
    assert parse_bgl_line(OK)[1] == 0


def test_bgl_bad_line():
    assert parse_bgl_line("garbage") is None


def test_huawei(tmp_path):
    p = tmp_path / "alarm.csv"
    p.write_text("alarm_id,device_id,start_timestamp,end_timestamp\n5,7,100,110\n6,8,50,60\n")
    al = load_huawei_alarms(p, "wireless")
    assert [a.ts for a in al] == [50.0, 100.0] and al[0].site_id == "DEV-8" and al[0].layer == "radio"


def test_huawei_bad_columns(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a,b\n1,2\n")
    with pytest.raises(ValueError, match="columns found"):
        load_huawei_alarms(p)


def test_fetch_skips_existing(tmp_path):
    f = tmp_path / "x"
    f.write_text("data")
    assert fetch("http://invalid.invalid/x", f) == f
