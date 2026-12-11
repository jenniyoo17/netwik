"""Engine adapter: use the real Member 1 modules when they exist, else the stand-ins.

Real entry points (see docs/INTERFACES.md):
    src/ingest/replay.py   -> function replay(source, speed)
    src/pipeline/__init__.py -> function run_pipeline(source, workers, emit, topology_cfg, stop=None)

NOTE the first path is a MODULE named replay that contains a FUNCTION named replay, so we import the
module and then take the function. `from src.ingest import replay` would give the module, not the function.
"""
from __future__ import annotations

import importlib


def _try(module: str, name: str):
    try:
        return getattr(importlib.import_module(module), name)
    except (ModuleNotFoundError, AttributeError) as exc:
        if isinstance(exc, ModuleNotFoundError) and not (exc.name or "").startswith("src."):
            raise  # a real missing dependency inside the module: do not hide it
        return None


def get_replay():
    fn = _try("src.ingest.replay", "replay")
    if fn:
        return fn, "member1"
    from .replay_fallback import replay
    return replay, "fallback"


def get_pipeline():
    fn = _try("src.pipeline", "run_pipeline")
    if fn:
        return fn, "member1"
    from src.stubs.pipeline import run_pipeline
    return run_pipeline, "stub"


def engine_info() -> dict:
    return {"replay": get_replay()[1], "pipeline": get_pipeline()[1], "classifier": "member2", "rca": "member2"}
