#!/usr/bin/env python3
"""Stores each draw's actual prize per tier for games whose prizes change every draw (pari-mutuel),
in data/prizes/<gameId>/<year>.json (newest first, one draw per line). Sources: scripts/prizes/*.py.

Usage: python3 scripts/update_prizes.py [--days 30] [--only ca,ny]
Run by .github/workflows/official-results.yml every 2 hours.
"""
from __future__ import annotations

import argparse
import importlib
import json
import pkgutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import prizes  # noqa: E402


def dump(rows: list) -> str:
    return "[\n" + ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n]\n"


def store(game_id: str, draws: list[dict]) -> int:
    by_year: dict[str, list] = {}
    for d in draws:
        if d.get("date") and d.get("tiers"):
            by_year.setdefault(d["date"][:4], []).append(d)
    written = 0
    for year, new in by_year.items():
        path = ROOT / "data" / "prizes" / game_id / f"{year}.json"
        old = json.loads(path.read_text()) if path.exists() else []
        merged = {r["date"]: r for r in old}
        for r in new:
            merged[r["date"]] = {"date": r["date"], "tiers": r["tiers"]}
        rows = sorted(merged.values(), key=lambda r: r["date"], reverse=True)
        text = dump(rows)
        if not path.exists() or path.read_text() != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            written += 1
    return written


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--only", help="comma-separated module names")
    args = ap.parse_args()
    names = args.only.split(",") if args.only else [m.name for m in pkgutil.iter_modules(prizes.__path__)]
    failures = 0
    for name in names:
        try:
            result = importlib.import_module(f"prizes.{name}").fetch(args.days)
        except Exception as err:  # one source failing must not stop the others
            print(f"::warning::prizes.{name}: {type(err).__name__}: {err}")
            failures += 1
            continue
        for game_id, draws in result.items():
            n = store(game_id, draws)
            print(f"{name}: {game_id}: {len(draws)} draws, {n} file(s) written")
    return 1 if failures and failures == len(names) else 0


if __name__ == "__main__":
    sys.exit(main())
