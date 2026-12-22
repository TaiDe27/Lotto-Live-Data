"""Georgia Fantasy 5 (ga-fantasy5) per-draw prizes from the Georgia Lottery's own API — the same
host, path and x-esa-api-key that scripts/ga_shared.py uses:

    GET https://gas-v2.p1.awc.lotteryservices.net/api/v2/draw-games/draws/FANTASY%205/<id>

<id> is a per-game sequence number; /0 returns the next (OPEN) draw, so the latest drawn one is
its id - 1, and older draws are id - 2, id - 3, ... (one draw a day, so fetch(days) makes about
days + 1 requests, 1 per second).

prizeTiers[].name "5/5", "4/5", "3/5", "2/5" -> tierKeys "5", "4", "3", "2".
shareAmount is in cents and is already the $1 (base play) prize — unlike Cash 3/4 there is no
$0.50 play, so no doubling (see ga_shared.py docstring). shareCount = winners.
"2/5" is prizeType FREE_TICKET with shareAmount 0: stored as prize 1.0 (the $1 ticket's value,
as the payoutTable's basePrize does). A PARAMUTUEL tier with no winners (typically the 5/5
jackpot) is stored as prize None, winners 0.
Date = drawTime converted to America/New_York (same as ga_shared.draw_date_iso).
"""
from __future__ import annotations

import datetime as dt
import time
from zoneinfo import ZoneInfo

import requests

API = "https://gas-v2.p1.awc.lotteryservices.net/api/v2/draw-games/draws/FANTASY%205"
ESA_API_KEY = "pMI6ooicQ6aXCYY54xZyyNnyzfaKRp3LG"  # same public key as scripts/ga_shared.py
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json",
           "Referer": "https://www.galottery.com/en-us/winning-numbers.html",
           "x-esa-api-key": ESA_API_KEY}
GAME_ID = "ga-fantasy5"
TIER_KEYS = {"5/5": "5", "4/5": "4", "3/5": "3", "2/5": "2"}
EASTERN = ZoneInfo("America/New_York")
MAX_REQUESTS = 40


def _get(draw_id) -> dict | None:
    resp = requests.get(f"{API}/{draw_id}", headers=HEADERS, timeout=30)
    if resp.status_code == 204:
        return None
    resp.raise_for_status()
    return resp.json()


def parse(draw: dict) -> dict | None:
    if not draw.get("results") or not draw.get("drawTime"):
        return None  # not drawn yet
    date = dt.datetime.fromtimestamp(draw["drawTime"] / 1000, tz=EASTERN).date().isoformat()
    tiers = {}
    for t in draw.get("prizeTiers") or []:
        if t.get("drawType", "Regular") != "Regular":
            continue
        key = TIER_KEYS.get(t.get("name"))
        if not key:
            continue
        winners = t.get("shareCount")
        winners = int(winners) if winners is not None else None
        if t.get("prizeType") == "FREE_TICKET":
            prize = 1.0
        else:
            cents = t.get("shareAmount")
            prize = round(cents / 100, 2) if cents else None
        tiers[key] = {"prize": prize, "winners": winners}
    return {"date": date, "tiers": tiers} if tiers else None


def fetch(days: int) -> dict[str, list[dict]]:
    nxt = _get(0)
    if not nxt or not nxt.get("id"):
        raise RuntimeError("Georgia API /0 returned no next draw")
    cutoff = dt.date.today() - dt.timedelta(days=days)
    draw_id = int(nxt["id"]) - 1
    draws = []
    for _ in range(min(days + 2, MAX_REQUESTS)):
        time.sleep(1)
        d = _get(draw_id)
        draw_id -= 1
        if d is None:
            continue
        rec = parse(d)
        if rec is None:
            continue
        if rec["date"] < cutoff.isoformat():
            break
        draws.append(rec)
    return {GAME_ID: draws}
