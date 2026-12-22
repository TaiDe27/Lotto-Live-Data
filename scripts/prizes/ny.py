"""New York per-draw prizes, from nylottery.ny.gov's own API (the data behind its winning-numbers
pages):

    https://nylottery.ny.gov/drupal-api/api/v2/winning_numbers?_format=json&nid={nid}&page={N}

nid 26 = Lotto, nid 36 = Take 5; page is 0-based, 25 rows per page, newest first. Each row has
"date" (the local New York draw date, the same value as draw_date in data/new-york/*/latest.json;
checked for Lotto 2026-11-18/14/11) and local_winners[] {prize_levels, prize_amount, prize_winners}.

Tier mapping (amounts are per play at the game's base price, pickRule.price, no conversion):
- Lotto ($0.50 per play; a $1 ticket is two plays and the site's amounts are per play, e.g. Fifth =
  $1): Jackpot -> 6+0, Second -> 5+1, Third -> 5+0, Fourth -> 4+0, Fifth -> 3+0.
- Take 5 ($1): First -> 5, Second -> 4, Third -> 3. Fourth ("FREE PLAY") has no tierKey.
When a tier has no winners the site gives prize_amount "0"; that is stored as prize None
(no amount was paid), with winners 0.

Winners: the field is called local_winners, but Lotto and Take 5 are sold only in New York (no
multi-state pool), and the API has a separate national_winners list (empty for both) used for
multi-state games, so prize_winners is the total number of winning plays and is recorded.

Take 5 sessions: each date has two rows; draw_time is "Midday" or "Evening" (the evening row also
has the higher draw_number, e.g. 2026-12-21: 12826 Midday, 12827 Evening). Rows are routed to
ny-take5-midday / ny-take5-evening by draw_time, falling back to draw_number parity (even = midday)
if draw_time is ever blank.
"""
from __future__ import annotations

import datetime as dt
import time
from zoneinfo import ZoneInfo

import requests

API = "https://nylottery.ny.gov/drupal-api/api/v2/winning_numbers?_format=json&nid={nid}&page={page}"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
TZ = ZoneInfo("America/New_York")
MAX_PAGES = 6

LOTTO = {"Jackpot": "6+0", "Second": "5+1", "Third": "5+0", "Fourth": "4+0", "Fifth": "3+0"}
TAKE5 = {"First": "5", "Second": "4", "Third": "3"}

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


def _rows(nid: int, cutoff: str) -> list[dict]:
    out: list[dict] = []
    for page in range(MAX_PAGES):
        data = _get(API.format(nid=nid, page=page))
        rows = data.get("rows") or []
        out.extend(r for r in rows if (r.get("date") or "") >= cutoff)
        total_pages = int((data.get("pager") or {}).get("total_pages") or 0)
        if not rows or rows[-1].get("date", "") < cutoff or page + 1 >= total_pages:
            break
    return out


def _amount(v):
    try:
        return float(str(v).replace("$", "").replace(",", ""))
    except (TypeError, ValueError):
        return None


def _entry(row: dict, mapping: dict) -> dict:
    tiers = {}
    for lw in row.get("local_winners") or []:
        key = mapping.get((lw.get("prize_levels") or "").strip())
        if not key:
            continue
        winners = lw.get("prize_winners")
        winners = int(winners) if isinstance(winners, (int, str)) and str(winners).isdigit() else None
        prize = _amount(lw.get("prize_amount"))
        if not prize:  # "0" when nobody won the tier
            prize = None
        tiers[key] = {"prize": prize, "winners": winners}
    return {"date": row["date"], "tiers": tiers}


def _is_evening(row: dict) -> bool:
    t = (row.get("draw_time") or "").strip().lower()
    if t in ("midday", "evening"):
        return t == "evening"
    return int(row.get("draw_number") or 0) % 2 == 1


def fetch(days: int) -> dict[str, list[dict]]:
    cutoff = (dt.datetime.now(TZ).date() - dt.timedelta(days=days)).isoformat()
    result = {"ny-lotto": [_entry(r, LOTTO) for r in _rows(26, cutoff)]}
    midday, evening = [], []
    for r in _rows(36, cutoff):
        (evening if _is_evening(r) else midday).append(_entry(r, TAKE5))
    result["ny-take5-midday"] = midday
    result["ny-take5-evening"] = evening
    return result
