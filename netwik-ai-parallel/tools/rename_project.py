#!/usr/bin/env python3
"""Rename the project word everywhere: Nidaan -> Netwik (all capitalisations), in file CONTENTS and in
file/folder NAMES.

    python tools/rename_project.py . --dry-run     # look first: nothing is changed
    python tools/rename_project.py .               # then do it

Why a script and not "find and replace" in the editor? It is repeatable, it skips binary files (the trained
model, fonts) so they are not corrupted, and --dry-run shows you exactly what will change before it does.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

OLD, NEW = "nidaan", "netwik"
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "vendor"}
SKIP_FILES = {"INTEGRATION_GUIDE.md"}               # describes the rename, so it must keep the old name


def swap_case_preserving(text: str) -> str:
    """nidaan -> netwik, Nidaan -> Netwik, NIDAAN -> NETWIK (so env vars and titles keep their style)."""
    return (text.replace(OLD, NEW).replace(OLD.capitalize(), NEW.capitalize()).replace(OLD.upper(), NEW.upper()))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    root = Path(args.root).resolve()

    me = Path(__file__).resolve()                     # never rewrite this script itself (it contains the old word)
    files = [p for p in root.rglob("*") if p.is_file() and p.resolve() != me and p.name not in SKIP_FILES and not (set(p.relative_to(root).parts) & SKIP_DIRS)]
    changed = 0
    for p in files:                                   # 1) file CONTENTS
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue                                  # binary file: leave it alone
        new = swap_case_preserving(text)
        if new != text:
            changed += 1
            hits = text.lower().count(OLD)
            print(f"{'would edit' if args.dry_run else 'edited'}: {p.relative_to(root)}  ({hits} occurrence(s))")
            if not args.dry_run:
                p.write_text(new, encoding="utf-8")

    paths = sorted((p for p in root.rglob("*") if OLD in p.name.lower() and not (set(p.relative_to(root).parts) & SKIP_DIRS)),
                   key=lambda p: len(p.parts), reverse=True)   # 2) NAMES, deepest first so parents stay valid
    for p in paths:
        target = p.with_name(swap_case_preserving(p.name))
        print(f"{'would rename' if args.dry_run else 'renamed'}: {p.relative_to(root)} -> {target.name}")
        if not args.dry_run:
            p.rename(target)

    print(f"\n{changed} file(s) with changed contents, {len(paths)} name(s) renamed" + ("  [DRY RUN, nothing written]" if args.dry_run else ""))
    left = [p for p in files if p.exists() and OLD in p.read_text(encoding="utf-8", errors="ignore").lower()]
    if left and not args.dry_run:
        print("STILL CONTAINS the old name:", *[str(p.relative_to(root)) for p in left], sep="\n  ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
