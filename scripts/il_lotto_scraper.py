"""
Illinois Lotto 抓取 — lottery.net (2026-12-24 起；之前是 lotteryusa.com，11-13 起一直 403)

合规说明：illinoislottery.com 官网整站(含它自己的移动端API域名mapp.illinoislottery.com)
挂着Cloudflare managed challenge(用本脚本UA和标准浏览器UA都试过，都是403 cf-mitigated:
challenge)，没有可用的公开API，跟Arkansas一样是死路。改用lotteryusa.com(同样已跟用户
确认过风险、按低频率抓取事实性开奖数据继续用的第三方聚合站，不是新决定)。

页面结构里，同一行开奖记录其实塞了三组号码(三个<div class="c-draw-card__ball-box">)：
第一组标题是"Jackpot"(真正的Lotto主开奖号+可选的"Extra Shot"加购号)，后面两组标题是
"Lotto Million 1"/"Lotto Million 2"——这两组不是独立游戏/独立开奖时程，只是跟Lotto主
开奖同时搭售的两组百万奖金号。

2026-10-12更新：这两组号码现在也抓了，存进latest.json的lotto_million_1/lotto_million_2
字段，纯展示用(app里直接显示在Lotto卡片上)，不接入matchRule/对奖/赔付逻辑，也不接入
OCR/My Numbers。跟California Daily Derby那种"完全跳过"不是一回事，这个只是"抓了但不
建模对奖"。

Extra Shot是个可选加购号(页面上用c-ball--orange标出来，跟c-result__bonus标签包着)，
这次先存进latest.json的bonus_number字段，不接入matchRule判中逻辑。
"""

import dataclasses
import datetime as dt
import json
import logging
import re
import time
from pathlib import Path
from typing import Optional

import lotteryusa_shared as lu

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("il_lotto_scraper")


def iso_date(raw: str) -> str:
    import datetime as _dt
    return _dt.datetime.strptime(raw, "%b %d, %Y").strftime("%Y-%m-%d")


MONEY_PATTERN = r"\$?([\d,.]+\s*(?:Million|Billion|million|billion)?)"


def parse_money(raw: str) -> Optional[str]:
    if not raw:
        return None
    m = re.search(MONEY_PATTERN, raw)
    return m.group(1).strip() if m else None


URL = "https://www.lotteryusa.com/illinois/lotto/"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
REQUEST_TIMEOUT_SEC = 15
MAX_RETRIES = 3
RETRY_BACKOFF_SEC = 5
FETCH_COUNT = 30
MAX_HISTORY = 100

OUTPUT_DIR = Path("data")


@dataclasses.dataclass
class LottoResult:
    game: str
    draw_date: str
    numbers: list[int]
    bonus_number: Optional[int]
    jackpot_amount: Optional[str]
    lotto_million_1: Optional[list[int]]
    lotto_million_2: Optional[list[int]]
    fetched_at: str
    source_url: str
    next_draw_date: Optional[str] = None
    next_jackpot_amount: Optional[str] = None

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


LOTTERYNET_NUMBERS_URL = "https://www.lottery.net/illinois/lotto/numbers"
LOTTERYNET_GAME_URL = "https://www.lottery.net/illinois/lotto"
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def compact_money(raw: Optional[str]) -> Optional[str]:
    """"$5,450,000" -> "5.45 Million" (the compactWords format the app/site configs expect)."""
    if not raw:
        return None
    words = parse_money(raw)
    if words and re.search(r"[A-Za-z]", words):
        return words
    digits = re.sub(r"[^\d.]", "", raw)
    if not digits:
        return None
    value = float(digits)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}".rstrip("0").rstrip(".") + " Million"
    return f"{value:,.0f}"


def _get(url: str) -> str:
    import requests
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT_SEC)
    resp.raise_for_status()
    return resp.text


def parse_next_draw(game_html: str, latest_draw: str) -> dict:
    """lottery.net's game page shows e.g. "Thursday's Estimated Jackpot: $5.6 Million". The next draw is the
    first day with that weekday after the latest result."""
    m = re.search(r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)'s Estimated Jackpot:\s*</div>\s*<div[^>]*heroJackpot[^>]*>\s*([^<]+?)\s*<", game_html)
    if not m:
        return {"next_draw_date": None, "next_jackpot_amount": None}
    target = WEEKDAYS.index(m.group(1))
    day = dt.date.fromisoformat(latest_draw) + dt.timedelta(days=1)
    while day.weekday() != target:
        day += dt.timedelta(days=1)
    amount = parse_money(m.group(2))
    return {"next_draw_date": day.isoformat(), "next_jackpot_amount": f"${amount}" if amount else None}


def parse_numbers_page(page_html: str) -> list[dict]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page_html, "html.parser")
    out = []
    for box in soup.select("div.resultBox"):
        date_el = box.select_one(".resultDate")
        if not date_el:
            continue
        date_text = " ".join(date_el.get_text(" ", strip=True).split()[1:])  # drop the weekday
        try:
            draw_date = dt.datetime.strptime(date_text, "%B %d, %Y").strftime("%Y-%m-%d")
        except ValueError:
            continue
        ball_lists = box.select("ul.balls")
        if not ball_lists:
            continue
        main = ball_lists[0]
        numbers = [int(li.get_text(strip=True)) for li in main.select("li.ball")]
        extra = main.select_one("li.extra-shot")
        millions = [[int(li.get_text(strip=True)) for li in ul.select("li.ball")] or None for ul in ball_lists[1:3]]
        jackpot_el = box.select_one(".resultJackpotAmount span")
        out.append({
            "draw_date": draw_date,
            "numbers": numbers,
            "bonus_number": int(extra.get_text(strip=True)) if extra else None,
            "jackpot_amount": compact_money(jackpot_el.get_text(strip=True)) if jackpot_el else None,
            "lotto_million_1": millions[0] if len(millions) > 0 else None,
            "lotto_million_2": millions[1] if len(millions) > 1 else None,
        })
    return out


def parse_year_page(page_html: str) -> list[dict]:
    """/illinois/lotto/numbers/<year>: one <tr> per draw (date, ball lists, winners, jackpot), newest first."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page_html, "html.parser")
    out = []
    for tr in soup.select("tr"):
        date_td = tr.select_one("td.colour")
        if not date_td:
            continue
        try:
            draw_date = dt.datetime.strptime(date_td.get_text(strip=True), "%B %d, %Y").strftime("%Y-%m-%d")
        except ValueError:
            continue
        ball_lists = tr.select("ul.balls")
        if not ball_lists:
            continue
        main = ball_lists[0]
        extra = main.select_one("li.extra-shot")
        millions = [[int(li.get_text(strip=True)) for li in ul.select("li.ball")] or None for ul in ball_lists[1:3]]
        jackpot_td = tr.select_one('td[data-title="Jackpot"]')
        out.append({
            "draw_date": draw_date,
            "numbers": [int(li.get_text(strip=True)) for li in main.select("li.ball")],
            "bonus_number": int(extra.get_text(strip=True)) if extra else None,
            "jackpot_amount": compact_money(jackpot_td.get_text(strip=True)) if jackpot_td else None,
            "lotto_million_1": millions[0] if len(millions) > 0 else None,
            "lotto_million_2": millions[1] if len(millions) > 1 else None,
        })
    return out


def fetch() -> list[LottoResult]:
    """2026-12-24: source moved from lotteryusa.com (403 on every request since 2026-11-13) to lottery.net,
    whose robots.txt allows these pages and which serves them as plain HTML. Same output fields."""
    last_err = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            rows = parse_numbers_page(_get(LOTTERYNET_NUMBERS_URL))
            if not rows:
                raise ValueError("lottery.net numbers page had no result boxes")
            # The numbers page only lists the last ~12 draws; the year page fills any longer gap.
            try:
                seen = {r["draw_date"] for r in rows}
                year = rows[0]["draw_date"][:4]
                rows += [r for r in parse_year_page(_get(f"{LOTTERYNET_NUMBERS_URL}/{year}")) if r["draw_date"] not in seen]
            except Exception as e:  # noqa: BLE001
                log.warning("year page unavailable (latest draws still saved): %s", e)
            rows = sorted(rows, key=lambda r: r["draw_date"], reverse=True)[:FETCH_COUNT]
            try:
                next_draw = parse_next_draw(_get(LOTTERYNET_GAME_URL), rows[0]["draw_date"])
            except Exception as e:  # noqa: BLE001
                log.warning("next-draw info unavailable: %s", e)
                next_draw = {"next_draw_date": None, "next_jackpot_amount": None}
            now = dt.datetime.now(dt.timezone.utc).isoformat()
            return [LottoResult(game="Lotto", fetched_at=now, source_url=LOTTERYNET_NUMBERS_URL, **r, **next_draw)
                    for r in rows]
        except Exception as e:  # noqa: BLE001
            last_err = e
            log.warning("第 %d 次尝试失败: %s", attempt, e)
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF_SEC * attempt)
    raise RuntimeError("重试多次后仍然失败") from last_err


def validate(result: LottoResult) -> None:
    if len(result.numbers) != 6:
        raise ValueError(f"号码数不对，抓到 {len(result.numbers)} 个，预期 6 个: {result.numbers}")
    if not all(1 <= n <= 52 for n in result.numbers):
        raise ValueError(f"号码超出 1-52 范围: {result.numbers}")


def save_results(results: list[LottoResult]) -> Path:
    out_dir = OUTPUT_DIR / "illinois" / "lotto"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "latest.json"

    history: list = []
    if out_path.exists():
        try:
            existing = json.loads(out_path.read_text())
            if isinstance(existing, list):
                history = existing
        except (json.JSONDecodeError, OSError):
            history = []

    new_entries = [r.to_dict() for r in results]
    new_keys = {e["draw_date"] for e in new_entries}
    history = [h for h in history if h.get("draw_date") not in new_keys]

    merged = sorted(new_entries + history, key=lambda e: e.get("draw_date") or "", reverse=True)
    merged = merged[:MAX_HISTORY]

    out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2))
    log.info("已保存: %s (%d 条记录，本次更新 %d 条)", out_path, len(merged), len(new_entries))
    return out_path


def main():
    results = fetch()
    for r in results[:3]:
        validate(r)
    log.info("抓取结果(最新3条): %s", [r.to_dict() for r in results[:3]])
    save_results(results)


if __name__ == "__main__":
    main()
