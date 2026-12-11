"""Download public datasets (scripts only; data is never committed).

    python data/download_data.py --bgl            # Loghub BGL (~709 MB zipped? see note)
    python data/download_data.py --huawei         # gCastle real datasets (alarm + topology)

Network access is required. URLs below were NOT verified from the build
sandbox: check them and the licences (see data/DATASETS.md) before use.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

RAW = Path(__file__).resolve().parent / "raw"
BGL_URL = "https://zenodo.org/records/8196385/files/BGL.zip?download=1"   # Loghub on Zenodo (verify)
GCASTLE_API = "https://api.github.com/repos/huawei-noah/trustworthyAI/contents/gcastle/datasets"   # verify path
GCASTLE_CLONE = "git clone --depth 1 https://github.com/gcastle-hub/dataset"


def fetch(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        print(f"already have {dest}")
        return dest
    print(f"downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "netwik-data/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    return dest


def get_bgl() -> None:
    z = fetch(BGL_URL, RAW / "BGL.zip")
    import zipfile
    with zipfile.ZipFile(z) as zf:
        zf.extractall(RAW)
    print(f"extracted to {RAW}. Next: python data/clean_bgl.py ...")


def list_github(api_url: str):
    with urllib.request.urlopen(urllib.request.Request(api_url, headers={"User-Agent": "netwik-data/1.0"}), timeout=30) as r:
        return json.loads(r.read())


def get_huawei() -> None:
    try:
        for item in list_github(GCASTLE_API):
            if item.get("type") == "file" and item.get("download_url"):
                fetch(item["download_url"], RAW / "huawei" / item["name"])
    except Exception as e:  # network / path problems are expected; give the manual route
        print(f"automatic download failed ({e}).\nManual route: {GCASTLE_CLONE}", file=sys.stderr)
        sys.exit(1)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bgl", action="store_true")
    ap.add_argument("--huawei", action="store_true")
    args = ap.parse_args(argv)
    if not (args.bgl or args.huawei):
        ap.error("choose --bgl and/or --huawei")
    if args.bgl:
        get_bgl()
    if args.huawei:
        get_huawei()


if __name__ == "__main__":
    main()
