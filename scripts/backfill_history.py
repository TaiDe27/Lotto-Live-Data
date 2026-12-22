#!/usr/bin/env python3
"""One-off / occasional backfill of past draws into data/<game>/archive/<year>.json from official bulk downloads.

Sources (official, public):
  - New York State Open Data (data.ny.gov, Socrata): Powerball (+ Double Play), Mega Millions, NY Lotto, Take 5,
    Numbers / Win 4, Pick 10.
  - Texas Lottery Commission CSV downloads (texaslottery.com/export/.../Winning_Numbers/*.csv): Pick 3, Daily 4,
    All or Nothing (4 sessions each), Cash Five, Lotto Texas, Texas Two Step.

Entries are written in the same format the game's scraper writes to latest.json (so the site and app read them
the same way), plus "backfill_source" ("ny-open-data:<dataset id>" = https://data.ny.gov/d/<id>,
"tx-csv:<file>" = the Texas CSV of that name). latest.json is never touched. Entries already in the archive from a
scraper win over backfilled ones for the same draw (they carry jackpot and prize data).

Usage: python3 scripts/backfill_history.py [--only powerball,new-york,...] [--recent 60]
--recent is what .github/workflows/official-results.yml runs every 2 hours, so these games keep getting new
draws in their archive even when their own scrapers are not running.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from archive_draws import ROOT, draw_key, dump_rows, parse_date, sort_key  # noqa: E402

UA = "Mozilla/5.0 (compatible; LottoLiveData/1.0)"
NY = "https://data.ny.gov/resource/{}.json?$limit=50000&$order=draw_date%20DESC"
RECENT_DAYS = None  # set by --recent: keep only draws from the last N days (and ask NY Open Data for just those)
TX = "https://www.texaslottery.com/export/sites/lottery/Games/{}"


def get(url: str) -> str:
    if RECENT_DAYS and url.startswith("https://data.ny.gov/"):
        since = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%dT00:00:00")
        url += f"&$where=draw_date%3E%3D%27{since}%27"
    r = requests.get(url, headers={"User-Agent": UA}, timeout=120)
    r.raise_for_status()
    return r.text


def nums(text: str) -> list[int]:
    return [int(x) for x in str(text or "").split()]


def ny_date(row) -> datetime:
    return datetime.strptime(row["draw_date"][:10], "%Y-%m-%d")


def pb_date(d: datetime) -> str:
    return d.strftime("%a, %b ") + str(d.day) + d.strftime(", %Y")


# MARK: - New York Open Data

def ny_powerball():
    src = "ny-open-data:d6yy-54nr"
    pb, dp = [], []
    for row in json.loads(get(NY.format("d6yy-54nr"))):
        n, d = nums(row.get("winning_numbers")), ny_date(row)
        if len(n) == 6:
            e = {"game": "Powerball", "draw_date": pb_date(d), "white_balls": n[:5], "red_ball": n[5], "backfill_source": src}
            if row.get("multiplier"):
                e["power_play"] = int(row["multiplier"])
            pb.append(e)
        m = nums(row.get("double_play_winning_numbers"))
        if len(m) == 6:
            dp.append({"game": "Powerball Double Play", "draw_date": pb_date(d), "white_balls": m[:5], "red_ball": m[5],
                       "backfill_source": src})
    return {"data/multistate/powerball": pb, "data/multistate/powerball-double-play": dp}


def ny_mega_millions():
    src = "ny-open-data:5xaw-6ayf"
    out = []
    for row in json.loads(get(NY.format("5xaw-6ayf"))):
        n = nums(row.get("winning_numbers"))
        if len(n) == 5 and row.get("mega_ball"):
            out.append({"draw_date": ny_date(row).strftime("%Y-%m-%dT00:00:00"), "white_balls": n, "mega_ball": int(row["mega_ball"]),
                        "backfill_source": src})
    return {"data/multistate/mega-millions": out}


def ny_games():
    out = {}
    src = "ny-open-data:6nbc-h7bj"
    out["data/new-york/lotto"] = [{"draw_date": ny_date(r).strftime("%Y-%m-%d"), "numbers": nums(r["winning_numbers"]),
                                   "bonus": int(r["bonus"]), "backfill_source": src}
                                  for r in json.loads(get(NY.format("6nbc-h7bj"))) if r.get("bonus") and len(nums(r.get("winning_numbers"))) == 6]
    src = "ny-open-data:dg63-4siq"
    take5 = []
    for r in json.loads(get(NY.format("dg63-4siq"))):
        e = {"draw_date": ny_date(r).strftime("%Y-%m-%d"), "backfill_source": src}
        if len(nums(r.get("evening_winning_numbers"))) == 5:
            e["evening_numbers"] = nums(r["evening_winning_numbers"])
        if len(nums(r.get("midday_winning_numbers"))) == 5:
            e["midday_numbers"] = nums(r["midday_winning_numbers"])
        if len(e) > 2:
            take5.append(e)
    out["data/new-york/take5"] = take5
    src = "ny-open-data:hsys-3def"
    numbers, win4 = [], []
    for r in json.loads(get(NY.format("hsys-3def"))):
        d = ny_date(r).strftime("%Y-%m-%d")
        e3 = {"draw_date": d, "backfill_source": src}
        e4 = {"draw_date": d, "backfill_source": src}
        for key, target, n in (("evening_daily", e3, 3), ("midday_daily", e3, 3), ("evening_win_4", e4, 4), ("midday_win_4", e4, 4)):
            v = str(r.get(key) or "").strip()
            if len(v) == n and v.isdigit():
                target[key.split("_")[0] + "_digits"] = [int(c) for c in v]
        if len(e3) > 2:
            numbers.append(e3)
        if len(e4) > 2:
            win4.append(e4)
    out["data/new-york/numbers"], out["data/new-york/win4"] = numbers, win4
    src = "ny-open-data:bycu-cw7c"
    out["data/new-york/pick10"] = [{"draw_date": ny_date(r).strftime("%Y-%m-%d"), "numbers": nums(r["winning_numbers"]), "backfill_source": src}
                                   for r in json.loads(get(NY.format("bycu-cw7c"))) if len(nums(r.get("winning_numbers"))) == 20]
    return out


# MARK: - Texas Lottery CSVs

def tx_rows(path: str):
    for row in csv.reader(io.StringIO(get(TX.format(path)))):
        if len(row) < 5:
            continue
        try:
            d = datetime(int(row[3]), int(row[1]), int(row[2]))
        except ValueError:
            continue
        yield d, row[4:]


def ints(cells) -> list[int]:
    return [int(c) for c in cells if str(c).strip().lstrip("-").isdigit()]


def tx_games():
    out = {}
    for game, folder, base, n, has_fb in (("pick3", "Pick_3", "pick3", 3, True), ("daily4", "Daily_4", "daily4", 4, True),
                                          ("all-or-nothing", "All_or_Nothing", "allornothing", 12, False)):
        rows = []
        for session in ("morning", "day", "evening", "night"):
            path = f"{folder}/Winning_Numbers/{base}{session}.csv"
            for d, cells in tx_rows(path):
                vals = [c.strip() for c in cells]
                main = ints(vals[:n])
                if len(main) != n:
                    continue
                if game == "all-or-nothing":
                    main = sorted(main)  # tx_scraper stores All or Nothing numbers sorted; digit games keep their order
                e = {"draw_date": d.strftime("%Y-%m-%d"), "session": session, "numbers": main, "backfill_source": "tx-csv:" + path.rsplit("/", 1)[-1]}
                if has_fb and len(vals) >= n + 2 and vals[n + 1].isdigit():
                    e["fireball"] = int(vals[n + 1])
                rows.append(e)
        out[f"data/texas/{game}"] = rows
    for game, path, n, bonus in (("cash-five", "Cash_Five/Winning_Numbers/cashfive.csv", 5, False),
                                 ("lotto-texas", "Lotto_Texas/Winning_Numbers/lottotexas.csv", 6, False),
                                 ("two-step", "Texas_Two_Step/Winning_Numbers/texastwostep.csv", 4, True)):
        rows = []
        for d, cells in tx_rows(path):
            v = ints(cells)
            if len(v) < n + (1 if bonus else 0):
                continue
            e = {"draw_date": d.strftime("%Y-%m-%d"), "session": None, "numbers": sorted(v[:n]), "backfill_source": "tx-csv:" + path.rsplit("/", 1)[-1]}
            if bonus:
                e["bonus_ball"] = v[n]
            rows.append(e)
        out[f"data/texas/{game}"] = rows
    return out


SOURCES = {"powerball": ny_powerball, "mega-millions": ny_mega_millions, "new-york": ny_games, "texas": tx_games}


def write(game_dir: str, entries: list) -> tuple[int, int]:
    """Adds backfilled draws to the archive; a draw already archived (from a scraper) is kept as is."""
    root = ROOT / game_dir
    if RECENT_DAYS:
        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=RECENT_DAYS)
        entries = [e for e in entries if (parse_date(e["draw_date"]) or datetime.min) >= cutoff]
    by_year: dict[int, list] = {}
    for e in entries:
        d = parse_date(e["draw_date"])
        if d:
            by_year.setdefault(d.year, []).append(e)
    added = files = 0
    for year, new in by_year.items():
        path = root / "archive" / f"{year}.json"
        old = json.loads(path.read_text()) if path.exists() else []
        merged = {draw_key(e): e for e in new}
        merged.update({draw_key(e): e for e in old if draw_key(e)})
        added += len(merged) - len(old)
        rows = sorted(merged.values(), key=sort_key, reverse=True)
        text = dump_rows(rows)
        if not path.exists() or path.read_text() != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            files += 1
    return added, files


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated: " + ",".join(SOURCES))
    ap.add_argument("--recent", type=int, metavar="DAYS", help="only draws from the last DAYS days (scheduled refresh)")
    args = ap.parse_args()
    global RECENT_DAYS
    RECENT_DAYS = args.recent
    names = args.only.split(",") if args.only else list(SOURCES)
    failed = []
    for name in names:
        try:
            games = SOURCES[name]()
        except (requests.RequestException, ValueError) as err:
            print(f"::warning::{name}: {err}")
            failed.append(name)
            continue
        for game_dir, entries in games.items():
            if not (ROOT / game_dir / "latest.json").exists():
                print(f"skip {game_dir}: no latest.json")
                continue
            added, files = write(game_dir, entries)
            years = sorted({parse_date(e["draw_date"]).year for e in entries if parse_date(e["draw_date"])})
            print(f"{game_dir}: {len(entries)} draws from source ({years[0] if years else '-'}–{years[-1] if years else '-'}), "
                  f"{added} new in archive, {files} file(s) written")
    return 1 if failed and len(failed) == len(names) else 0


if __name__ == "__main__":
    sys.exit(main())
