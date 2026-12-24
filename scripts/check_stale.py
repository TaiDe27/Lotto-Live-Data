"""Fail a scrape workflow only when its data is actually stale.

Before 2026-12-24 every workflow failed (and emailed) whenever one game hit one error, even though a re-run a few
minutes later usually filled the gap. This check replaces that rule: it reads the latest.json files the workflow
purges on jsDelivr (its "Purge jsDelivr cache" step), as committed on origin/main, and fails only if a game that
is still in a state config has gone longer than its normal gap between drawings plus a margin without a new draw.

It also catches the opposite case the old rule missed: a scraper that "succeeds" while saving nothing new (Virginia
Cash Pop changed format on 2026-11-16 and sat unchanged for five weeks without a single failed run).

Usage: python3 scripts/check_stale.py .github/workflows/scrape-pa.yml [--ref origin/main] [--margin-days 2]
"""

import argparse
import datetime as dt
import glob
import json
import re
import subprocess
import sys
from pathlib import Path
from statistics import median

DATE_KEYS = ("draw_date", "drawDate", "date", "draw_time")


def latest_paths(workflow_text: str) -> list[str]:
    """data/<...>/latest.json paths named in the workflow's purge step, with `for p in a b c` loops expanded."""
    paths: list[str] = []
    loop_vals: list[str] = []
    for line in workflow_text.splitlines():
        m = re.search(r"for (\w+) in ([^;]+);", line)
        if m:
            loop_var, loop_vals = m.group(1), m.group(2).split()
            continue
        for p in re.findall(r"(data/[^\"'\s]*latest\.json)", line):
            if "${" in p:
                var = re.search(r"\$\{(\w+)\}", p).group(1)
                if loop_vals and var == loop_var:
                    paths += [p.replace("${%s}" % var, v) for v in loop_vals]
            else:
                paths.append(p)
    return sorted(set(paths))


def live_sources() -> set[str]:
    """latest.json paths some state config still reads (retired games are not checked)."""
    out = set()
    for f in glob.glob("data/*/config.json"):
        try:
            for g in json.loads(Path(f).read_text()).get("games", []):
                url = (g.get("liveMapping") or {}).get("sourceURL") or ""
                m = re.search(r"@main/(data/.+latest\.json)", url)
                if m:
                    out.add(m.group(1))
        except (OSError, ValueError):
            continue
    return out


def read_at_ref(ref: str, path: str):
    try:
        raw = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True, check=True).stdout
        return json.loads(raw)
    except (subprocess.CalledProcessError, ValueError):
        return None


def draw_dates(entries) -> list[dt.date]:
    if isinstance(entries, dict):
        entries = entries.get("draws") or entries.get("results") or [entries]
    dates = set()
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict):
            continue
        for k in DATE_KEYS:
            v = e.get(k)
            if isinstance(v, str) and re.match(r"\d{4}-\d{2}-\d{2}", v):
                dates.add(dt.date.fromisoformat(v[:10]))
                break
    return sorted(dates, reverse=True)


def staleness(dates: list[dt.date], today: dt.date, margin: float) -> tuple[bool, str]:
    if len(dates) < 3:
        return False, "too little history to judge"
    gaps = [(a - b).days for a, b in zip(dates[:30], dates[1:31])]
    usual = median(gaps)
    age = (today - dates[0]).days
    limit = usual + margin
    return age > limit, f"latest {dates[0]} ({age} days ago, usual gap {usual:g} days, limit {limit:g})"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("workflow")
    ap.add_argument("--ref", default="origin/main")
    ap.add_argument("--margin-days", type=float, default=2)
    args = ap.parse_args()

    paths = latest_paths(Path(args.workflow).read_text())
    live = live_sources()
    today = dt.datetime.now(dt.timezone.utc).date()
    stale = []
    for p in paths:
        if p not in live:
            print(f"skip (no config reads it): {p}")
            continue
        entries = read_at_ref(args.ref, p)
        if entries is None:
            print(f"::warning::could not read {p} at {args.ref}")
            continue
        is_stale, note = staleness(draw_dates(entries), today, args.margin_days)
        print(f"{'STALE' if is_stale else 'ok   '} {p}: {note}")
        if is_stale:
            stale.append(f"{p}: {note}")
    if stale:
        for s in stale:
            print(f"::error::stale data - {s}")
        return 1
    print(f"all {len(paths)} files fresh enough")
    return 0


if __name__ == "__main__":
    sys.exit(main())
