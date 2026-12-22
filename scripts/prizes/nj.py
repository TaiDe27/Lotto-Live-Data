"""New Jersey Pick-6 (nj-pick6) and Pick-6 Double Play (nj-pick6-double-play) per-draw prizes from
njlottery.com (New Jersey Lottery's official site; robots.txt: "Allow: /").

Source: the JSON API the site's own winning-numbers page (/en-us/drawgames/pick6lotto.html, script
/etc/designs/portal/winningnumbers.*.js) calls:

    https://www.njlottery.com/api/v1/draw-games/draws/page?status=CLOSED&game-names=Pick%206
        &date-from=<epoch ms>&date-to=<epoch ms>&size=1000&page=0

One request returns every draw in the window. Each draw carries both the Regular and the
Double Play results and a "prizeTiers" list: {"name", "drawType", "shareCount", "shareAmount",
"prizeType"}.

Mapping (drawType, name -> gameId, tierKey):
    Regular     "6/6 ANNU" -> nj-pick6 "6" (jackpot, annuity value; only when won)
    Regular     "5/6"      -> nj-pick6 "5"
    Regular     "4/6"      -> nj-pick6 "4"
    Regular     "3/6"      -> nj-pick6 "3" (fixed $2)
    Double Play "6/6 DP"   -> nj-pick6-double-play "6"
    Double Play "5/6 DP"   -> nj-pick6-double-play "5"
    Double Play "4/6 DP"   -> nj-pick6-double-play "4"
    Double Play "3/6 DP"   -> nj-pick6-double-play "3" (fixed $3)
"6/6 CASH" (the jackpot's cash option) is not a tier of ours and is skipped.

Conversions:
- shareAmount is in cents per winning play: 353600 -> 3536.0. It is the amount for the base play
  (pickRule.price: $2 Pick-6, $1 Double Play); this is confirmed by the fixed tiers coming back as
  200 (Pick-6 3/6 = $2) and 300 (Double Play 3/6 = $3), the published fixed prizes.
- shareCount is the number of winning plays.
- shareAmount 0 (pari-mutuel tier nobody won, incl. an unwon jackpot) becomes prize None; the
  winners count (0) is kept.

Dates: drawTime is midnight America/New_York of the draw day (draws are Monday/Thursday
evenings), so the local date of drawTime is the draw date. Checked against
data/new-jersey/pick6/latest.json and pick6-double-play/latest.json (2026-11-14 and 2026-11-16
numbers match).
"""
from __future__ import annotations

import datetime as dt
import time
from zoneinfo import ZoneInfo

import requests

URL = "https://www.njlottery.com/api/v1/draw-games/draws/page"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
TZ = ZoneInfo("America/New_York")
TIERS = {
    ("regular", "6/6 annu"): ("nj-pick6", "6"),
    ("regular", "5/6"): ("nj-pick6", "5"),
    ("regular", "4/6"): ("nj-pick6", "4"),
    ("regular", "3/6"): ("nj-pick6", "3"),
    ("double play", "6/6 dp"): ("nj-pick6-double-play", "6"),
    ("double play", "5/6 dp"): ("nj-pick6-double-play", "5"),
    ("double play", "4/6 dp"): ("nj-pick6-double-play", "4"),
    ("double play", "3/6 dp"): ("nj-pick6-double-play", "3"),
}


def parse_draw(draw: dict) -> tuple[str, dict[str, dict]]:
    date = dt.datetime.fromtimestamp(draw["drawTime"] / 1000, TZ).date().isoformat()
    out: dict[str, dict] = {}
    for tier in draw.get("prizeTiers") or []:
        key = ((tier.get("drawType") or "").strip().lower(), (tier.get("name") or "").strip().lower())
        target = TIERS.get(key)
        if target is None:
            continue
        game_id, tier_key = target
        amount = tier.get("shareAmount")
        count = tier.get("shareCount")
        prize = round(amount / 100, 2) if isinstance(amount, (int, float)) and amount > 0 else None
        out.setdefault(game_id, {})[tier_key] = {
            "prize": prize,
            "winners": int(count) if isinstance(count, (int, float)) else None,
        }
    return date, out


def fetch(days: int) -> dict[str, list[dict]]:
    now = dt.datetime.now(TZ)
    start = (now - dt.timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    params = {
        "status": "CLOSED", "game-names": "Pick 6",
        "date-from": int(start.timestamp() * 1000), "date-to": int(now.timestamp() * 1000),
        "size": 1000, "page": 0,
    }
    r = requests.get(URL, params=params, headers={"User-Agent": UA, "Accept": "application/json"},
                     timeout=45)
    r.raise_for_status()
    time.sleep(1)
    result: dict[str, list[dict]] = {"nj-pick6": [], "nj-pick6-double-play": []}
    for draw in r.json().get("draws") or []:
        if draw.get("status") != "CLOSED" or not draw.get("drawTime"):
            continue
        date, games = parse_draw(draw)
        for game_id, tiers in games.items():
            if tiers:
                result[game_id].append({"date": date, "tiers": tiers})
    for draws in result.values():
        draws.sort(key=lambda d: d["date"], reverse=True)
    return result
