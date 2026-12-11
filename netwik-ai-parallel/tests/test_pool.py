import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from concurrent.futures import ProcessPoolExecutor
from src.ml.classifier import classify, init_worker
from src.rca.evaluation import simulate_fault
from src.rca.ranking import rank_root_cause
from src.rca.graph import get_graph
import random


def _clf(batch):
    return [r["is_threat"] for r in classify(batch)]


def _rca(al):
    return rank_root_cause(al)["root"]


def test_workers_match_serial():
    al = simulate_fault(get_graph(), "FIB-BLR-2", random.Random(0))
    with ProcessPoolExecutor(2, initializer=init_worker) as ex:
        assert list(ex.map(_clf, [al[:5], al[5:]])) == [_clf(al[:5]), _clf(al[5:])]
        assert list(ex.map(_rca, [al, al])) == ["FIB-BLR-2"] * 2


def test_dict_inputs_and_empty():
    from src.rca.ranking import rank_root_cause as r
    al = simulate_fault(get_graph(), "PWR-BLR-1", random.Random(4))
    d = [a.to_dict() for a in al]
    assert classify(d)[0]["alarm"].site_id and r(d)["root"] == "PWR-BLR-1"
    e = r([])
    assert e["root"] is None and e["path"] == [] and e["affected_sites"] == []
    assert classify([]) == []


def test_unsorted_input():
    al = simulate_fault(get_graph(), "FIB-HYD-1", random.Random(6))
    assert rank_root_cause(random.Random(1).sample(al, len(al)))["root"] == "FIB-HYD-1"


def test_spawn_workers():
    import multiprocessing as mp
    al = simulate_fault(get_graph(), "FIB-BLR-2", random.Random(0))
    with ProcessPoolExecutor(2, mp_context=mp.get_context("spawn"), initializer=init_worker) as ex:
        assert list(ex.map(_rca, [al]))[0] == "FIB-BLR-2"
