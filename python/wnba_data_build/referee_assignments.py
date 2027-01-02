"""``referee_assignments`` (stage 21): the announced WNBA crews, one row per official per game.

The raw store keeps the league office's list for each day with a WNBA game
(``official_nba_referee_assignments/{YYYY}/{YYYY-MM-DD}.json``, from official.nba.com). The twin of
hoopR-nba-stats-data's ``referee_assignments``: same columns, and sdv-py's
``parse_nba_referee_assignments`` reads both. ``officials`` (stage 12) is the box score's crew for
the same games; this one carries the crew order, and the alternate when one is listed.

The league lists a postponed game on the day it was first due and again when it is played; a
listing is kept only on the date the schedule has for the game, which also leaves
out preseason and All-Star games.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
from sportsdataverse.nba.nba_officiating import parse_nba_referee_assignments

from . import raw
from .injury_report import season_games
from .models import polars_schema

ENDPOINT = "official_nba_referee_assignments"


def build_referee_assignments(
    root: str | Path,
    season: int,
    base: str | Path = "wnba_stats",
    schedule: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """One season's crews, in the league's crew order."""
    schema = polars_schema("referee_assignments")
    parts = [
        parse_nba_referee_assignments(payload, "wnba")["officials"]
        for payload in raw.read_captures(root, ENDPOINT, season).values()
    ]
    if not parts:
        return pl.DataFrame(schema=schema)
    listed = pl.concat(parts).unique()
    wrong = listed.filter(pl.col("season") != season)
    if not wrong.is_empty():
        raise ValueError(f"{ENDPOINT}/{season}: a game of season {wrong['season'][0]}")
    played = season_games(base, season, schedule)
    kept = listed.join(played, on=["game_id", "game_date"], how="semi")
    dropped = listed.join(kept, on=["game_id", "game_date"], how="anti")["game_id"].n_unique()
    if dropped:
        print(
            f"referee_assignments {season}: left out {dropped} games not in the schedule that day"
        )
    return (
        kept.with_columns(pl.col("game_id").str.slice(2, 1).alias("season_type_id"))
        .select(pl.col(c).cast(t) for c, t in schema.items())
        .sort("game_date", "game_id", "crew_position")
    )
