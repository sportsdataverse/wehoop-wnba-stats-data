"""Who is ranked on SPM and BPM in ``wnba_player_impact``.

A rating is ranked once a player has the possessions at which that rating is half signal. Until 2027-01-05 every
rating waited for the sample of the raw on-court rating of its side, which is more than the box ratings need. The
numbers are sportsdataverse-py's (``rate_gates.IMPACT_MIN_N``, #2359 and #2379), which the pinned package doesn't
use yet; this module goes once it does. RAPM, adjusted RAPM, BOBAN and WAR keep the package's own.
"""

from __future__ import annotations

import polars as pl
from sportsdataverse._common.league_context import (
    MIN_COHORT_PLAYERS,
    attach_ranks,
    league_averages,
)
from sportsdataverse.nba.nba_player_impact import (
    nba_player_impact_context,
    nba_player_impact_league_averages,
)

LEAGUE_ID = "10"

#: Rating -> the fewest possessions (``<m>_n``) it is ranked on.
MIN_N: dict[str, float] = {
    "ospm": 490,
    "dspm": 700,
    "spm": 1000,
    "dbpm": 430,
    "bpm": 1100,
}

#: The season-file columns these minimums decide.
RANK_COLS = [f"{m}_{s}" for m in MIN_N for s in ("rank", "pct")]


def impact_context(impact: pl.DataFrame) -> pl.DataFrame:
    """``nba_player_impact_context`` with the ratings of :data:`MIN_N` ranked on their own sample."""
    out = nba_player_impact_context(impact, league_id=LEAGUE_ID)
    return attach_ranks(
        out, list(MIN_N), min_cohort=MIN_COHORT_PLAYERS, by=("season", "season_type"), min_n=MIN_N
    )


def impact_league_averages(impact: pl.DataFrame) -> pl.DataFrame:
    """``nba_player_impact_league_averages`` over the players who reach :data:`MIN_N`.

    Takes a table that has its ``<m>_n`` columns already. Like the package's, a group too small to rank
    (``MIN_COHORT_PLAYERS``) still gets its averages.
    """
    kept = nba_player_impact_league_averages(impact, league_id=LEAGUE_ID).filter(
        ~pl.col("metric").is_in(list(MIN_N))
    )
    own = [
        league_averages(
            impact.filter(pl.col("season_type") == st),
            list(MIN_N),
            level="wnba",
            entity="player",
            category="player_impact_" + st.lower().replace(" ", "_"),
            min_n=MIN_N,
        )
        for st in impact["season_type"].unique().drop_nulls().to_list()
    ]
    return pl.concat([kept, *own]).sort("category", "season", "metric")
