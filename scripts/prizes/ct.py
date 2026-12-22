"""Connecticut Cash5 (ct-cash5) and LOTTO! (ct-lotto) per-draw prizes: NOT AVAILABLE under the
owner's rules, so fetch() returns {}.

Checked 2026-12-22. ctlottery.org (the approved official site) now 301-redirects every URL to
https://www.ctlottery.com (same lottery, Next.js site). Per-draw payouts are shown there only in a
"Payouts" modal on /winning/all-winning-numbers, which the browser fills from

    https://www.ctlottery.com/api/winning-payouts?game=<slug>&draw=<drawId>&date=<YYYY-MM-DD>

(draw ids from /api/winning-numbers?game=...). https://www.ctlottery.com/robots.txt says
"Disallow: /api/", so that endpoint must not be scraped. The server-rendered HTML of the
winning-numbers and game pages contains only the numbers and the static "Prizes & Odds" chart
(est. $100,000 / $300* / $10* for Cash5), no per-draw tier amounts or winner counts.

If robots.txt ever allows /api/, the intended mapping (base play, pickRule.price = $1, Cash5
without Kicker) is: Cash5 "Match 5/4/3" -> "5"/"4"/"3"; LOTTO! "6/5/4/3 of 6" -> "6"/"5"/"4"/"3".
Kicker tiers would not map (no tierKeys of ours).
"""
from __future__ import annotations


def fetch(days: int) -> dict[str, list[dict]]:
    return {}
