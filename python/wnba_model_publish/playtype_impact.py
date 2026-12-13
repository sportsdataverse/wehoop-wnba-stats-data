"""WNBA playtype impact (release ``wnba_playtype_impact``): matchup defensive RAPM by season.

``wnba_playtype_impact_matchup_drapm_{season}`` is sportsdataverse ``sportsdataverse.wnba.wnba_matchup_drapm``
fed offline through its ``matchups=`` hook with this repo's committed regular-season totals
``wnba_stats/matchups/parquet/leagueseasonmatchups_regular-season_totals_{season}.parquet`` (the
``wnba_stats_matchups`` release), which already carry the columns it reads (``off_player_id``,
``def_player_id``, ``partial_poss``, ``player_pts``). stats.wnba.com's ``leagueseasonmatchups`` starts in 2023.

Only this one of the module's three sdv-py models is built. ``wnba_foul_drawing`` and
``wnba_expected_turnovers`` take their expected free throws and turnovers from a Synergy player play-type
mix (``player_mix``: ``play_type``, ``poss``, ``ft_freq`` / ``turnover_freq``) and return zero rows without
one; stats.wnba.com serves no Synergy (0 rows every season, probed 2026-12-13), so neither can be built from
the leaguedash tables, and ``wnba_playtype_ratings`` (Synergy itself) is out for the same reason.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
from sportsdataverse.wnba.wnba_playtype_impact import wnba_matchup_drapm

from .shot_value import REPO, is_early, write_table

MATCHUPS_DIR = REPO / "wnba_stats" / "matchups" / "parquet"
#: stats.wnba.com's first ``leagueseasonmatchups`` season (2022 and earlier answer no rows).
MATCHUPS_START = 2023
#: A season must rate at least this many defenders, else it is not written. Observed minimum over 2023-2026 on
#: 2026-12-13: 115 (2023; 130, 142, 155 in 2024-2026).
MIN_DEFENDERS = 100


def regular_matchups(season: int, matchups_dir: Path) -> pl.DataFrame | None:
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
    names = matchups.select(
        pl.col("def_player_id").alias("player_id"), pl.col("def_player_name").alias("player_name")
    )
    names = names.unique("player_id", keep="first")
    assert d.schema["player_id"] == names.schema["player_id"]  # one id dtype at the join
    return (
        d.join(names, on="player_id", how="left")
        .select(
            pl.lit(season, pl.Int64).alias("season"),
            "player_id",
            "player_name",
            "matchup_drapm",
            "matchup_poss",
        )
        .sort("player_id")
    )


def build_wnba_playtype_impact(
    seasons: list[int], out_dir, *, matchups_dir: Path = MATCHUPS_DIR
) -> list[dict]:
    """Write ``wnba_playtype_impact_matchup_drapm_{season}`` (parquet, csv, rds) for each season.

    Args:
        seasons: Calendar seasons, :data:`MATCHUPS_START` or later.
        out_dir: Output directory.
        matchups_dir: The committed matchups directory. Only the newest season may lack regular-season
            matchups (no file, or no rows: not started); it is then not written. An earlier gap raises
            ``ValueError``.

    Returns:
        ``[{"season", "rows", "paths"}]`` per season written.
    """
    want = sorted(seasons)
    if not want:
        return []
    if want[0] < MATCHUPS_START:
        raise ValueError(
            f"seasons start at {want[0]}; leagueseasonmatchups starts in {MATCHUPS_START}"
        )
    out_dir = Path(out_dir)
    results = []
    for s in want:
        m = regular_matchups(s, matchups_dir)
        if m is None or m.height == 0:
            if s == want[-1]:
                print(
                    f"playtype-impact: season={s} has no regular-season matchups yet; not written",
                    flush=True,
                )
                continue
            raise ValueError(f"season {s} has no regular-season matchups in {matchups_dir}")
        d = matchup_drapm(s, m)
        if d.height < MIN_DEFENDERS and not is_early(s, want[-1]):
            raise ValueError(
                f"season {s}: {d.height} defenders rated, under {MIN_DEFENDERS}; not written"
            )
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"wnba_playtype_impact_matchup_drapm_{s}.parquet"
        write_table(d, path)
        results.append({"season": s, "rows": d.height, "paths": [str(path)]})
        print(
            f"playtype-impact: season={s} matchups={m.height:,} defenders={d.height} -> {path}",
            flush=True,
        )
    return results
