# Datasets (Member 2)

| Dataset | Use | Source | Caveat |
|---|---|---|---|
| Loghub BGL | labelled supercomputer logs -> threat vs noise | Loghub (Zenodo / GitHub logpai/loghub) | NOT telecom data. Verify licence and link before use. ~4.7M lines. |
| Huawei gCastle real datasets | alarm sequences + topology.npy | gCastle `datasets` repo | Verify the path and licence. No layer or severity columns. |
| Synthetic (ours) | training/test injection | `src/ml/synthetic.py` | Describes our generator, not a real network. |

Layer mapping: see `data/clean_bgl.py` (BGL component -> layer) and `data/clean_huawei.py`
(dataset name -> layer). Both are assumptions, not ground truth.
The demo is a replay of public data, not a live network. Real downloads were not run in the build sandbox.
