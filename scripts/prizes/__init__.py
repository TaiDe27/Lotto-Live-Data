"""Per-draw prize sources. Each module exposes

    fetch(days: int) -> dict[str, list[dict]]

returning, for every game id it covers, the draws of the last `days` days:

    {"<gameId>": [{"date": "YYYY-MM-DD",            # the draw's local date (same date the site shows)
                   "tiers": {"<tierKey>": {"prize": 3933.0 | None,   # per winning ticket, $, base play
                                           "winners": 3 | None}}}]}

tierKeys must be the game's own payoutTable tierKeys (research/prize_types.json and
scripts/state_config_base_games.json). A tier missing from a draw is simply left out. Sources are
the official ones recorded in research/prize_types.json; modules must not use other sites.
"""
