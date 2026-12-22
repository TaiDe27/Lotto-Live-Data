"""Louisiana Lotto (la-lotto) per-draw prizes from the Louisiana Lottery's own site.

Source (official, approved by the owner): https://louisianalottery.com/winning-numbers/ — one
page request. It lists the last ~20 Lotto draws (about 10 weeks); each draw row
(<span id="YYYY-MM-DD">) is followed by a "Winners in Louisiana" table (div#section-lottoN) with
rows "Lotto numbers: 1 through N | Winners | Prize".

Mapping ("Lotto numbers: 1 through N" -> tierKey):
    6 -> "6" (jackpot), 5 -> "5", 4 -> "4", 3 -> "3"

Conversions:
- Prizes are per winning $1 ticket (pickRule.price = 1); the site already shows per-ticket
  amounts, so "$1,000" -> 1000.0. Winners "5,142" -> 5142.
- The jackpot row's Prize cell just says "Jackpot". Its prize is taken from the same draw's
  "Jackpot" column (advertised jackpot, e.g. "$1,400,000"): divided by the number of winners when
  there are winners, the full advertised amount when nobody won (what a winner would have won).
  It is the advertised (annuity-style) figure, not a cash value.
- Any non-numeric prize cell other than "Jackpot" becomes prize None.

Dates are the draw dates the page shows (Louisiana local time), matching
data/louisiana/lotto/latest.json's draw_date.
"""
from __future__ import annotations

import datetime as dt
import html
import re

import requests

URL = "https://louisianalottery.com/winning-numbers/"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
GAME_ID = "la-lotto"
TIER_KEYS = {"6": "6", "5": "5", "4": "4", "3": "3"}

DATE_RE = re.compile(r'<span id="(\d{4}-\d{2}-\d{2})">')
SECTION_RE = re.compile(r'<div id="section-lotto\d+"')
JACKPOT_RE = re.compile(r'winning-numbers__jackpot__total">\s*([^<]+?)\s*<')
ROW_RE = re.compile(
    r'Lotto numbers:\s*1 through (\d+)\s*</span>.*?</div>\s*</td>\s*'
    r'<td>\s*([^<]*?)\s*</td>\s*<td>\s*([^<]*?)\s*</td>', re.S)


def _money(text: str) -> float | None:
    t = html.unescape(text).replace("$", "").replace(",", "").strip()
    try:
        return float(t)
    except ValueError:
        return None


def _int(text: str) -> int | None:
    t = html.unescape(text).replace(",", "").strip()
    return int(t) if t.isdigit() else None


def parse(page: str) -> list[dict]:
    draws = []
    for m in SECTION_RE.finditer(page):
        head = page[:m.start()]
        dates = list(DATE_RE.finditer(head))
        if not dates:
            continue
        last = dates[-1]
        date = last.group(1)
        jm = JACKPOT_RE.search(page, last.end(), m.start())
        jackpot = _money(jm.group(1)) if jm else None
        end = page.find("</table>", m.end())
        body = page[m.end():end if end != -1 else None]
        tiers = {}
        for n, winners_s, prize_s in ROW_RE.findall(body):
            key = TIER_KEYS.get(n)
            if key is None:
                continue
            winners = _int(winners_s)
            prize = _money(prize_s)
            if prize is None and prize_s.strip().lower() == "jackpot" and jackpot is not None:
                prize = round(jackpot / winners, 2) if winners else jackpot
            tiers[key] = {"prize": prize, "winners": winners}
        if tiers:
            draws.append({"date": date, "tiers": tiers})
    return draws


def fetch(days: int) -> dict[str, list[dict]]:
    r = requests.get(URL, headers={"User-Agent": UA}, timeout=45)
    r.raise_for_status()
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    parsed = parse(r.text)
    if not parsed:
        raise RuntimeError("no Lotto draws parsed from louisianalottery.com/winning-numbers/")
    seen = {}
    for d in parsed:
        if d["date"] >= cutoff:
            seen.setdefault(d["date"], d)
    return {GAME_ID: sorted(seen.values(), key=lambda d: d["date"], reverse=True)}
