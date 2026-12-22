"""Illinois Lotto (il-lotto) per-draw prizes: NOT AVAILABLE, so fetch() returns {}.

Checked 2026-12-22. Every URL on www.illinoislottery.com (the approved official site), including
robots.txt and the results page /dbg/results/lotto, answers HTTP 403 with a Cloudflare managed
challenge ("cf-mitigated: challenge", "Please check the box below to verify you are a human").
We do not try to bypass bot challenges, so there is no per-draw source for this game.

If the site becomes reachable, the intended mapping from its Lotto payout table to our tierKeys
(data/illinois/config.json payoutTable; pickRule.price = $2 base play, Extra Shot a $1 add-on):
    "Match 6"                 -> "6" (jackpot)
    "Match 5"                 -> "5" AND "5+0"   (same Match 5 prize; "5" is the row the app uses
    "Match 4"                 -> "4" AND "4+0"    when no Extra Shot was bought, "5+0"/"4+0" when
                                                  Extra Shot was bought but not matched)
    "Match 5 + Extra Shot"    -> "5+1" (Match 5 prize x 25)
    "Match 4 + Extra Shot"    -> "4+1" (Match 4 prize x 25)
    fixed rows (3 $5, 2 $1, 3+ES $125, 2+ES $25, 1+ES $10, ES only $5) -> "3"/"3+0", "2"/"2+0",
    "3+1", "2+1", "1+1", "0+1".
"""
from __future__ import annotations


def fetch(days: int) -> dict[str, list[dict]]:
    return {}
