"""Tennessee Cash (tn-cash) per-draw prizes from lottery.net (approved by the owner for Tennessee).

Draw list: https://www.lottery.net/tennessee/cash/numbers (links to the last ~30 days of draws as
/tennessee/cash/numbers/MM-DD-YYYY). When the window reaches further back than that list, the
year archive https://www.lottery.net/tennessee/cash/numbers/YYYY is read for the older dates.
Each draw page has a payout table "Numbers Matched | Payout Amount | Winners"; one request per
draw (~13 draws per 30 days, 1 s apart).

Mapping (row label -> tierKey):
    "Match 5 + Cash Ball" -> "5+1" (jackpot)   "Match 5" -> "5+0"
    "Match 4 + Cash Ball" -> "4+1"             "Match 4" -> "4+0"
    "Match 3 + Cash Ball" -> "3+1"             "Match 3" -> "3+0"
    "Match 2 + Cash Ball" -> "2+1"
"Match 2" (no prize, always $0.00) and the "Totals" row are not tiers of ours and are skipped.

Conversions:
- Payout Amount is already per winning $1 base play (pickRule.price = 1): "$208.00" -> 208.0;
  winners "1,154" -> 1154.
- A $0.00 payout (shown for pari-mutuel tiers nobody won) becomes prize None.
- The jackpot row shows the advertised jackpot (with "Roll (Nx)" when nobody won); that amount is
  stored as the 5+1 prize as displayed.

Dates are the draw dates lottery.net shows (Central time), matching
data/tennessee/cash/latest.json's draw_date.
"""
from __future__ import annotations

import datetime as dt
import html
import re
import time

import requests

BASE = "https://www.lottery.net/tennessee/cash/numbers"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
GAME_ID = "tn-cash"
TIER_KEYS = {
    "match 5 + cash ball": "5+1", "match 5": "5+0",
    "match 4 + cash ball": "4+1", "match 4": "4+0",
    "match 3 + cash ball": "3+1", "match 3": "3+0",
    "match 2 + cash ball": "2+1",
}
MAX_DRAW_PAGES = 36

LINK_RE = re.compile(r'href="/tennessee/cash/numbers/(\d{2})-(\d{2})-(\d{4})"')
TABLE_RE = re.compile(r'<table[^>]*>(?:(?!</table>).)*?Numbers Matched.*?</table>', re.S | re.I)
ROW_RE = re.compile(r'<tr[^>]*>(.*?)</tr>', re.S)
CELL_RE = re.compile(r'<td[^>]*>(.*?)</td>', re.S)


def _get(session: requests.Session, url: str) -> str:
    r = session.get(url, headers={"User-Agent": UA}, timeout=45)
    r.raise_for_status()
    time.sleep(1)
    return r.text


def _text(cell: str) -> str:
    cell = re.sub(r'<span class="rollover">.*?</span>', " ", cell, flags=re.S)
    cell = re.sub(r"<[^>]+>", " ", cell)
    return re.sub(r"\s+", " ", html.unescape(cell)).strip()


def _dates(page: str) -> set[dt.date]:
    return {dt.date(int(y), int(m), int(d)) for m, d, y in LINK_RE.findall(page)}


def parse_draw(page: str) -> dict:
    m = TABLE_RE.search(page)
    if not m:
        return {}
    tiers = {}
    for row in ROW_RE.findall(m.group(0)):
        cells = [_text(c) for c in CELL_RE.findall(row)]
        if len(cells) < 3:
            continue
        key = TIER_KEYS.get(cells[0].lower())
        if key is None:
            continue
        amount = cells[1].replace("$", "").replace(",", "").strip()
        try:
            prize = float(amount)
        except ValueError:
            prize = None
        if prize == 0:
            prize = None
        w = cells[2].replace(",", "").strip()
        tiers[key] = {"prize": prize, "winners": int(w) if w.isdigit() else None}
    return tiers


def fetch(days: int) -> dict[str, list[dict]]:
    today = dt.date.today()
    start = today - dt.timedelta(days=days)
    s = requests.Session()
    dates = _dates(_get(s, BASE))
    if not dates:
        raise RuntimeError("no Tennessee Cash draw links found on lottery.net")
    if min(dates) > start:  # window older than the recent list: read the year archives too
        for year in range(start.year, min(dates).year + 1):
            try:
                dates |= _dates(_get(s, f"{BASE}/{year}"))
            except requests.RequestException:
                pass
    wanted = sorted((d for d in dates if start <= d <= today), reverse=True)[:MAX_DRAW_PAGES]
    draws = []
    for d in wanted:
        try:
            tiers = parse_draw(_get(s, f"{BASE}/{d:%m-%d-%Y}"))
        except requests.RequestException as err:
            print(f"::warning::tn-cash {d}: {err}")
            continue
        if tiers:
            draws.append({"date": d.isoformat(), "tiers": tiers})
    return {GAME_ID: draws}
