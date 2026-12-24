"""Virginia Lottery own-games scraper.

Source: valottery.com's own `/api/v1/downloadall?gameId=<id>` endpoint - a plain-text,
semicolon-delimited full-history export, found via the user's own browser devtools (the
`gameId` query params themselves came from `data-game-id`/`downloadall?gameId=` attributes
embedded in each game's own `/data/draw-games/<slug>` page, cross-referenced this session) and
re-verified with a plain `requests.get` (HTTP 200, no auth needed). Unlike most other states'
sources, this single endpoint returns the FULL published history per game (thousands of lines
back to ~2015), not just the latest draw - this scraper only keeps the newest `MAX_HISTORY`.

Game IDs (confirmed this session from each game's own page):
  1030 Cash 5 with EZ Match   1070 Bank a Million   1050 Pick 3 with FIREBALL
  1040 Pick 4 with FIREBALL   1035 Pick 5 with FIREBALL   40 Cash Pop

Confirmed real mechanics (from each game's own `/data/draw-games/<slug>` how-to-play text):
  - Cash 5: 5 of 1-45, $1/play, nightly 11pm ET. EZ Match is a separate instant-win add-on not
    computable from the public draw feed (same class as other states' EZ Match/Cash Pop-style
    add-ons) - not modeled.
  - Bank a Million: 6 of 1-40 plus a separately-drawn Bonus Ball (not player-chosen). Real wager
    can be split across prize tiers ($2 single play / two $1 plays / four 50-cent plays, each with
    a different capped top prize) - this app models only the standard $2 single-play prize tier;
    the wager-split variants are out of scope (same "not modeled" class as other states' split-
    wager options).
  - Pick 3/4/5 with FIREBALL: Day AND Night drawings every day, each digit game modeled as two
    separate sessions of the existing Fireball-addon mechanic (same `positionalDigitsWithAddOn`
    kind already used for IN/NJ/IL/CT/MO's Pick 3/4). Pick 5 is a genuinely 5-digit game (00000-
    99999) - VA is this project's first Pick 5.
  - Cash Pop: 5 real sessions/day (Coffee Break 9am, Lunch Break 12pm, Rush Hour 5pm, Prime Time
    9pm, After Hours 11:59pm ET, all confirmed from the game's own page) - same few-session-per-day
    mechanic as IN/ME/MD/MS/MO/NC's Cash POP (`membershipPick`), well within the project's standing
    <=10-draws/day cutoff.
"""
import datetime as dt
import json
import logging
import re
import time
from pathlib import Path
from typing import Optional

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("va_scraper")

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
HEADERS = {"User-Agent": UA}
DOWNLOAD_URL = "https://www.valottery.com/api/v1/downloadall"
OUTPUT_DIR = Path("data") / "virginia"
MAX_HISTORY = 100


def fetch_lines(game_id: int) -> list[str]:
    r = requests.get(DOWNLOAD_URL, headers=HEADERS, params={"gameId": game_id}, timeout=20)
    r.raise_for_status()
    lines = r.text.splitlines()
    return [ln.strip() for ln in lines if ln.strip() and ";" in ln]


def mdy_to_iso(mdy: str) -> str:
    m, d, y = mdy.split("/")
    return f"{int(y):04d}-{int(m):02d}-{int(d):02d}"


def _next_pick_draw(draw_date: str, session: str) -> tuple[str, str]:
    """Pick 3/4/5's day+night cards show a shared `next-drawing-date` HTML field on
    valottery.com's live page, not a separate structured field per session - but each
    game's own `/data/draw-games/<slug>` how-to-play text confirms, in plain English,
    a FIXED daily schedule with no skipped days: 'Day drawing: Daily at 1:59 p.m. ET.'
    / 'Night drawing: Daily at 11 p.m. ET.' (verified this session directly against
    pick3/pick4/pick5's own pages - identical wording/times on all three). Since the
    schedule never varies, the draw immediately following any given result is a pure
    function of that result's own (draw_date, session) - never real wall-clock time -
    so this needs no datetime.now()/zoneinfo at all: day -> night same date, night ->
    day the following date."""
    if session == "day":
        return draw_date, "night"
    next_date = dt.date.fromisoformat(draw_date) + dt.timedelta(days=1)
    return next_date.isoformat(), "day"


def save(subdir: str, entries: list[dict]):
    out_dir = OUTPUT_DIR / subdir
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "latest.json"
    out_path.write_text(json.dumps(entries[:MAX_HISTORY], ensure_ascii=False, indent=2))
    log.info("saved %s (%d entries)", out_path, min(len(entries), MAX_HISTORY))


def fetch_next_drawing(page_slug: str) -> tuple[Optional[str], Optional[str]]:
    """valottery.com's own game page (distinct from the plain-text `/api/v1/downloadall` export
    used for history above) has a real `.next-drawing-date` pair — one span holding the dollar
    jackpot, the other the "<Weekday> <M>/<D>/<YYYY>[ <time>]" next-draw datetime — confirmed live
    2026-11-14 for both Cash 5 ($245,000/Sat 11/14/2026 11:00 PM) and Bank a Million ($1,000,000,
    fixed/Sat 11/14/2026). An earlier attempt this session got a transient 403 on this same URL/UA
    combo; retried later with no header changes and got a clean 200 — not a real block, just a
    transient one; retry normally, no bypass needed."""
    import requests
    try:
        resp = requests.get(f"https://www.valottery.com/data/draw-games/{page_slug}",
                             headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except Exception as e:  # noqa: BLE001
        log.warning("[%s] 抓取next-draw信息失败（不影响历史开奖数据的抓取）: %s", page_slug, e)
        return None, None
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(resp.text, "html.parser")
    els = soup.select(".next-drawing-date")
    if len(els) < 2:
        return None, None
    jackpot_text, date_text = (el.get_text(strip=True) for el in els[:2])
    m = re.search(r"[A-Za-z]{3}\s+(\d{1,2})/(\d{1,2})/(\d{4})", date_text)
    next_draw_date = f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else None
    amount_m = re.search(r"\$([\d,]+)", jackpot_text)
    next_jackpot_amount = amount_m.group(1).replace(",", "") if amount_m else None
    return next_draw_date, next_jackpot_amount


def scrape_numbers(game_id: int, subdir: str, name: str):
    next_draw_date, next_jackpot_amount = fetch_next_drawing("cash5")
    out = []
    for line in fetch_lines(game_id):
        m = re.match(r"(\d{1,2}/\d{1,2}/\d{4});\s*([\d,]+)$", line)
        if not m:
            continue
        out.append({
            "draw_date": mdy_to_iso(m.group(1)),
            "numbers": [int(x) for x in m.group(2).split(",")],
            "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "source_url": f"https://www.valottery.com/data/draw-games/cash5?gameId={game_id}",
            "next_draw_date": next_draw_date,
            "next_jackpot_amount": next_jackpot_amount,
        })
    save(subdir, out)
    log.info("%s: %d entries, latest %s", name, len(out), out[0] if out else None)


def scrape_bank_a_million():
    next_draw_date, next_jackpot_amount = fetch_next_drawing("bankamillion")
    out = []
    for line in fetch_lines(1070):
        m = re.match(r"(\d{1,2}/\d{1,2}/\d{4});\s*([\d,]+);\s*Bonus Ball:\s*(\d+)$", line)
        if not m:
            continue
        out.append({
            "draw_date": mdy_to_iso(m.group(1)),
            "numbers": [int(x) for x in m.group(2).split(",")],
            "bonus_ball": int(m.group(3)),
            "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "source_url": "https://www.valottery.com/data/draw-games/bankamillion?gameId=1070",
            "next_draw_date": next_draw_date,
            "next_jackpot_amount": next_jackpot_amount,
        })
    save("bank-a-million", out)
    log.info("bank-a-million: %d entries, latest %s", len(out), out[0] if out else None)


def _session_label(ul) -> Optional[str]:
    label_li = ul.select_one("li")
    if not label_li:
        return None
    text = label_li.get_text(strip=True).rstrip(":").lower()
    return text if text in ("day", "night") else None


def fetch_pick_live(game_slug: str, name: str, digit_count: int) -> list[dict]:
    """valottery.com's live `/data/draw-games/<slug>` page (distinct from the bulk `downloadall`
    export `scrape_pick_with_fireball` uses) shows the CURRENT date's Day and Night as two
    independent `<div class="winning-numbers-display">` blocks. Added 2026-10-23: `downloadall`'s
    one-line-per-date format requires BOTH Day and Night to already be in the export before that
    date appears as a line at all — confirmed via real run history that Virginia's scraper was
    never crashing on this (no false-failure emails like PA/WI/MD), but was silently sitting on
    Day's already-real numbers for hours until Night also posted, with no visibility into that gap
    at all. This fetch is a same-day supplement merged into scrape_pick_with_fireball's own
    downloadall-sourced list below, not a replacement for it — downloadall is still the real
    source for bulk history."""
    import requests
    from bs4 import BeautifulSoup

    url = f"https://www.valottery.com/data/draw-games/{game_slug}"
    last_err = None
    resp = None
    for attempt in range(1, 4):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
            resp.raise_for_status()
            break
        except Exception as e:  # noqa: BLE001
            last_err = e
            log.warning("[live %s] attempt %d failed: %s", game_slug, attempt, e)
            if attempt < 3:
                time.sleep(5 * attempt)
    if resp is None:
        raise RuntimeError(f"[live {game_slug}] gave up after retries") from last_err

    soup = BeautifulSoup(resp.text, "html.parser")
    title_el = soup.select_one("h3.title-display")
    if not title_el:
        raise ValueError("[live] h3.title-display not found")
    m = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", title_el.get_text(strip=True))
    if not m:
        raise ValueError(f"[live] unparseable date: {title_el.get_text(strip=True)!r}")
    draw_date = mdy_to_iso(m.group(1))

    out = []
    for block in soup.select("div.winning-numbers-display"):
        ul = block.select_one("ul#ballUL")
        if not ul:
            continue
        session = _session_label(ul)
        if session is None:
            continue
        digits, fireball = [], None
        for li in ul.select("li"):
            bonus_span = li.select_one("#bonus-ball-display")
            if bonus_span is not None:
                text = bonus_span.get_text(strip=True)
                if text.isdigit():
                    fireball = int(text)
                continue
            text = li.get_text(strip=True)
            if text.isdigit():
                digits.append(int(text))
        if len(digits) != digit_count or fireball is None:
            log.info("[live] %s %s: not drawn yet (expected %d digits+fireball, got %s+%s) - normal",
                      name, session, digit_count, digits, fireball)
            continue
        next_draw_date, next_session = _next_pick_draw(draw_date, session)
        out.append({
            "game": name, "draw_date": draw_date, "session": session,
            "digits": digits, "fireball": fireball,
            "next_draw_date": next_draw_date, "next_session": next_session,
            "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(), "source_url": url,
        })
    return out


def scrape_pick_with_fireball(game_id: int, subdir: str, name: str, live_slug: str, digit_count: int):
    pattern = re.compile(
        r"(\d{1,2}/\d{1,2}/\d{4});\s*Day:\s*([\d,]+);\s*Fireball:\s*(\d+);\s*"
        r"Night:\s*([\d,]+);\s*Fireball:\s*(\d+)$"
    )
    out = []
    seen = set()
    for line in fetch_lines(game_id):
        m = pattern.match(line)
        if not m:
            continue
        draw_date = mdy_to_iso(m.group(1))
        fetched_at = dt.datetime.now(dt.timezone.utc).isoformat()
        source_url = f"https://www.valottery.com/data/draw-games/{subdir}?gameId={game_id}"
        day_next_date, day_next_session = _next_pick_draw(draw_date, "day")
        night_next_date, night_next_session = _next_pick_draw(draw_date, "night")
        out.append({
            "game": name, "draw_date": draw_date, "session": "day",
            "digits": [int(x) for x in m.group(2).split(",")],
            "fireball": int(m.group(3)),
            "next_draw_date": day_next_date, "next_session": day_next_session,
            "fetched_at": fetched_at, "source_url": source_url,
        })
        out.append({
            "game": name, "draw_date": draw_date, "session": "night",
            "digits": [int(x) for x in m.group(4).split(",")],
            "fireball": int(m.group(5)),
            "next_draw_date": night_next_date, "next_session": night_next_session,
            "fetched_at": fetched_at, "source_url": source_url,
        })
        seen.add((draw_date, "day"))
        seen.add((draw_date, "night"))

    # Merge in the live page's supplement for whatever downloadall doesn't have yet (today's
    # just-drawn Day, most of the time) - a separate try/except so a live-page hiccup never costs
    # the (already working) downloadall-sourced history this function existed to produce.
    try:
        for entry in fetch_pick_live(live_slug, name, digit_count):
            key = (entry["draw_date"], entry["session"])
            if key not in seen:
                out.append(entry)
                seen.add(key)
    except Exception as e:  # noqa: BLE001
        log.warning("%s: live supplement failed (downloadall history unaffected): %s", name, e)

    # downloadall's lines are already newest-first; the live supplement (if any) was appended at
    # the end and needs folding back into date order before save()'s `[:MAX_HISTORY]` truncation,
    # otherwise today's just-merged entry could get cut off by stale older ones sorted ahead of it.
    out.sort(key=lambda e: (e["draw_date"], e["session"]), reverse=True)
    save(subdir, out)
    log.info("%s: %d entries, latest %s", name, len(out), out[0] if out else None)


def scrape_cash_pop():
    pattern = re.compile(
        r"[A-Za-z]{3}\s+(\d{1,2}/\d{1,2}/\d{4})\s*-\s*\d{1,2}:\d{2}\s*[AP]M;\s*(\d+);\s*(.+)$"
    )
    out = []
    for line in fetch_lines(40):
        m = pattern.match(line)
        if not m:
            continue
        out.append({
            "draw_date": mdy_to_iso(m.group(1)),
            "session": m.group(3).strip().lower().replace(" ", "-"),
            "numbers": [int(m.group(2))],
            "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "source_url": "https://www.valottery.com/data/draw-games/cashpop?gameId=40",
        })
    save("cash-pop", out)
    log.info("cash-pop: %d entries, latest %s", len(out), out[0] if out else None)


def main():
    errors = []
    jobs = [
        ("Cash 5", lambda: scrape_numbers(1030, "cash5", "Cash 5")),
        ("Bank a Million", scrape_bank_a_million),
        ("Pick 3", lambda: scrape_pick_with_fireball(1050, "pick3", "Pick 3", "pick3", 3)),
        ("Pick 4", lambda: scrape_pick_with_fireball(1040, "pick4", "Pick 4", "pick4", 4)),
        ("Pick 5", lambda: scrape_pick_with_fireball(1035, "pick5", "Pick 5", "pick5", 5)),
        # Cash Pop: Virginia moved it to a drawing every 4 minutes on 2026-11-16 (no session names
        # in downloadall any more), so the 5-session model no longer fits; the game was taken out of
        # data/virginia/config.json until it is rebuilt as a fast-draw game. scrape_cash_pop() kept.
    ]
    for name, fn in jobs:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            log.error("%s failed: %s", name, e)
            errors.append((name, e))
        time.sleep(1)

    if errors:
        raise RuntimeError(f"{len(errors)} game(s) failed: {errors}")


if __name__ == "__main__":
    main()
