"""
Michigan own-games — mixed sources.

2026-10-14 update: michiganlottery.com's real GraphQL API (`POST /api`) was reverse-engineered via
real browser network captures (the official app itself calls it) — `drawResults`/`winningNumbers`
are real fields, confirmed live. Daily 3/4/5 and Daily Keno now use this directly instead of
lotteryusa.com:
  - Daily 3/4/5: the real `winningNumbers(logicalGameIdentifier, drawDate)` query returns BOTH
    `drawNumbersMid` and `drawNumbersEve` in one call — fixes a real gap where the prior
    lotteryusa.com-based scraper only ever captured ONE session (lotteryusa.com has no
    "midday-daily-3"-style URL), silently missing Michigan's real twice-daily draws.
  - Daily Keno: the real draw is **22 numbers** (confirmed live + cross-checked against Michigan's
    own official prize chart: "Match 10 of 22" / "Match 9 of 22"), NOT 10 — the prior
    lotteryusa.com-based scraper only captured 10, meaning 12 of the real winning numbers were
    invisible to this app's matching logic the whole time it was live. This is a real correctness
    bug fix, not just a new-field addition. `DAILY_KENO` is a distinct GraphQL identifier from
    `CLUB_KENO` (a separate, much-higher-frequency game this project does not build — see this
    project's standing "≤10 draws/day" rule) — don't conflate them.
  - Cash Pop: still not found. The real API's `winningNumbers` field returns `null` for
    `logicalGameIdentifier: "CASH_POP"` (confirmed live) — its real winning-number field lives
    somewhere else in the schema, not yet located. Still deferred, not guessed.
  - Fantasy 5, Classic Lotto 47: left on lotteryusa.com (already verified working, not touched).

2026-10-15 update: Poker Lotto also moved onto the real GraphQL API. `winningNumbers.drawNumbers`
for `POKER_LOTTO` returns 5 plain integers 1-52 (e.g. `[51, 25, 33, 40, 49]`), NOT card codes. The
integer→card encoding was decoded and cross-verified against a real screenshot of the official
app's results card showing exactly K♣ K♦ 8♠ 2♣ J♣ for that same draw — see `decode_poker_card`
below for the formula. Output is written in the same "RankSuitLetter" code format the existing
Swift display logic already expects (e.g. "6C"/"2H"/"AC"), so nothing downstream needed to change.

2026-11-10 update: Poker Lotto gained a `next_draw_date` field (app-side needs it to show the
"NEXT DRAWING" card; fixed prize is already wired app-side, not this project's concern). Poker
Lotto draws exactly once/day at 7:29 p.m. Eastern (confirmed directly against michiganlottery.com's
own "Poker Lotto: Nightly Drawing" post and corroborated by lotteryusa.com/lotterypost.com/etc —
"Every night at 7:29 p.m., five winning cards are randomly drawn"; sales close 7:08 p.m.; drawn
every day of the week, no skipped days). Michigan is genuinely Eastern Time (America/Detroit), not
a copy-paste from another state — double-checked, not assumed. No `next_session` field: single
daily draw, no sessions. Computed locally in Python (no official next-draw-date API for this game),
following the field-naming shape already used by az_pick3_scraper.py's `next_draw_date`.

2026-11-14: Daily Keno was never actually assessed for a schedule until now (its own GraphQL query
above only ever returned winning numbers, no next-draw info). Checked two independent sources
(michiganlotterynumbers.com's own drawing schedule + lottery.net's Michigan Keno page): Daily Keno
draws exactly ONCE per day, at 7:29 p.m. ET — the SAME nightly draw event as Poker Lotto/the Daily
3/4/5 evening session, sales closing 7:08 p.m. — not the much-higher-frequency Club Keno this
project deliberately excludes (see the 2026-10-14 note above; this is genuinely the once-daily game,
confirmed, not a guess). Well under the standing "≤10 draws/day" cutoff, so `next_draw_date` is now
wired the same way as Poker Lotto, reusing the same `next_draw_date(tz_name, draw_time)` helper and
the same `POKER_LOTTO_TZ`/`POKER_LOTTO_DRAW_TIME` constants (same timezone, same exact clock time —
not a coincidence, Michigan runs these as one combined nightly drawing). Fixed top prize ($250,000,
per Michigan's own prize chart) is already wired app-side as a static `payoutTable` entry, not a
live field — same as Poker Lotto's $100,000, no live jackpot lookup needed.

2026-12-23: everything now comes from the official API; lotteryusa.com is no longer used.
  - michiganlottery.com/api now answers with a 308 redirect to api.michiganlottery.com/api, so
    that host is called directly.
  - Fantasy 5 and Classic Lotto 47 moved off lotteryusa.com (it returned 403 to GitHub's runners).
    Numbers: the same `winningNumbers` query (FANTASY_5, CLASSIC_LOTTO_47). Next estimated jackpot:
    `getModularElement(id)` on the game's CMS entry (ids from `idBySlug`), as the official site does.
  - Real bug fixed: draw_date used to be the UTC date at fetch time, so every run after 8 p.m.
    Eastern (all evening runs in winter) labelled the draw one day late, and a midday draw could be
    stored twice. Each run now asks for each recent Eastern date explicitly (`drawDate` = that
    date's Eastern midnight, which returns that date's draws - checked against stored 2026-11-18
    data) and labels it with that Eastern date. The last LOOKBACK_DAYS dates are re-read every run,
    so a missed run fills itself in; `--rebuild-from YYYY-MM-DD` rebuilds the history from the API.
"""
import argparse
import datetime as dt
import json
import logging
import time
from pathlib import Path
from zoneinfo import ZoneInfo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("mi_scraper")

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
REQUEST_TIMEOUT_SEC = 20
MAX_RETRIES = 3
RETRY_BACKOFF_SEC = 5
REQUEST_GAP_SEC = 1.0
LOOKBACK_DAYS = 7
MAX_HISTORY = 100
OUTPUT_DIR = Path("data") / "michigan"
GRAPHQL_URL = "https://api.michiganlottery.com/api"
SITE = "https://www.michiganlottery.com/"
ET = ZoneInfo("America/Detroit")
DRAW_TIME = dt.time(19, 29)  # 7:29 p.m. ET nightly drawing (Daily evening, Fantasy 5, Lotto 47, Keno, Poker Lotto)

RANK_ORDER = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
SUIT_ORDER = ["H", "D", "S", "C"]  # Hearts 1-13, Diamonds 14-26, Spades 27-39, Clubs 40-52

# Official CMS entry ids (from the API's own idBySlug("fantasy-5") / idBySlug("classic-lotto-47")).
JACKPOT_SLUGS = {"fantasy5": "fantasy-5", "classiclotto47": "classic-lotto-47"}

WINNING_QUERY = """
query winningNumbers($logicalGameIdentifier: String, $drawDate: String) {
  winningNumbers(logicalGameIdentifier: $logicalGameIdentifier, drawDate: $drawDate) {
    resultsPending
    %s
  }
}
"""
ID_QUERY = "query GetIdBySlug($slug: String!) { idBySlug(slug: $slug) { id } }"
JACKPOT_QUERY = """
query GetJackpot($id: String!) {
  getModularElement(id: $id) { ... on ModularRedesignGame { id jackpot { label amount { cents } } } }
}
"""


def decode_poker_card(n: int) -> str:
    """Michigan's real GraphQL API encodes each Poker Lotto card as an integer 1-52: 13-card suit
    blocks in Hearts/Diamonds/Spades/Clubs order, rank order 2,3,...,10,J,Q,K,A within each suit
    (2 = lowest, offset 0; A = highest, offset 12). Verified: [51,25,33,40,49] decodes to
    KC/KD/8S/2C/JC, matching a real screenshot of K♣ K♦ 8♠ 2♣ J♣ for that exact draw."""
    suit_index = (n - 1) // 13
    rank_offset = (n - 1) % 13
    return f"{RANK_ORDER[rank_offset]}{SUIT_ORDER[suit_index]}"


def _graphql(query: str, variables: dict) -> dict:
    import requests
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.post(
                GRAPHQL_URL,
                headers={"User-Agent": USER_AGENT, "Content-Type": "application/json",
                         "Origin": SITE.rstrip("/"), "Referer": SITE},
                json={"query": query, "variables": variables},
                timeout=REQUEST_TIMEOUT_SEC,
            )
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("errors"):
                raise ValueError(f"GraphQL errors: {payload['errors']}")
            time.sleep(REQUEST_GAP_SEC)
            return payload["data"]
        except Exception as e:  # noqa: BLE001
            last_err = e
            log.warning("[%s] 第 %d 次尝试失败: %s", variables, attempt, e)
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF_SEC * attempt)
    raise RuntimeError(f"[{variables}] 重试多次后仍然失败") from last_err


def et_midnight_utc(day: dt.date) -> str:
    """The API's drawDate for one Eastern date: that date's midnight in Eastern time, as UTC."""
    local = dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET)
    return local.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def winning(identifier: str, day: dt.date, fields: str) -> dict:
    data = _graphql(WINNING_QUERY % fields, {"logicalGameIdentifier": identifier, "drawDate": et_midnight_utc(day)})
    wn = data.get("winningNumbers") or {}
    return {} if wn.get("resultsPending") else wn


def next_draw_date(weekdays: set[int] | None = None) -> str:
    """Next 7:29 p.m. ET drawing on one of `weekdays` (Mon=0; None = every day)."""
    now = dt.datetime.now(ET)
    day = now.date() if now.time() < DRAW_TIME else now.date() + dt.timedelta(days=1)
    while weekdays is not None and day.weekday() not in weekdays:
        day += dt.timedelta(days=1)
    return day.isoformat()


def format_jackpot(cents: int) -> str:
    """Same text style the app already reads (e.g. "$105,000", "$3.7 Million")."""
    dollars = cents / 100
    if dollars >= 1_000_000:
        m = f"{dollars / 1_000_000:.2f}".rstrip("0").rstrip(".")
        return f"${m} Million"
    return f"${dollars:,.0f}"


def fetch_jackpot(subdir: str) -> str | None:
    try:
        cms = _graphql(ID_QUERY, {"slug": JACKPOT_SLUGS[subdir]})["idBySlug"]["id"]
        el = _graphql(JACKPOT_QUERY, {"id": cms})["getModularElement"] or {}
        cents = int(((el.get("jackpot") or {}).get("amount") or {}).get("cents") or 0)
        return format_jackpot(cents) if cents else None
    except Exception as e:  # noqa: BLE001
        log.warning("[%s] 抓取头奖金额失败（不影响开奖结果）: %s", subdir, e)
        return None


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def fetch_daily(identifier: str, label: str, days: list[dt.date]) -> list[dict]:
    """Daily 3/4/5: one call per date returns both the Midday and Evening draws."""
    out = []
    for day in days:
        wn = winning(identifier, day, "drawNumbersMid drawNumbersEve")
        for session, digits in (("midday", wn.get("drawNumbersMid")), ("evening", wn.get("drawNumbersEve"))):
            if digits:
                out.append({"game": label, "draw_date": day.isoformat(), "session": session, "digits": digits,
                            "fetched_at": now_iso(), "source_url": GRAPHQL_URL})
    return out


def fetch_numbers(identifier: str, label: str, days: list[dt.date], **extra) -> list[dict]:
    """Once-a-day games (Keno, Fantasy 5, Lotto 47); dates with no drawing return null and are skipped."""
    out = []
    for day in days:
        nums = winning(identifier, day, "drawNumbers").get("drawNumbers")
        if nums:
            out.append({"game": label, "draw_date": day.isoformat(), "numbers": nums, **extra,
                        "fetched_at": now_iso(), "source_url": GRAPHQL_URL})
    return out


def fetch_poker(days: list[dt.date]) -> list[dict]:
    out = []
    for day in days:
        nums = winning("POKER_LOTTO", day, "drawNumbers").get("drawNumbers")
        if nums:
            out.append({"game": "Poker Lotto", "draw_date": day.isoformat(), "cards": [decode_poker_card(n) for n in nums],
                        "next_draw_date": next_draw_date(), "fetched_at": now_iso(), "source_url": GRAPHQL_URL})
    return out


def entry_key(e: dict) -> tuple:
    return (e.get("draw_date"), e.get("session") or "")


def save(subdir: str, new_entries: list[dict], rebuild: bool) -> None:
    """Merges by (draw_date, session), newest first, capped at MAX_HISTORY. With rebuild, the old
    history is dropped first (it had dates labelled one day late, see the 2026-12-23 note)."""
    out_path = OUTPUT_DIR / subdir / "latest.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    history: list = []
    if out_path.exists() and not rebuild:
        try:
            existing = json.loads(out_path.read_text())
            history = existing if isinstance(existing, list) else []
        except (json.JSONDecodeError, OSError):
            history = []
    merged = {entry_key(h): h for h in history}
    for e in new_entries:
        merged[entry_key(e)] = e
    order = {"evening": 1, "midday": 0}
    rows = sorted(merged.values(), key=lambda e: (e["draw_date"], order.get(e.get("session") or "", 0)), reverse=True)
    if rebuild:  # the full rebuilt list, for scripts/archive_draws.py --add (latest.json keeps only MAX_HISTORY)
        (out_path.parent / "rebuild_full.json").write_text(json.dumps(rows, ensure_ascii=False))
    rows = rows[:MAX_HISTORY]
    out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2))
    log.info("已保存: %s (%d 条，本次取回 %d 条)", out_path, len(rows), len(new_entries))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild-from", help="YYYY-MM-DD: re-read every date from here and replace the stored history")
    args = ap.parse_args()
    today = dt.datetime.now(ET).date()
    start = dt.date.fromisoformat(args.rebuild_from) if args.rebuild_from else today - dt.timedelta(days=LOOKBACK_DAYS)
    days = [start + dt.timedelta(days=i) for i in range((today - start).days + 1)]
    days.reverse()  # newest first
    rebuild = bool(args.rebuild_from)

    def pool(subdir, ident, label, weekdays):
        extra = {"next_draw_date": next_draw_date(weekdays), "next_jackpot_amount": fetch_jackpot(subdir)}
        return fetch_numbers(ident, label, [d for d in days if weekdays is None or d.weekday() in weekdays], **extra)

    # 每个游戏单独 try/except：一个游戏失败不连带其余游戏。
    jobs = [
        ("daily3", lambda: fetch_daily("DAILY_3", "Daily 3", days)),
        ("daily4", lambda: fetch_daily("DAILY_4", "Daily 4", days)),
        ("daily5", lambda: fetch_daily("DAILY_5", "Daily 5", days)),
        ("fantasy5", lambda: pool("fantasy5", "FANTASY_5", "Fantasy 5", None)),
        ("classiclotto47", lambda: pool("classiclotto47", "CLASSIC_LOTTO_47", "Classic Lotto 47", {2, 5})),
        ("keno", lambda: fetch_numbers("DAILY_KENO", "Keno", days, next_draw_date=next_draw_date())),
        ("pokerlotto", lambda: fetch_poker(days)),
    ]
    errors = []
    for name, fn in jobs:
        try:
            save(name, fn(), rebuild)
        except Exception as e:  # noqa: BLE001
            log.error("%s failed: %s", name, e)
            errors.append((name, e))
    if errors:
        raise RuntimeError(f"{len(errors)} game(s) failed: {errors}")
    log.info("完成")


if __name__ == "__main__":
    main()
