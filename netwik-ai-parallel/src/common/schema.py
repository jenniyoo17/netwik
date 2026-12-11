"""Shared alarm schema. Every module (ingest, ml, rca, simulator, api) uses this."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

LAYERS = ("power", "transport", "radio", "core")

# Severity is an int 1 (lowest) .. 5 (critical). Names are accepted when parsing files.
SEVERITY_NAMES = {
    "debug": 1, "info": 1,
    "warning": 2, "minor": 2,
    "major": 3,
    "error": 4, "high": 4,
    "critical": 5, "fatal": 5,
}

_TRUE = {"true", "1", "yes", "y", "t"}
_FALSE = {"false", "0", "no", "n", "f", ""}


def parse_ts(value: Any) -> float:
    """Epoch seconds (float). Accepts numbers, numeric strings or ISO-8601 (naive = UTC)."""
    if isinstance(value, bool):
        raise ValueError(f"invalid timestamp: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"invalid timestamp: {value!r}") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(f"invalid boolean: {value!r}")


def parse_severity(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(f"invalid severity: {value!r}")
    if isinstance(value, int):
        return value
    text = str(value).strip().lower()
    if text in SEVERITY_NAMES:
        return SEVERITY_NAMES[text]
    try:
        return int(text)
    except ValueError:
        raise ValueError(f"invalid severity: {value!r}") from None


@dataclass(frozen=True, slots=True)
class Alarm:
    ts: float            # event time, epoch seconds
    site_id: str
    region: str
    layer: str           # one of LAYERS
    alarm_type: str
    severity: int        # 1..5
    message: str = ""
    synthetic: bool = False

    def __post_init__(self) -> None:
        if not math.isfinite(self.ts):
            raise ValueError(f"ts must be finite, got {self.ts!r}")
        if not self.site_id:
            raise ValueError("site_id must not be empty")
        if self.layer not in LAYERS:
            raise ValueError(f"layer must be one of {LAYERS}, got {self.layer!r}")
        if not isinstance(self.severity, int) or not 1 <= self.severity <= 5:
            raise ValueError(f"severity must be an int 1..5, got {self.severity!r}")

    @classmethod
    def from_dict(cls, row: Mapping[str, Any]) -> "Alarm":
        """Build an Alarm from a loosely-typed mapping (CSV row, JSON dict)."""
        try:
            return cls(
                ts=parse_ts(row["ts"]),
                site_id=str(row["site_id"]).strip(),
                region=str(row["region"]).strip(),
                layer=str(row["layer"]).strip().lower(),
                alarm_type=str(row["alarm_type"]).strip(),
                severity=parse_severity(row["severity"]),
                message=str(row.get("message") or ""),
                synthetic=parse_bool(row.get("synthetic", False)),
            )
        except KeyError as exc:
            raise ValueError(f"missing field {exc}") from None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---- additions so that all three members' code runs against this ONE file ----
LAYER_INDEX = {name: i for i, name in enumerate(LAYERS)}   # Member 2 (features)
ts_seconds = parse_ts                                       # Member 2 name for parse_ts


def validate(alarm: "Alarm") -> None:                       # Member 3 name
    """Raise ValueError if an alarm breaks the schema (re-runs the checks in __post_init__)."""
    alarm.__post_init__()


validate_alarm = validate                                   # Member 2 name
