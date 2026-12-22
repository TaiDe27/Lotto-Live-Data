"""Texas per-draw prizes from texaslottery.com's own draw detail pages:
tx-lotto-texas and tx-texas-two-step.

Each game's Winning_Numbers/index.html (current year) lists draws newest first, each linking to a
details.html_<id>.html page whose table has 'Number Correct', 'Prize Amount', 'Total Winners'
(Lotto Texas also has 'Total Prize w/Extra!' / 'Total Winners who chose Extra!' columns, which are
ignored: we store the base $1 play). The draw date is read from the page's
"Winning Numbers for MM/DD/YYYY were:" heading (Central local date, as the site shows it).
If the window reaches into the previous year, that year's index page (from the year <select>)
is read too. Requests: 1-2 index pages + one detail page per draw, 1 per second.

Tier mapping:
  Lotto Texas   "6 of 6"/"5 of 6"/"4 of 6"/"3 of 6" -> "6"/"5"/"4"/"3"  ("2 of 6" is Extra!-only, N/A)
  Two Step      "4 of 4 w/Bonus" -> "4+1", "4 of 4" -> "4+0", "3 of 4 w/Bonus" -> "3+1",
                "3 of 4" -> "3+0", "2 of 4 w/Bonus" -> "2+1", "1 of 4 w/Bonus" -> "1+1",
                "0 of 4 w/Bonus" -> "0+1"
Jackpot row: when nobody won, the page shows the estimated jackpot and 'Roll' as winners -> stored
as prize None, winners 0. When won, the row's amount is the whole (annuity) jackpot — e.g. Two Step
12/21/2026 "$1,350,000" with 2 winners, the same figure as the index's Estimated Jackpot — so the
per-ticket prize stored is amount / winners (annuity value, not cash).
"""
from __future__ import annotations

import datetime as dt
import html
import re
import time

import requests

BASE = "https://www.texaslottery.com"
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
GAMES = {
    "tx-lotto-texas": ("Lotto_Texas", {"6 of 6": "6", "5 of 6": "5", "4 of 6": "4", "3 of 6": "3"}, "6"),
    "tx-texas-two-step": ("Texas_Two_Step", {
        "4 of 4 w/Bonus": "4+1", "4 of 4": "4+0", "3 of 4 w/Bonus": "3+1", "3 of 4": "3+0",
        "2 of 4 w/Bonus": "2+1", "1 of 4 w/Bonus": "1+1", "0 of 4 w/Bonus": "0+1"}, "4+1"),
}
MAX_DETAIL_PAGES = 18  # per game; Lotto Texas draws 3x/week, Two Step 2x/week


def _get(path: str) -> str:
    time.sleep(1)
    resp = requests.get(BASE + path if path.startswith("/") else path,
                        headers={"User-Agent": USER_AGENT}, timeout=45)
    resp.raise_for_status()
    return resp.text


def _text(cell: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cell))).strip()


def _money(s: str) -> float | None:
    m = re.search(r"\$([\d,]+(?:\.\d+)?)\s*(Million|Billion)?", s, re.I)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    unit = (m.group(2) or "").lower()
    return v * (1e6 if unit == "million" else 1e9 if unit == "billion" else 1)


def _int(s: str) -> int | None:
    s = s.replace(",", "").strip()
    if s.lower() == "roll":
        return 0
    return int(s) if s.isdigit() else None


def _index_links(folder: str, cutoff: dt.date) -> list[tuple[dt.date, str]]:
    index_path = f"/export/sites/lottery/Games/{folder}/Winning_Numbers/index.html"
    page = _get(index_path)
    pages = [page]
    if cutoff.year < dt.date.today().year:
        m = re.search(r'<option value="([^"]+)"\s*>\s*%d\s*</option>' % cutoff.year, page)
        if m:
            pages.append(_get(m.group(1)))
    links = []
    for p in pages:
        for href, d in re.findall(r'href="([^"]*details\.html_\d+\.html)"[^>]*>\s*(\d\d/\d\d/\d{4})', p):
            date = dt.datetime.strptime(d, "%m/%d/%Y").date()
            if date >= cutoff:
                links.append((date, href))
    seen, out = set(), []
    for date, href in sorted(links, reverse=True):
        if href not in seen:
            seen.add(href)
            out.append((date, href))
    return out


def parse_detail(page: str, labels: dict, jackpot_key: str) -> dict | None:
    m = re.search(r"Winning\s+Numbers\s+for\s+(\d\d/\d\d/\d{4})", page)
    if not m:
        return None
    date = dt.datetime.strptime(m.group(1), "%m/%d/%Y").date().isoformat()
    i = page.find("Number Correct")
    if i < 0:
        return None
    table = page[i:page.find("</table>", i)]
    tiers = {}
    for row in re.findall(r"<tr>(.*?)</tr>", table, re.S):
        cells = [_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 3 or cells[0] not in labels:
            continue
        key = labels[cells[0]]
        amount, winners = _money(cells[1]), _int(cells[2])
        if key == jackpot_key:
            prize = round(amount / winners, 2) if amount and winners else None
        else:
            prize = amount
        tiers[key] = {"prize": prize, "winners": winners}
    return {"date": date, "tiers": tiers} if tiers else None


def fetch(days: int) -> dict[str, list[dict]]:
    cutoff = dt.date.today() - dt.timedelta(days=days)
    out = {}
    for game_id, (folder, labels, jackpot_key) in GAMES.items():
        draws = []
        for _date, href in _index_links(folder, cutoff)[:MAX_DETAIL_PAGES]:
            try:
                rec = parse_detail(_get(href), labels, jackpot_key)
            except requests.RequestException as err:  # one slow page must not drop the rest
                print(f"tx: skipped {href}: {type(err).__name__}")
                continue
            if rec:
                draws.append(rec)
        out[game_id] = draws
    return out
