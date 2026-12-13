"""WNBA playtype impact (release ``wnba_playtype_impact``): matchup defensive RAPM by season.

``wnba_playtype_impact_matchup_drapm_{season}`` is sportsdataverse ``sportsdataverse.wnba.wnba_matchup_drapm``
fed offline through its ``matchups=`` hook with this repo's committed regular-season totals
``wnba_stats/matchups/parquet/leagueseasonmatchups_regular-season_totals_{season}.parquet`` (the
``wnba_stats_matchups`` release), which already carry the columns it reads (``off_player_id``,
``def_player_id``, ``partial_poss``, ``player_pts``). stats.wnba.com's ``leagueseasonmatchups`` starts in 2023.

Matchup dRAPM is the WNBA's only playtype-impact table (owner decision 2026-12-13): sdv-py's
``wnba_foul_drawing`` and ``wnba_expected_turnovers`` read their expected free throws and turnovers from a
Synergy player play-type mix, and stats.wnba.com ``synergyplaytypes`` returns 0 rows every season, so there is
no mix to feed them. ``wnba_playtype_ratings`` (Synergy itself) is out for the same reason.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import polars as pl
from sportsdataverse.wnba.wnba_playtype_impact import wnba_matchup_drapm

from .stages import REPO, build_stage, regular_games, same_id_dtype, sha256

MATCHUPS_DIR = REPO / "wnba_stats" / "matchups" / "parquet"
DATASET = "wnba_playtype_impact"
#: stats.wnba.com's first ``leagueseasonmatchups`` season (2022 and earlier answer no rows).
MATCHUPS_START = 2023
#: A season must rate at least this many defenders, else it is not written. Observed on 2026-12-13: 115
#: (2023; 130, 142, 155 in 2024-2026). Under ``--allow-partial`` it scales with games played (see
#: :func:`.stages.floor_for`). A floor is a regression detector: never lower it to make a build pass; a
#: re-derivation records the new observation here.
MIN_DEFENDERS = 100

DROPPED = (
    "wnba_foul_drawing and wnba_expected_turnovers are not built for the WNBA (owner decision 2026-12-13): "
    "both read a Synergy player play-type mix, and stats.wnba.com synergyplaytypes returns 0 rows every "
    "season, so there is no Synergy mix. wnba_playtype_ratings is out for the same reason."
)

CARD = {
    "model": "sportsdataverse (sdv-py) wnba_matchup_drapm (two-way fixed-effects ridge on partial-possession "
    "matchups; points allowed per 100 matchup possessions vs the average defender, higher = better defense)",
    "inputs": "wehoop-wnba-stats-data wnba_stats/matchups/parquet/leagueseasonmatchups_regular-season_totals_"
    "{season}.parquet (the wnba_stats_matchups release source); games from the committed schedule master",
    "row_floor": {"wnba_playtype_impact_matchup_drapm": MIN_DEFENDERS},
    "caveats": [
        DROPPED,
        "Point estimates only: matchup_drapm ships without a standard error (the ridge fit reports none).",
        "Regular season only; stats.wnba.com leagueseasonmatchups starts in 2023.",
    ],
}


def regular_matchups(season: int, matchups_dir: Path) -> Optional[pl.DataFrame]:
    """The season's regular-season matchup totals (ids Int64), or ``None`` if no file."""
    f = Path(matchups_dir) / f"leagueseasonmatchups_regular-season_totals_{season}.parquet"
    if not f.exists():
        return None
    return pl.read_parquet(f).select(
        pl.col("off_player_id").cast(pl.Int64),
        pl.col("def_player_id").cast(pl.Int64),
        "def_player_name",
        pl.col("partial_poss").cast(pl.Float64),
        pl.col("player_pts").cast(pl.Float64),
    )


def matchup_drapm(season: int, matchups: pl.DataFrame) -> pl.DataFrame:
    """``season, player_id, player_name, matchup_drapm, matchup_poss`` for one season's matchup totals."""
    d = wnba_matchup_drapm(str(season), matchups=matchups)
    if d["player_id"].is_duplicated().any():
        raise ValueError(f"season {season}: matchup_drapm rates a defender twice; not written")
    names = matchups.select(
        pl.col("def_player_id").alias("player_id"), pl.col("def_player_name").alias("player_name")
    ).unique("player_id", keep="first")
    same_id_dtype(d, names, key="player_id")
    return (
        d.join(names, on="player_id", how="left", validate="m:1")
        .select(
            pl.lit(season, pl.Int64).alias("season"),
            "player_id",
            "player_name",
            "matchup_drapm",
            "matchup_poss",
        )
        .sort("player_id")
    )


def playtype_season(
    season: int, matchups_dir: Path
) -> Optional[tuple[dict[str, pl.DataFrame], dict[str, Any]]]:
    """One season's table and model-card numbers (``None``: no matchups file)."""
    m = regular_matchups(season, matchups_dir)
    if m is None or m.height == 0:
        return None
    d = matchup_drapm(season, m)
    name = f"leagueseasonmatchups_regular-season_totals_{season}.parquet"
    meta = {
        "games": regular_games(season),
        "matchup_rows": m.height,
        "matchup_poss": float(m["partial_poss"].sum()),
        "inputs": {name: sha256(Path(matchups_dir) / name)},
    }
    print(
        f"playtype-impact: season={season} matchups={m.height:,} defenders={d.height}", flush=True
    )
    return {f"{DATASET}_matchup_drapm_{season}": d}, meta


def build_wnba_playtype_impact(
    seasons: list[int],
    out_dir,
    *,
    matchups_dir: Path = MATCHUPS_DIR,
    allow_partial: bool = False,
) -> list[dict]:
    """Write ``wnba_playtype_impact_matchup_drapm_{season}`` (parquet, csv, rds) for each season.

    Args:
        seasons: Calendar seasons, :data:`MATCHUPS_START` or later.
        out_dir: Output directory.
        matchups_dir: The committed matchups directory.
        allow_partial: The newest season is in progress (its floor waits, see :mod:`.stages`).

    Returns:
        One model-card row per season written.
    """
    if not seasons:
        return []
    if min(seasons) < MATCHUPS_START:
        raise ValueError(
            f"seasons start at {min(seasons)}; leagueseasonmatchups starts in {MATCHUPS_START}"
        )
    return build_stage(
        "playtype-impact",
        seasons,
        Path(out_dir),
        lambda s: playtype_season(s, matchups_dir),
        floor_table=f"{DATASET}_matchup_drapm",
        floor=MIN_DEFENDERS,
        allow_partial=allow_partial,
    )
