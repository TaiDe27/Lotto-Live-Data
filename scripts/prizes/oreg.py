"""Oregon Megabucks (or-megabucks) per-draw prizes from the Oregon Lottery's own API.

Source: GET https://api2.oregonlottery.org/drawresults/ByDrawDate?gameSelector=mb
            &startingDate=YYYY-MM-DD&endingDate=YYYY-MM-DD
with the public `Ocp-Apim-Subscription-Key` header that scripts/or_scraper.py uses (embedded in
oregonlottery.org's own homepage). One request covers the whole window.

Slot layout of ShareAmounts / OregonShareCounts / OutsideShareCounts (verified: slot 0 is always
exactly 4 x slot 1 and slot 2 is 4 x slot 3, matching "Plus Kicker Prizes: Prize Times 4!";
slots 4/5 are $4/$1, the Match 3 free ticket with/without Kicker):
    [0] Match 5 + Kicker   [1] Match 5   [2] Match 4 + Kicker   [3] Match 4
    [4] Match 3 + Kicker   [5] Match 3   [6..15] unused (always 0)
We store the base-play ($1, no Kicker) amount, so tier "5" = slot 1, "4" = slot 3, "3" = slot 5.
The Kicker slots are not modeled as tiers; their winners are still winners of that match count,
so `winners` = Oregon + outside counts of the base slot plus its Kicker slot (all tickets that
matched that many numbers).
Tier "6" (jackpot): prize = JackpotShareAmount (per winning ticket) when the jackpot was won,
else prize None and winners 0 (the API then repeats the advertised jackpot, not a payout).
Date = DrawDateTime's date (Pacific local time, as oregonlottery.org shows it).
"""
from __future__ import annotations

import datetime as dt

import requests

URL = "https://api2.oregonlottery.org/drawresults/ByDrawDate"
SUBSCRIPTION_KEY = "683ab88d339c4b22b2b276e3c2713809"  # same public key as scripts/or_scraper.py
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
GAME_ID = "or-megabucks"
# tierKey -> (base slot, kicker slot)
SLOTS = {"5": (1, 0), "4": (3, 2), "3": (5, 4)}


def _count(draw: dict, i: int) -> int:
    total = 0
    for key in ("OregonShareCounts", "OutsideShareCounts"):
        arr = draw.get(key) or []
        if i < len(arr) and arr[i] is not None:
            total += int(arr[i])
    return total


def parse(draw: dict) -> dict | None:
    if draw.get("DrawIsFinal") is False:
        return None
    date = (draw.get("DrawDateTime") or "")[:10]
    amounts = draw.get("ShareAmounts") or []
    if not date or len(amounts) < 6:
        return None
    tiers: dict = {}
    jp_winners = int(draw.get("OregonJackpotWinners") or 0) + int(draw.get("OutsideJackpotWinners") or 0)
    share = draw.get("JackpotShareAmount")
    tiers["6"] = {"prize": float(share) if jp_winners and share else None, "winners": jp_winners}
    for key, (base, kicker) in SLOTS.items():
        amt = amounts[base]
        tiers[key] = {"prize": float(amt) if amt else None,
                      "winners": _count(draw, base) + _count(draw, kicker)}
    return {"date": date, "tiers": tiers}


def fetch(days: int) -> dict[str, list[dict]]:
    today = dt.date.today()
    start = today - dt.timedelta(days=days)
    resp = requests.get(
        URL,
        params={"gameSelector": "mb", "startingDate": start.isoformat(),
                "endingDate": (today + dt.timedelta(days=1)).isoformat()},
        headers={"User-Agent": USER_AGENT, "Ocp-Apim-Subscription-Key": SUBSCRIPTION_KEY,
                 "Accept": "application/json"},
        timeout=45,
    )
    resp.raise_for_status()
    data = resp.json()
    draws = [d for d in (parse(x) for x in (data if isinstance(data, list) else [])) if d]
    return {GAME_ID: draws}
