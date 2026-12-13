"""WNBA shot value (release ``wnba_shot_value``): expected points per shooter and per team, by season.

Each regular-season field goal in this repo's committed ``wnba_stats/shots/parquet/shots_{season}.parquet``
(the ``wnba_stats_shots`` release) is scored from its zone with sportsdataverse
``sportsdataverse.wnba.wnba_shot_value.score_shot_xpoints`` (the WNBA has no location booster: it failed the
walk-forward gates, so every shot takes its zone's make rate). The make rates are the season's own
``LeagueAverages``-shaped table, built from the same shots, so the league's expected FG% equals its observed
FG% by construction (checked to 1e-9 before writing) and a shooter's ``points_above_expected`` is relative to
her own season.

The release has no zone columns: :func:`zone_triple` derives ``shot_zone_basic`` / ``_area`` / ``_range``
from ``x_legacy`` / ``y_legacy`` (tenths of a foot from the hoop, ``y`` toward half court) and the play's
``shot_value``. Its boundaries were fitted to stats.wnba.com's own ``shotchartleaguewide`` cell counts
(wehoop-wnba-stats-raw, 1997-2026; checked 2026-12-13): the feed's zones do not follow the three-point arc's
eras (19'9" to 2003, 20'6.25" to 2012, 22'1.75" since 2013), one fixed set of polygons fits every season, and
the arc itself is not needed because ``shot_value`` says which shots are threes. The agreement is measured by
``tests/test_shot_value_playtype.py::test_zone_triple_matches_the_feeds_own_cells`` on a pre-2011 and a
modern fixture season (2008, 2024).

Through 2010 about a fifth of the shots carry no location (``x_legacy == y_legacy == 0``); the feed files the
unlocated twos in its restricted-area cell. Here they form their own ``Unlocated`` cell per shot value, so an
unlocated jumper is not scored as a layup. From 2011 every shot is located and ``(0, 0)`` is a real spot.

Two tables per season (parquet, rds, csv): ``wnba_shot_value_players_{season}`` (one row per shooter: sdv-py
``shooter_talent`` and ``shot_selection_quality`` at ``min_attempts=1``) and ``wnba_shot_value_teams_{season}``
(one row per team, its own shots), plus the model card ``wnba_shot_value_card.json``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import polars as pl
from sportsdataverse.wnba.wnba_shot_value import (
    score_shot_xpoints,
    shooter_talent,
    shot_selection_quality,
)

from .stages import REPO, RS_PREFIX, build_stage, same_id_dtype, sha256

SHOTS_DIR = REPO / "wnba_stats" / "shots" / "parquet"
DATASET = "wnba_shot_value"

#: The first season with shots (the league's first).
SHOT_VALUE_START = 1997
#: A season's players table must list at least this many shooters, else it is not written. Observed minimum
#: over 1997-2026 on 2026-12-13: 95 (1997, eight teams); a full modern season lists 150-240. A floor is a
#: regression detector: never lower it to make a build pass; a re-derivation records the new observation here.
MIN_SHOOTERS = 80
#: Observed FG% must equal expected FG% to this tolerance (it does by construction; 1.1e-16 over 1997-2026).
FG_TOLERANCE = 1e-9
#: The last season with unlocated shots at (0, 0) (19-30% a season 1997-2010, none since).
LAST_UNLOCATED_SEASON = 2010

CARD = {
    "model": "sportsdataverse (sdv-py) wnba_shot_value zone model: score_shot_xpoints, shooter_talent, "
    "shot_selection_quality",
    "inputs": "wehoop-wnba-stats-data wnba_stats/shots/parquet/shots_{season}.parquet (the wnba_stats_shots "
    "release source), regular season; games are the shots' distinct regular-season game ids",
    "row_floor": {"wnba_shot_value_players": MIN_SHOOTERS},
    "caveats": [
        "Zone model only: the WNBA has no location booster (it failed sdv-py's walk-forward gates). Each "
        "shot's make chance is its zone's league make rate that season, from the same shots, so league "
        "expected FG% equals observed FG% by construction.",
        "Zones are derived from x_legacy / y_legacy (shot_value.zone_triple), fitted to stats.wnba.com's "
        "shotchartleaguewide cell counts: 0.9-1.8% of a season's shots fall in another cell since 2001, "
        "2.5-4.0% in 1997-2000 (whose shot files also hold more shots than the feed's table); scripts/check_shot_zones.py prints the per-season share.",
        "Through 2010 about a fifth of the shots have no location (0, 0); they form an Unlocated cell per "
        "shot value instead of the feed's restricted area.",
        "talent_pct uses sdv-py's unfitted k=60 placeholder shrinkage for the WNBA (not fitted on WNBA data).",
        "Point estimates only: talent_pct, raw_above_pct, points_above_expected and selection_quality ship "
        "without standard errors.",
        "Regular season only (game_id prefix 102); the few plays a season naming no team or shooter are "
        "dropped. Players carry ids only (the shots name surnames).",
    ],
}

ZONE_KEYS = ["shot_zone_basic", "shot_zone_area", "shot_zone_range"]
#: The feed's restricted-area cell, where it files a shot with no location.
FEED_RA_CELL = ("Restricted Area", "Center(C)", "Less Than 8 ft.")
UNLOCATED = "Unlocated"
# Zone boundaries in tenths of a foot (fitted to shotchartleaguewide's cell counts; see the module docstring).
RA_RADIUS = 40  # restricted area: within 4 ft of the hoop
PAINT_HALF_WIDTH = 80  # the 16 ft lane
PAINT_DEPTH = 138  # the lane's top, 19 ft from the baseline (the hoop sits 5.25 ft in)
CORNER_Y = 30  # a three at most 3 ft above the hoop is a corner three
BACKCOURT_Y = 422.5  # past half court (basic zone)
BACK_AREA_Y = 400  # area and range call a shot from here on a back-court shot
THREE_LONG_FT = 23.5  # an above-the-break three from here out is "24+ ft." (closer: "16-24 ft.")
CORNER_LONG_FT = 22.0  # the same for a corner three


def zone_triple(shots: pl.DataFrame, season: int) -> pl.DataFrame:
    """``shots`` plus the stats feed's three zone keys, derived from ``x_legacy``, ``y_legacy``, ``shot_value``.

    A shot with no location, or at ``(0, 0)`` through :data:`LAST_UNLOCATED_SEASON`, is ``Unlocated`` in all three keys but the range, which carries
    its value (``"2PT"`` / ``"3PT"``) so the two never share a make rate.
    """
    x, y = pl.col("x_legacy").cast(pl.Float64), pl.col("y_legacy").cast(pl.Float64)
    r = (x**2 + y**2).sqrt()
    ft = r / 10
    ang = pl.arctan2(x, y).degrees().abs()
    three = pl.col("shot_value") == 3
    back = y >= BACK_AREA_Y
    corner = three & (y <= CORNER_Y)
    left = x < 0
    side = pl.when(left).then(pl.lit("Left Side(L)")).otherwise(pl.lit("Right Side(R)"))
    wing = (
        pl.when(left)
        .then(pl.lit("Left Side Center(LC)"))
        .otherwise(pl.lit("Right Side Center(RC)"))
    )
    center = pl.lit("Center(C)")
    basic = (
        pl.when(y > BACKCOURT_Y)
        .then(pl.lit("Backcourt"))
        .when(corner)
        .then(pl.when(left).then(pl.lit("Left Corner 3")).otherwise(pl.lit("Right Corner 3")))
        .when(three)
        .then(pl.lit("Above the Break 3"))
        .when(r < RA_RADIUS)
        .then(pl.lit("Restricted Area"))
        .when((x.abs() <= PAINT_HALF_WIDTH) & (y <= PAINT_DEPTH))
        .then(pl.lit("In The Paint (Non-RA)"))
        .otherwise(pl.lit("Mid-Range"))
    )
    area = (
        pl.when(back)
        .then(pl.lit("Back Court(BC)"))
        .when(corner)
        .then(side)
        .when(three)
        .then(pl.when(ang <= 18).then(center).when(ang <= 60).then(wing).otherwise(side))
        .when(r < 80)
        .then(center)
        .when(r <= 160)
        .then(pl.when(ang <= 30).then(center).otherwise(side))
        .otherwise(pl.when(ang <= 18).then(center).when(ang <= 54).then(wing).otherwise(side))
    )
    rng = (
        pl.when(back)
        .then(pl.lit("Back Court Shot"))
        .when(corner)
        .then(pl.when(ft >= CORNER_LONG_FT).then(pl.lit("24+ ft.")).otherwise(pl.lit("16-24 ft.")))
        .when(three & (ft >= THREE_LONG_FT))
        .then(pl.lit("24+ ft."))
        .when(ft < 8)
        .then(pl.lit("Less Than 8 ft."))
        .when(ft < 16)
        .then(pl.lit("8-16 ft."))
        .when(ft < 24)
        .then(pl.lit("16-24 ft."))
        .otherwise(pl.lit("24+ ft."))
    )
    unlocated = x.is_null() | y.is_null()
    if season <= LAST_UNLOCATED_SEASON:  # (0, 0) was the feed's no-location value
        unlocated = unlocated | ((x == 0) & (y == 0))
    value = pl.when(three).then(pl.lit("3PT")).otherwise(pl.lit("2PT"))
    return shots.with_columns(
        pl.when(unlocated).then(pl.lit(UNLOCATED)).otherwise(basic).alias("shot_zone_basic"),
        pl.when(unlocated).then(pl.lit(UNLOCATED)).otherwise(area).alias("shot_zone_area"),
        pl.when(unlocated).then(value).otherwise(rng).alias("shot_zone_range"),
    )


def regular_shots(season: int, shots_dir: Path) -> Optional[pl.DataFrame]:
    """The season's regular-season field goals in sdv-py's shot-chart shape, zoned; ``None`` if no file.

    Columns: ``season, game_id, team_id, team_tricode, player_id, shot_type, shot_made_flag, x_legacy,
    y_legacy, shot_value`` and :data:`ZONE_KEYS` (ids Int64, ``game_id`` Utf8).
    """
    f = Path(shots_dir) / f"shots_{season}.parquet"
    if not f.exists():
        return None
    return prepare_shots(pl.read_parquet(f), season)


def prepare_shots(raw: pl.DataFrame, season: int) -> pl.DataFrame:
    """Regular-season, attributable field goals of a ``shots_{season}`` frame, typed and zoned."""
    s = raw.select(
        pl.col("game_id").cast(pl.Utf8),
        pl.col("team_id").cast(pl.Int64),
        "team_tricode",
        pl.col("person_id").cast(pl.Int64).alias("player_id"),
        pl.col("shot_value").cast(pl.Int64),
        "shot_result",
        "x_legacy",
        "y_legacy",
    ).filter(
        pl.col("game_id").str.starts_with(RS_PREFIX),
        pl.col("shot_value").is_in([2, 3]),
        # a handful of plays a season (often one) name no shooter or team (team_id 0): not attributable
        pl.col("team_id") > 0,
        pl.col("player_id") > 0,
    )
    return zone_triple(
        s.with_columns(
            pl.lit(season, pl.Int64).alias("season"),
            pl.format("{}PT Field Goal", pl.col("shot_value")).alias("shot_type"),
            (pl.col("shot_result") == "Made").cast(pl.Int64).alias("shot_made_flag"),
        ).drop("shot_result"),
        season,
    )


def zone_cells(shots: pl.DataFrame, feed: dict, season: int) -> pl.DataFrame:
    """Derived vs stats.wnba.com cell counts: ``ZONE_KEYS``, ``feed`` (its FGA), ``ours`` (shots there).

    *shots* is a ``shots_{season}`` frame (every game: the feed counts them all); *feed* the season's
    ``shotchartleaguewide`` payload. The feed files an unlocated two in its restricted-area cell, so the
    Unlocated 2PT cell is moved there; the few unlocated threes stay in their own cell and count as
    misplaced. :func:`misplaced_share` turns the result into one number (``scripts/check_shot_zones.py``).
    """
    rs = feed["resultSets"][0]
    official = pl.DataFrame(rs["rowSet"], schema=rs["headers"], orient="row").select(
        pl.col("SHOT_ZONE_BASIC").alias("shot_zone_basic"),
        pl.col("SHOT_ZONE_AREA").alias("shot_zone_area"),
        pl.col("SHOT_ZONE_RANGE").alias("shot_zone_range"),
        pl.col("FGA").alias("feed"),
    )
    z = zone_triple(shots.filter(pl.col("shot_value").is_in([2, 3])), season)
    two = (pl.col("shot_zone_basic") == UNLOCATED) & (pl.col("shot_value") == 2)
    z = z.with_columns(
        pl.when(two).then(pl.lit(v)).otherwise(pl.col(k)).alias(k)
        for k, v in zip(ZONE_KEYS, FEED_RA_CELL)
    )
    ours = z.group_by(ZONE_KEYS).agg(pl.len().alias("ours"))
    return official.join(ours, on=ZONE_KEYS, how="full", coalesce=True).fill_null(0)


def misplaced_share(cells: pl.DataFrame) -> float:
    """The share of the derived shots that sit in a different cell than the feed counts."""
    return (cells["ours"] - cells["feed"]).abs().sum() / 2 / cells["ours"].sum()


def league_averages(shots: pl.DataFrame) -> pl.DataFrame:
    """The season's ``LeagueAverages``-shaped table: one row per zone triple, its ``fga``, ``fgm``, ``fg_pct``."""
    return (
        shots.group_by(ZONE_KEYS)
        .agg(
            pl.len().cast(pl.Int64).alias("fga"),
            pl.col("shot_made_flag").sum().cast(pl.Int64).alias("fgm"),
        )
        .with_columns((pl.col("fgm") / pl.col("fga")).alias("fg_pct"))
        .sort(ZONE_KEYS)
    )


def score_season(
    shots: pl.DataFrame,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """``(scored, players, teams)`` for one season's zoned regular-season shots."""
    season = shots["season"].first()
    scored = score_shot_xpoints(shots, league_averages(shots))
    missing = scored["base_fg_pct"].null_count()
    if missing:
        raise ValueError(f"season {season}: {missing} shots have no zone make rate; not written")
    sums = [
        pl.len().cast(pl.Int64).alias("fga"),
        pl.col("shot_made_flag").sum().cast(pl.Int64).alias("fgm"),
        pl.col("actual_points").sum().alias("points"),
        pl.col("xpoints").sum().alias("xpoints"),
    ]
    talent = shooter_talent(scored, min_attempts=1)
    selection = shot_selection_quality(scored, min_attempts=1).drop("n_att")
    totals = scored.group_by("player_id").agg(*sums)
    same_id_dtype(totals, talent, selection, key="player_id")
    players = (
        totals.join(
            talent.drop("n_att", "actual_makes"),
            on="player_id",
            how="left",
            validate="1:1",
        )
        .join(selection, on="player_id", how="left", validate="1:1")
        .select(pl.lit(season, pl.Int64).alias("season"), pl.all())
        .sort("player_id")
    )
    teams = (
        scored.group_by("team_id")
        .agg(pl.col("team_tricode").first(), *sums)
        .with_columns(
            (pl.col("points") - pl.col("xpoints")).alias("points_above_expected"),
            (pl.col("fgm") / pl.col("fga")).alias("fg_pct"),
            (pl.col("xpoints") / pl.col("fga")).alias("xev_per_shot"),
            (pl.col("points") / pl.col("fga")).alias("pps"),
        )
        .select(pl.lit(season, pl.Int64).alias("season"), pl.all())
        .sort("team_id")
    )
    return scored, players, teams


def shot_value_season(
    season: int, shots_dir: Path
) -> Optional[tuple[dict[str, pl.DataFrame], dict[str, Any]]]:
    """One season's tables and model-card numbers (``None``: no shots file)."""
    shots = regular_shots(season, shots_dir)
    if shots is None or shots.height == 0:
        return None
    scored, players, teams = score_season(shots)
    n = scored.height
    fg, xfg = scored["shot_made_flag"].sum() / n, scored["base_fg_pct"].sum() / n
    if abs(fg - xfg) > FG_TOLERANCE:
        raise ValueError(
            f"season {season}: observed FG% {fg:.6f} vs expected {xfg:.6f}; not written"
        )
    meta = {
        "games": scored["game_id"].n_unique(),
        "shots": n,
        "teams": teams.height,
        "unlocated_shots": int((scored["shot_zone_basic"] == UNLOCATED).sum()),
        "fg_pct": fg,
        "xfg_pct": xfg,
        "points": float(scored["actual_points"].sum()),
        "xpoints": float(scored["xpoints"].sum()),
        "inputs": {f"shots_{season}.parquet": sha256(Path(shots_dir) / f"shots_{season}.parquet")},
    }
    print(
        f"shot-value: season={season} shots={n:,} shooters={players.height} teams={teams.height} "
        f"fg%={fg:.5f} xfg%={xfg:.5f} pts={meta['points']:.0f} xpts={meta['xpoints']:.1f}",
        flush=True,
    )
    return {
        f"{DATASET}_players_{season}": players,
        f"{DATASET}_teams_{season}": teams,
    }, meta


def build_wnba_shot_value(
    seasons: list[int],
    out_dir,
    *,
    shots_dir: Path = SHOTS_DIR,
    allow_partial: bool = False,
) -> list[dict]:
    """Write ``wnba_shot_value_{players,teams}_{season}`` (parquet, csv, rds) for each season.

    Args:
        seasons: Calendar seasons, :data:`SHOT_VALUE_START` or later.
        out_dir: Output directory.
        shots_dir: The committed shots directory.
        allow_partial: The newest season is in progress (its floor waits, see :mod:`.stages`).

    Returns:
        One model-card row per season written (``rows``, ``games``, ``fg_pct``, ``xfg_pct``, ...).
    """
    if not seasons:
        return []
    if min(seasons) < SHOT_VALUE_START:
        raise ValueError(f"seasons start at {min(seasons)}; shots start in {SHOT_VALUE_START}")
    return build_stage(
        "shot-value",
        seasons,
        Path(out_dir),
        lambda s: shot_value_season(s, shots_dir),
        floor_table=f"{DATASET}_players",
        floor=MIN_SHOOTERS,
        allow_partial=allow_partial,
    )
