"""Massachusetts The Numbers Game per-draw prizes, from masslottery.com's own API.

1. Draw list (1 request): https://www.masslottery.com/api/v1/draw-results/the_numbers_game
   ?draw_date_min=YYYY-MM-DD&draw_date_max=YYYY-MM-DD -> winningNumbers[] {drawDate, drawNumber,
   drawSequence, status}. drawDate is the local (Eastern) draw date, the same value ma_scraper.py
   stores as draw_date in data/massachusetts/numbersgame/latest.json (checked 2026-11-18: 24509 =
   8415 midday, 24510 = 8713 evening). drawSequence 1 = midday, 0 = evening, exactly as
   ma_scraper.py tags sessions for the liveMapping sessionFilter (field "session"); the midday draw
   also has the lower drawNumber.
2. Prizes (1 request per draw): https://www.masslottery.com/api/v3/game-payouts/the_numbers_game
   ?draw_number=N -> status, payouts[] {prizeDescription, prizeAmount, winners}. The endpoint takes
   one draw number per request (no range/batch form works), so to stay near 40 requests per run
   draws already stored complete in data/prizes/<gameId>/<year>.json are not fetched again, and at
   most MAX_PAYOUT_REQUESTS new draws (newest first) are fetched per run; older missing draws are
   filled by the following runs. Only draws whose payout status is COMPLETE are returned.

Tier mapping (official rules: "All Prizes are based on a $1.00 wager", which is pickRule.price, so
no conversion): Exact 4 -> straight, Any 4 -> any4, Exact 3 -> exact3, Exact 2 -> exact2,
Exact 1 -> exact1, Any First 3 -> anyFirst3, Any Last 3 -> anyLast3. winners is the game's total
(Massachusetts-only game). A tier with prizeAmount 0 or missing is stored with prize None.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

DRAWS = ("https://www.masslottery.com/api/v1/draw-results/the_numbers_game"
         "?draw_date_min={start}&draw_date_max={end}")
PAYOUTS = "https://www.masslottery.com/api/v3/game-payouts/the_numbers_game?draw_number={n}"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[2]
MAX_PAYOUT_REQUESTS = 38

TIERS = {"Exact 4": "straight", "Any 4": "any4", "Exact 3": "exact3", "Exact 2": "exact2",
         "Exact 1": "exact1", "Any First 3": "anyFirst3", "Any Last 3": "anyLast3"}
GAME_IDS = {1: "ma-numbers-midday", 0: "ma-numbers-evening"}

_last = 0.0


def _get(url: str) -> dict:
    global _last
    wait = 1.0 - (time.monotonic() - _last)
    if wait > 0:
        time.sleep(wait)
    resp = requests.get(url, headers={"User-Agent": UA, "Accept": "application/json"}, timeout=45)
    _last = time.monotonic()
    resp.raise_for_status()
    return resp.json()


def _stored_dates(game_id: str) -> set[str]:
    """Dates already stored with every tier filled, so they need no new request."""
    done: set[str] = set()
    for path in (ROOT / "data" / "prizes" / game_id).glob("*.json"):
        try:
            rows = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        for r in rows:
            tiers = r.get("tiers") or {}
            if set(TIERS.values()) <= set(tiers):
                done.add(r.get("date"))
    return done


def _num(v):
    try:
        return float(v) if v else None
    except (TypeError, ValueError):
        return None


def fetch(days: int) -> dict[str, list[dict]]:
    today = dt.datetime.now(TZ).date()
    start = (today - dt.timedelta(days=days)).isoformat()
    draws = _get(DRAWS.format(start=start, end=today.isoformat())).get("winningNumbers") or []
    draws = [d for d in draws if d.get("gameIdentifier") == "the_numbers_game"
             and d.get("status") == "COMPLETE" and d.get("drawSequence") in GAME_IDS]
    draws.sort(key=lambda d: d["drawNumber"], reverse=True)

    result: dict[str, list[dict]] = {g: [] for g in GAME_IDS.values()}
    stored = {g: _stored_dates(g) for g in GAME_IDS.values()}
    budget = MAX_PAYOUT_REQUESTS
    for d in draws:
        game_id = GAME_IDS[d["drawSequence"]]
        if d["drawDate"] in stored[game_id]:
            continue
        if budget <= 0:
            break
        budget -= 1
        data = _get(PAYOUTS.format(n=d["drawNumber"]))
        if data.get("status") != "COMPLETE":
            continue
        tiers = {}
        for p in data.get("payouts") or []:
            if p.get("drawNumber") not in (None, d["drawNumber"]):
                continue
            key = TIERS.get((p.get("prizeDescription") or "").strip())
            if key:
                w = p.get("winners")
                tiers[key] = {"prize": _num(p.get("prizeAmount")),
                              "winners": int(w) if isinstance(w, int) else None}
        if tiers:
            result[game_id].append({"date": d["drawDate"], "tiers": tiers})
    return result
