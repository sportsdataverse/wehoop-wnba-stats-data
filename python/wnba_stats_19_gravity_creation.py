"""Stage 19 -- gravity.

Thin shim over the tested build package: the pipeline logic lives in
``wnba_data_build``; this file exists so the stage sequence is readable from a
directory listing.

Inside the Game Gravity Leaders: stats.wnba.com ``gravityleaders`` (LeagueID 10), one payload
per season type in the raw store (``gravityleaders/{season}/{regular-season,playoffs}.json``),
built by ``wnba_data_build.inside_the_game`` to the same columns and slugs as
hoopR-nba-stats-data's ``nba_stats_gravity``. Upstream starts in 2025 (2024 and
earlier answer HTTP 500), so earlier seasons are skipped (``first_season``).

Equivalent to::

    python -m wnba_data_build --datasets gravity --seasons <year>
"""

from __future__ import annotations

import sys

from wnba_data_build.cli import main

DATASET = "gravity"

if __name__ == "__main__":
    # DATASET is appended, not prepended: argparse keeps the LAST occurrence of
    # an option, so a stray --datasets on the command line cannot make stage 19
    # build something other than gravity.
    sys.exit(main([*sys.argv[1:], "--datasets", DATASET]))
