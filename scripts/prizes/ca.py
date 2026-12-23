"""California per-draw prizes, from calottery.com's own API (the same data its "Past Winning
Numbers" pages show):

    https://www.calottery.com/api/DrawGameApi/DrawGamePastDrawResults/{drawGameId}/{page}/{pageSize}

page is 1-based, pageSize is at most 50 (larger values return PreviousDraws: null). The site serves
a fake maintenance page to non-browser User-Agents, so a browser UA is sent.

Each PreviousDraws[] row has DrawNumber, DrawDate ("2026-12-21T08:00:00": midnight Pacific
written as UTC, so its first 10 characters are the local draw date shown on the site and stored as
draw_date in data/california/*/latest.json) and Prizes{n: {PrizeTypeDescription, Count, Amount}}.
Count is the total number of winning plays (California-only games), recorded as winners. Amount is
recorded as-is, also when Count is 0 (the site then shows what one winner would have received, or
the advertised jackpot for the top tier).

Tier mapping (all amounts are for the game's base play, pickRule.price, no conversion needed):
- SuperLotto Plus ($1): "5 + Mega" -> 5+1, "5" -> 5+0, "4 + Mega" -> 4+1, "4" -> 4+0,
  "3 + Mega" -> 3+1, "3" -> 3+0, "2 + Mega" -> 2+1, "1 + Mega" -> 1+1, "Mega" -> 0+1.
- Powerball ($2) and Mega Millions ($5): California pays every tier pari-mutuel (calottery.com: "In
  California, ... prize amounts are pari-mutuel ... will differ from the fixed prizes shown on the
  ... website"), so the California amounts are stored apart from the national game, as
  powerball-california / mega-millions-california. Same descriptions as SuperLotto Plus with
  "Powerball" or "Mega" as the special ball. Mega Millions amounts are the base prize: each ticket's
  built-in 2x-10x multiplier applies to non-jackpot prizes on top (one per-tier amount cannot carry
  a per-ticket random multiplier).
- Fantasy 5 ($1): "Matched N of 5 numbers" -> N for N = 5, 4, 3. "Matched 2" (free play) has no tier.
- Daily 3 / Daily 4 ($1): "Straight" -> straight. "Box" is the $1 box prize for this draw's actual
  digit pattern, so it goes to the one box tier that pattern makes: Daily 3 pair -> box3way, all
  different -> box6way (triples have no box); Daily 4 three-same -> box4way, two pairs -> box6way,
  one pair -> box12way, all different -> box24way (four-same has no box). "Straight and Box" and
  "Box Only" (the split straight/box bet) have no tierKey and are skipped.
- Daily Derby ($2, the only play size; amounts are per $2 play): "Grand Prize" -> grandprize+1,
  "Trifecta" -> trifecta, "Exacta / RT" -> exacta-rt, "Exacta" -> exacta, "Win / RT" -> win-rt,
  "Win" -> win, "Race Time" -> racetime.

Daily 3 sessions: game 9 returns both daily draws with the same DrawDate. Draw numbers run
consecutively, midday then evening, so odd DrawNumber = evening and even = midday. Checked against
74 draws in data/california/daily-3/latest.json (session, date and digits all matched; e.g. 21337 =
THU OCT 8 2026 evening, 21336 = midday), and the liveMapping sessionFilter (field "session",
equals midday/evening) of ca-daily3-midday / ca-daily3-evening.
"""
from __future__ import annotations

import datetime as dt
import time
from collections import Counter
from zoneinfo import ZoneInfo

import requests

API = "https://www.calottery.com/api/DrawGameApi/DrawGamePastDrawResults/{gid}/{page}/{size}"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
TZ = ZoneInfo("America/Los_Angeles")
PAGE_SIZE = 50
MAX_PAGES = 4  # per game; Daily 3 needs 2 pages for 30 days

SUPERLOTTO = {"5 + Mega": "5+1", "5": "5+0", "4 + Mega": "4+1", "4": "4+0", "3 + Mega": "3+1",
              "3": "3+0", "2 + Mega": "2+1", "1 + Mega": "1+1", "Mega": "0+1"}
FANTASY5 = {"Matched 5 of 5 numbers": "5", "Matched 4 of 5 numbers": "4",
            "Matched 3 of 5 numbers": "3"}
POWERBALL = {"5 + Powerball": "5+1", "5": "5+0", "4 + Powerball": "4+1", "4": "4+0", "3 + Powerball": "3+1",
             "3": "3+0", "2 + Powerball": "2+1", "1 + Powerball": "1+1", "Powerball": "0+1"}
DERBY = {"Grand Prize": "grandprize+1", "Trifecta": "trifecta", "Exacta / RT": "exacta-rt",
         "Exacta": "exacta", "Win / RT": "win-rt", "Win": "win", "Race Time": "racetime"}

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


def _draws(gid: int, cutoff: str) -> list[dict]:
    out: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        rows = _get(API.format(gid=gid, page=page, size=PAGE_SIZE)).get("PreviousDraws") or []
        out.extend(r for r in rows if (r.get("DrawDate") or "")[:10] >= cutoff)
        if len(rows) < PAGE_SIZE or (rows[-1].get("DrawDate") or "")[:10] < cutoff:
            break
    return out


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _int(v):
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _digits(row: dict) -> list[str]:
    wn = row.get("WinningNumbers") or {}
    return [wn[k]["Number"] for k in sorted(wn, key=int)]


def _box_key(digits: list[str]) -> str | None:
    shape = tuple(sorted(Counter(digits).values(), reverse=True))
    return {(2, 1): "box3way", (1, 1, 1): "box6way",
            (3, 1): "box4way", (2, 2): "box6way", (2, 1, 1): "box12way",
            (1, 1, 1, 1): "box24way"}.get(shape)


def _tiers(row: dict, mapping: dict | None) -> dict:
    tiers = {}
    box = _box_key(_digits(row)) if mapping is None else None
    for p in (row.get("Prizes") or {}).values():
        desc = (p.get("PrizeTypeDescription") or "").strip()
        if mapping is None:  # Daily 3 / Daily 4
            key = "straight" if desc == "Straight" else (box if desc == "Box" else None)
        else:
            key = mapping.get(desc)
        if key:
            tiers[key] = {"prize": _num(p.get("Amount")), "winners": _int(p.get("Count"))}
    return tiers


def _entry(row: dict, mapping: dict | None) -> dict:
    return {"date": row["DrawDate"][:10], "tiers": _tiers(row, mapping)}


def fetch(days: int) -> dict[str, list[dict]]:
    cutoff = (dt.datetime.now(TZ).date() - dt.timedelta(days=days)).isoformat()
    result: dict[str, list[dict]] = {}
    for game_id, gid, mapping in (("ca-superlotto-plus", 8, SUPERLOTTO),
                                  ("ca-fantasy-5", 10, FANTASY5),
                                  ("ca-daily4", 14, None),
                                  ("ca-dailyderby", 11, DERBY),
                                  ("powerball-california", 12, POWERBALL),
                                  ("mega-millions-california", 15, SUPERLOTTO)):
        result[game_id] = [_entry(r, mapping) for r in _draws(gid, cutoff)]
    midday, evening = [], []
    for r in _draws(9, cutoff):
        (evening if int(r["DrawNumber"]) % 2 else midday).append(_entry(r, None))
    result["ca-daily3-midday"] = midday
    result["ca-daily3-evening"] = evening
    return result
