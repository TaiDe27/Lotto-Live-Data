#!/usr/bin/env python3
"""Keeps every draw forever, one file per year, next to each latest.json.

latest.json is capped at the most recent draws (MAX_HISTORY in each scraper) because the app reads it.
This script merges every latest.json under data/ into
<game dir>/archive/<year>.json (same entry format as latest.json, newest first), so older draws are not
lost when they fall out of latest.json. It is idempotent: run it after every scrape.

A draw is identified by its draw_date plus its session (games with several drawings a day). If a draw is
already archived, the newer copy replaces it (scrapers sometimes fill in settled jackpots later).

Usage: python3 scripts/archive_draws.py            # every latest.json
       python3 scripts/archive_draws.py --add FILE   # merge extra entries (e.g. a backfill) into the archive
                                                    # of the latest.json given with --into
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def parse_date(value) -> datetime | None:
    text = str(value or "").strip()
    for fmt, length in (("%Y-%m-%dT%H:%M:%S", 19), ("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%dT%H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(text[:length], fmt)
        except ValueError:
            pass
    for fmt in ("%a, %b %d, %Y", "%b %d, %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    return None


def draw_key(entry: dict) -> str | None:
    """Parsed draw date (so "Mon, Nov 9, 2026" and "2026-11-09" match) plus session."""
    if not isinstance(entry, dict):
        return None
    d = parse_date(entry.get("draw_date"))
    if d is None:
        return None
    return f"{d.isoformat()}|{str(entry.get('session') or '').lower()}"


def sort_key(entry: dict):
    d = parse_date(entry.get("draw_date")) or datetime.min
    return (d, str(entry.get("draw_time") or ""), str(entry.get("session") or ""))


def dump_rows(rows: list) -> str:
    """One draw per line: small files and readable git diffs."""
    return "[\n" + ",\n".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) for e in rows) + "\n]\n"


def sources() -> list[Path]:
    """Every latest.json under data/ (including ones no config uses yet, so nothing scraped is lost)."""
    return sorted(p for p in DATA.glob("**/latest.json") if "archive" not in p.parts)


def merge(latest: Path, entries: list) -> list[str]:
    """Merges entries into latest.parent/archive/<year>.json; returns the archive files it changed."""
    by_year: dict[int, list] = {}
    for e in entries:
        d = parse_date(e.get("draw_date")) if isinstance(e, dict) else None
        if d and draw_key(e):
            by_year.setdefault(d.year, []).append(e)
    changed = []
    for year, new in sorted(by_year.items()):
        path = latest.parent / "archive" / f"{year}.json"
        old = json.loads(path.read_text()) if path.exists() else []
        merged = {draw_key(e): e for e in old if draw_key(e)}
        for e in new:
            merged[draw_key(e)] = e
        rows = sorted(merged.values(), key=sort_key, reverse=True)
        text = dump_rows(rows)
        if not path.exists() or path.read_text() != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            changed.append(str(path.relative_to(ROOT)))
    return changed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--add", help="JSON file with extra entries in the latest.json format")
    ap.add_argument("--into", help="latest.json whose archive receives --add")
    args = ap.parse_args()
    if args.add:
        if not args.into:
            ap.error("--add needs --into")
        changed = merge(ROOT / args.into, json.loads(Path(args.add).read_text()))
    else:
        changed = []
        for latest in sources():
            if not latest.exists():
                continue
            try:
                entries = json.loads(latest.read_text())
            except json.JSONDecodeError:
                print(f"skip (bad JSON): {latest.relative_to(ROOT)}", file=sys.stderr)
                continue
            if isinstance(entries, list):
                changed += merge(latest, entries)
    print(f"archive: {len(changed)} file(s) updated")
    for c in changed:
        print("  " + c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
