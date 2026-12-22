"""Florida per-draw prizes from floridalottery.com's own API host (the one
scripts/fl_draw_games_scraper.py uses for getLatestDrawGames):
fl-fantasy5-midday, fl-fantasy5-evening, fl-jackpot-triple-play.

    GET https://apim-website-prod-eastus.azure-api.net/drawgamesapp/getDrawGameTiersHistory
        ?id=<apiId>&startDate=D-MMM-YYYY&endDate=D-MMM-YYYY       (headers x-partner: web, Referer)

This is the past-draws endpoint floridalottery.com's own winning-numbers page calls (found in its
Vue bundle: `tiers:(e,t)=>get(e,"/drawgamesapp/getDrawGameTiersHistory",...)`, dates formatted
"D-MMM-YYYY" upper-case). apiId 113 = FANTASY 5 (both sessions, told apart by DrawType
"MIDDAY"/"EVENING"), 23 = JACKPOT TRIPLE PLAY. One request per game covers the whole window.
Each row: DrawDate "MM/DD/YYYY 12:00:00 AM" (Florida local date), Tiers[] {PrizeLevel,
PrizeAmount, Winners}.

Tier mapping: "5-of-5"/"4-of-5"/"3-of-5"/"2-of-5" -> "5"/"4"/"3"/"2" (Fantasy 5),
"6-of-6"/"5-of-6"/"4-of-6"/"3-of-6" -> "6"/"5"/"4"/"3" (Jackpot Triple Play). JTP's "Combo4..10+"
rows (the Combo-play add-on) are not modeled and are skipped.
PrizeAmount is either a plain number string ("534.5") = $ per winning play, "Free Ticket" (stored
as 1.0, the $1 play's value), or a text jackpot ("$1.35 Million"). Fantasy 5's base play is $1;
JTP's $1 play buys three lines and prizes are per winning line, so no conversion either way.
JTP 6-of-6 is a text amount that is the whole jackpot (every 2025-26 hit had 1 winner and the
amount equals the advertised jackpot), so prize = amount / winners. Fantasy 5's 5-of-5 is numeric
and already per winner (12/15/2026 evening: 2 winners x $49,709.89 vs ~$100k single-winner draws).
With no winner the jackpot tier is stored as prize None, winners 0 (Fantasy 5 shows "0" - it rolls
down to the lower tiers).
"""
from __future__ import annotations

import datetime as dt
import re
import time

import requests

URL = "https://apim-website-prod-eastus.azure-api.net/drawgamesapp/getDrawGameTiersHistory"
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
HEADERS = {"User-Agent": USER_AGENT, "x-partner": "web",
           "Referer": "https://floridalottery.com/", "Accept": "application/json"}
F5_TIERS = {"5-of-5": "5", "4-of-5": "4", "3-of-5": "3", "2-of-5": "2"}
JTP_TIERS = {"6-of-6": "6", "5-of-6": "5", "4-of-6": "4", "3-of-6": "3"}
F5_SESSIONS = {"MIDDAY": "fl-fantasy5-midday", "EVENING": "fl-fantasy5-evening"}


def _api_date(d: dt.date) -> str:
    return f"{d.day}-{d.strftime('%b').upper()}-{d.year}"


def _amount(raw) -> float | None:
    s = str(raw or "").strip()
    if not s:
        return None
    if s.lower() == "free ticket":
        return 1.0
    m = re.search(r"([\d,]+(?:\.\d+)?)\s*(Million|Billion)?", s, re.I)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    unit = (m.group(2) or "").lower()
    return v * (1e6 if unit == "million" else 1e9 if unit == "billion" else 1)


def parse(row: dict, labels: dict, jackpot_key: str) -> dict | None:
    try:
        date = dt.datetime.strptime(row["DrawDate"].split(" ")[0], "%m/%d/%Y").date().isoformat()
    except (KeyError, ValueError):
        return None
    tiers = {}
    for t in row.get("Tiers") or []:
        key = labels.get(t.get("PrizeLevel"))
        if not key:
            continue
        winners = t.get("Winners")
        winners = int(winners) if winners is not None else None
        amount = _amount(t.get("PrizeAmount"))
        if key == jackpot_key and str(t.get("PrizeAmount", "")).strip().startswith("$"):
            # text jackpot ("$1.35 Million") = whole jackpot, shared by the winners
            prize = round(amount / winners, 2) if amount and winners else None
        elif key == jackpot_key and not winners:
            prize = None
        else:
            prize = amount if amount else None
        tiers[key] = {"prize": prize, "winners": winners}
    return {"date": date, "tiers": tiers} if tiers else None


def _history(api_id: int, start: dt.date, end: dt.date) -> list:
    resp = requests.get(URL, params={"id": api_id, "startDate": _api_date(start), "endDate": _api_date(end)},
                        headers=HEADERS, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, list) else []


def fetch(days: int) -> dict[str, list[dict]]:
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    out: dict[str, list[dict]] = {"fl-fantasy5-midday": [], "fl-fantasy5-evening": [],
                                  "fl-jackpot-triple-play": []}
    for row in _history(113, start, end):
        game_id = F5_SESSIONS.get(str(row.get("DrawType", "")).upper())
        rec = parse(row, F5_TIERS, "5") if game_id else None
        if rec:
            out[game_id].append(rec)
    time.sleep(1)
    for row in _history(23, start, end):
        rec = parse(row, JTP_TIERS, "6")
        if rec:
            out["fl-jackpot-triple-play"].append(rec)
    for draws in out.values():
        draws.sort(key=lambda r: r["date"], reverse=True)
    return out
