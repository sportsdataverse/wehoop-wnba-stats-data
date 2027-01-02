"""WNBA current impact (NM-0407, release ``wnba_current_impact``): the weekly current rating per player.

``wnba_current_impact`` at opening night, every 7 days after it and the day after the last game (for the newest
season its last game day too), one row per player per as-of date, from the games before the date only. The
WNBA sibling of hoopR-nba-stats-data ``prior_informed`` (BB-D39): the same filter, with the WNBA's own box
prior models and filter SDs (sportsdataverse ``sportsdataverse.wnba.wnba_current_impact``).

Inputs are read offline:

* possessions: this repo's committed ``wnba_stats/possessions/parquet/wnba_possessions_{season}.parquet``
  (regular season, ``102`` game ids, full lineups), the same files the SDs were fitted on;
* box lines (``leaguegamelog`` player ``regular-season_p`` and team ``regular-season``), ``playerindex`` and
  ``leaguedashplayerbiostats``: the committed wehoop-wnba-stats-raw store (a local ``wnba_stats/json``
  checkout or an http(s) base). A capture missing from the store fails the run.

The box prior models are fitted by sportsdataverse-py ``tools/fit_box_prior_v2.py --league wnba``
(walk-forward: the model for season ``s`` learned from earlier seasons only) and committed here as
:data:`MODELS_PATH` by ``scripts/export_box_prior_models.py``.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Callable, Optional

import polars as pl
from sportsdataverse._rds import write_rds
from sportsdataverse.nba import nba_raw_store_season_frame
from sportsdataverse.nba.nba_box_prior import BoxPriorModel, apply_box_prior, box_prior_features
from sportsdataverse.nba.nba_current_impact import center_current_impact
from sportsdataverse.nba.nba_player_positions import _position_to_num
from sportsdataverse.nba.nba_reml_rapm import nba_reml_rapm
from sportsdataverse.wnba.wnba_current_impact import (
    WNBA_BOX_PRIOR_PAD_POSS,
    wnba_current_impact,
    wnba_current_impact_prior,
)
from wnba_data_build.io import RDS_CLASS

REPO = Path(__file__).resolve().parents[2]
MODELS_PATH = REPO / "models" / "box_prior_v2.json"
#: The same walk-forward box priors fitted without a player's listed height and position (age and every box
#: rate stay): sportsdataverse-py ``tools/fit_box_prior_v2.py --league wnba --height-free``. Read in place of
#: :data:`MODELS_PATH` only while :data:`HEIGHT_FREE_ENV` is ``1``. Off by default and never published:
#: the CLI refuses to upload with it (models/REGISTRY.md).
HEIGHT_FREE_MODELS_PATH = MODELS_PATH.with_name("box_prior_v2_height_free.json")
HEIGHT_FREE_ENV = "SDV_BOX_PRIOR_HEIGHT_FREE"
POSS_DIR = REPO / "wnba_stats" / "possessions" / "parquet"

#: The filter's first season: the box prior is walk-forward from 2006 (earlier models learned from later
#: seasons), matching sportsdataverse-py ``tools/fit_current_impact.py``. 2006 is warm-up only.
CURRENT_IMPACT_START = 2006
STEP_DAYS = 7
#: A player is listed on a date while her last game is at most this many days before it (drops retirees).
ACTIVE_DAYS = 365
#: Regular-season game ids (league 10, season type 2).
RS_PREFIX = "102"
#: Team-log games with no player lines: the Aces' forfeit at Washington, Aug 3 2018.
NO_PLAYER_LINES = frozenset({"1021800162"})
#: Team-log games with no compiled possessions: that forfeit, and two games whose stats.wnba.com
#: play-by-play has no actions (1998, 2006; checked 2026-12-13 over 1997-2026 against wehoop-wnba-stats-raw).
NO_POSSESSIONS = NO_PLAYER_LINES | {"1020600130", "1029800096"}
#: A season's file must list at least this many players on its last as-of date (a WNBA season rates
#: about 150; the 2020 bubble 144), so a near-empty build fails instead of uploading. Not checked in the
#: season in progress's first :data:`EARLY_DAYS` days (its first weeks list fewer).
MIN_PLAYERS_LAST_DATE = 100
EARLY_DAYS = 14
#: A player missing from a season's biostats takes her latest earlier season's age plus the gap, up to this
#: many seasons back.
AGE_LOOKBACK = 3
#: The newest season is in progress while its last team-log game is at most this many days before the run.
IN_SEASON_DAYS = 7
#: In the season in progress, at most this many game days at the end of the team log may lack possessions
#: (possessions are built a day behind); more, or any gap in a finished season, raises.
TAIL_GAME_DAYS = 2

#: BB-D38 columns ``wnba_player_impact`` appends to its Regular Season rows (:func:`box_prior_columns`).
D38_COLUMNS = ["o_box_prior", "d_box_prior", "box_prior", "o_reml_rapm", "d_reml_rapm", "reml_rapm"]

_OFF = [f"off_player_{i}" for i in range(1, 6)]
_DEF = [f"def_player_{i}" for i in range(1, 6)]
_KEEP = [
    "game_id",
    "game_date",
    "season",
    "points",
    "offense_team_id",
    "defense_team_id",
    *_OFF,
    *_DEF,
]


def model_record(m: BoxPriorModel) -> dict:
    """A :class:`BoxPriorModel` as a JSON-able dict (the :data:`MODELS_PATH` record)."""
    return {
        "season": int(m.season),
        "train_seasons": [int(s) for s in m.train_seasons],
        "feature_names": list(m.feature_names),
        "o_coef": m.o_coef.tolist(),
        "o_intercept": m.o_intercept.tolist(),
        "d_coef": m.d_coef.tolist(),
        "d_intercept": m.d_intercept.tolist(),
    }


def height_free() -> bool:
    """Whether this process builds the box prior columns and the current rating without height and position."""
    return os.environ.get(HEIGHT_FREE_ENV, "") == "1"


def load_box_prior_models(path: Optional[Path] = None) -> dict[int, BoxPriorModel]:
    """``{season: BoxPriorModel}`` from the committed JSON; a model that learned from its own season raises.

    ``path`` defaults to :data:`MODELS_PATH`, or to :data:`HEIGHT_FREE_MODELS_PATH` while :func:`height_free`.
    """
    import numpy as np

    if path is None:
        path = HEIGHT_FREE_MODELS_PATH if height_free() else MODELS_PATH
    out = {}
    for r in json.loads(Path(path).read_text(encoding="utf-8"))["models"]:
        m = BoxPriorModel(
            feature_names=r["feature_names"],
            o_coef=np.asarray(r["o_coef"]),
            o_intercept=np.asarray(r["o_intercept"]),
            d_coef=np.asarray(r["d_coef"]),
            d_intercept=np.asarray(r["d_intercept"]),
            season=int(r["season"]),
            train_seasons=[int(s) for s in r["train_seasons"]],
        )
        if m.season in m.train_seasons:
            raise ValueError(f"the {m.season} box prior learned from its own season")
        out[m.season] = m
    return out


def _store(endpoint: str, season: int, variant: Optional[str], raw: str) -> pl.DataFrame:
    f = nba_raw_store_season_frame(endpoint, season, variant, raw_store_dir=raw)
    if f is None:
        raise ValueError(f"{endpoint}/{season}/{variant or ''} is not in the raw store {raw}")
    return f


def season_logs(season: int, raw: str) -> tuple[pl.DataFrame, pl.DataFrame]:
    """``(player, team)`` regular-season ``leaguegamelog`` lines for a season, ids typed.

    Raises ``ValueError`` when a team-log game has no player lines: the player capture is stale
    (wehoop-wnba-stats-raw's 2026 player log once stopped at Jul 22 while the team log ran to Sep 24), and a
    box prior built from it would silently drop every later game. :data:`NO_PLAYER_LINES` (a forfeit) is
    the known exception.
    """
    p = _store("leaguegamelog", season, "regular-season_p", raw)
    t = _store("leaguegamelog", season, "regular-season", raw)
    p = p.with_columns(
        pl.col("game_id").cast(pl.Utf8),
        pl.col("player_id").cast(pl.Int64),
        pl.col("team_id").cast(pl.Int64),
    )
    t = t.with_columns(pl.col("game_id").cast(pl.Utf8), pl.col("team_id").cast(pl.Int64))
    gone = t.filter(
        ~pl.col("game_id").is_in(p["game_id"].unique().implode())
        & ~pl.col("game_id").str.zfill(10).is_in(list(NO_PLAYER_LINES))
    )
    if gone.height:
        raise ValueError(
            f"season {season}: {gone['game_id'].n_unique()} team-log games have no player lines, the latest "
            f"{str(gone['game_date'].max())[:10]}; refresh regular-season_p.json in the raw store"
        )
    return p, t


def _height(h: object) -> Optional[float]:
    ft, _, inch = str(h or "").partition("-")
    try:
        return 12.0 * float(ft) + float(inch)
    except ValueError:
        return None


def filled_ages(season: int, ages_of: Callable[[int], Optional[pl.DataFrame]]) -> pl.DataFrame:
    """``player_id, age`` for ``season``: her own, else her latest earlier season's (up to :data:`AGE_LOOKBACK`
    back) plus the gap. ``ages_of(year)`` gives that season's ``player_id, age`` rows, or None.

    sportsdataverse-py ``tools/fit_box_prior_v2.py`` (whose priors the gate scored) fills from the nearest
    captured season in either direction, with no limit; this reads earlier seasons only, so a season's file
    never depends on later seasons. A player with no age in her season or the three before stays null."""
    frames = []
    for k in range(AGE_LOOKBACK + 1):
        a = ages_of(season - k)
        if a is not None and a.height:
            frames.append(
                a.select(
                    pl.col("player_id").cast(pl.Int64),
                    (pl.col("age").cast(pl.Float64) + k).alias("age"),
                    pl.lit(k).alias("k"),
                ).drop_nulls("age")
            )
    if not frames:
        return pl.DataFrame(schema={"player_id": pl.Int64, "age": pl.Float64})
    return (
        pl.concat(frames).sort("k").unique("player_id", keep="first", maintain_order=True).drop("k")
    )


def season_bio(season: int, raw: str) -> pl.DataFrame:
    """``player_id, age, height_in, position_num`` from the raw store: :func:`filled_ages` over
    ``leaguedashplayerbiostats`` and the season's ``playerindex`` (:func:`bio_frame`)."""

    own = _store("leaguedashplayerbiostats", season, "regular-season_totals", raw)

    def ages_of(y: int) -> Optional[pl.DataFrame]:
        if y == season:
            return own
        return nba_raw_store_season_frame(
            "leaguedashplayerbiostats", y, "regular-season_totals", raw_store_dir=raw
        )

    return bio_frame(filled_ages(season, ages_of), _store("playerindex", season, None, raw))


def bio_frame(ages: pl.DataFrame, idx: pl.DataFrame) -> pl.DataFrame:
    """``player_id, age, height_in, position_num`` from ``player_id, age`` rows and a ``playerindex`` frame.

    A player missing from the ages gets a null age (the prior centers it at 27). Height and position are
    the season's own ``playerindex`` (the fit tool read its newest season's), null where it has none."""
    id_col = "person_id" if "person_id" in idx.columns else "player_id"
    static = idx.select(
        pl.col(id_col).cast(pl.Int64).alias("player_id"),
        pl.col("height").map_elements(_height, return_dtype=pl.Float64).alias("height_in"),
        pl.col("position")
        .map_elements(_position_to_num, return_dtype=pl.Float64)
        .alias("position_num"),
    ).unique("player_id", keep="first", maintain_order=True)
    ages = ages.select(pl.col("player_id").cast(pl.Int64), pl.col("age").cast(pl.Float64)).unique(
        "player_id", keep="first", maintain_order=True
    )
    return static.join(ages, on="player_id", how="full", coalesce=True)


def box_prior_columns(
    poss: pl.DataFrame,
    player_logs: pl.DataFrame,
    team_logs: pl.DataFrame,
    bio: pl.DataFrame,
    model: BoxPriorModel,
) -> pl.DataFrame:
    """The BB-D38 columns for one regular season: ``player_id`` + :data:`D38_COLUMNS`.

    The box prior v2 on the season's box lines (WNBA padding), and ``nba_reml_rapm(penalty="fixed")``:
    RAPM shrunk toward it at the WNBA adjusted-RAPM penalty (the ``v2_fixed`` rule the WNBA box-prior
    gate measured, sportsdataverse-py ``tests/fixtures/wnba_box_prior_v2``). Per 100, ``d`` positive =
    good defense.
    """
    poss = poss.with_columns(pl.col("game_id").cast(pl.Utf8))
    poss = poss.filter(pl.col("game_id").str.starts_with(RS_PREFIX)).drop_nulls(
        ["points", *_OFF, *_DEF]
    )
    feats = box_prior_features(player_logs, team_logs, poss, bio, pad_poss=WNBA_BOX_PRIOR_PAD_POSS)
    prior = apply_box_prior(feats, model)
    pd_ = {r[0]: (r[1], r[2]) for r in prior.select("player_id", "o_prior", "d_prior").iter_rows()}
    rating = nba_reml_rapm(poss, pd_, penalty="fixed", league_id="10")
    return prior.select(
        "player_id",
        pl.col("o_prior").alias("o_box_prior"),
        pl.col("d_prior").alias("d_box_prior"),
        "box_prior",
    ).join(
        rating.select("player_id", "o_reml_rapm", "d_reml_rapm", "reml_rapm"),
        on="player_id",
        how="full",
        coalesce=True,
    )


def regular_possessions(
    season: int, poss_dir: Path, game_dates: pl.DataFrame, *, allow_tail: bool = False
) -> Optional[pl.DataFrame]:
    """The season's regular-season possessions with a full lineup and points, dated; ``None`` if no file.

    Raises ``ValueError`` when a possession game is not in the team log, or a team-log game has no
    possessions (a stale or partial possessions file) other than :data:`NO_POSSESSIONS`. With
    ``allow_tail`` (the season in progress), team-log games on up to :data:`TAIL_GAME_DAYS` game days
    after the last possession day are left out with a warning instead: possessions are built a day behind
    the team log.
    """
    f = Path(poss_dir) / f"wnba_possessions_{season}.parquet"
    if not f.exists():
        return None
    p = pl.read_parquet(f).with_columns(
        pl.col("game_id").cast(pl.Utf8),
        *[pl.col(c).cast(pl.Int64) for c in (*_OFF, *_DEF, "offense_team_id", "defense_team_id")],
    )
    p = p.filter(pl.col("game_id").str.starts_with(RS_PREFIX)).drop_nulls(["points", *_OFF, *_DEF])
    undated = p.join(game_dates, on="game_id", how="anti")["game_id"].n_unique()
    if undated:
        raise ValueError(
            f"season {season}: {undated} possession games are not in the leaguegamelog"
        )
    missing = game_dates.join(p.select("game_id").unique(), on="game_id", how="anti").filter(
        ~pl.col("game_id").str.zfill(10).is_in(list(NO_POSSESSIONS))
    )
    last = game_dates.join(p.select("game_id").unique(), on="game_id")["game_date"].max()
    tail = (
        allow_tail
        and missing.height
        and last is not None
        and missing["game_date"].min() > last
        and missing["game_date"].n_unique() <= TAIL_GAME_DAYS
    )
    if tail:
        print(
            f"::warning::season {season}: {missing.height} team-log games after {last} have no possessions "
            "yet; rated through it",
            flush=True,
        )
        missing = missing.head(0)
    if missing.height:
        raise ValueError(
            f"season {season}: {missing.height} team-log games have no possessions, the latest "
            f"{missing['game_date'].max()}; rebuild wnba_possessions_{season}.parquet"
        )
    return p.join(game_dates, on="game_id", how="inner").with_columns(
        pl.lit(season, pl.Int64).alias("season")
    )


def eval_dates(game_dates: pl.Series) -> list[dt.date]:
    """Opening night, every :data:`STEP_DAYS` days after it, and the day after the last game day so far
    (a rating reads games before its date: without it the season's last days would never be read)."""
    d0, d1 = game_dates.min(), game_dates.max()
    # the last date moves each week in season: a week's day-after date is replaced by the next week's
    return [
        *(d0 + dt.timedelta(days=k) for k in range(0, (d1 - d0).days + 1, STEP_DAYS)),
        d1 + dt.timedelta(days=1),
    ]


def with_prior(rated: pl.DataFrame, prior: pl.DataFrame) -> pl.DataFrame:
    """``rated`` (rows of one date) with that date's own box prior in force instead of the one it was read at.

    A rating is the prior plus the filter's deviation, and a date's deviation comes from the games before it,
    so the prior in force on the date only shifts the level (a player the prior does not list gets 0). The twin
    of hoopR-nba-stats-data ``prior_informed.with_prior``: change both together.
    """
    own = prior.select("player_id", _o="o_prior", _d="d_prior")
    return (
        rated.join(own, on="player_id", how="left", maintain_order="left")
        .with_columns(pl.col("_o", "_d").fill_null(0.0))
        .with_columns(
            o_current_impact=pl.col("o_current_impact") - pl.col("o_prior") + pl.col("_o"),
            d_current_impact=pl.col("d_current_impact") - pl.col("d_prior") + pl.col("_d"),
            o_prior="_o",
            d_prior="_d",
        )
        .with_columns(current_impact=pl.col("o_current_impact") + pl.col("d_current_impact"))
        .select(rated.columns)
    )


def _today() -> dt.date:
    return dt.date.today()


def build_wnba_current_impact(
    seasons: list[int],
    out_dir,
    *,
    raw_store_dir: str,
    poss_dir: Path = POSS_DIR,
    models: Optional[dict[int, BoxPriorModel]] = None,
    start: int = CURRENT_IMPACT_START,
) -> list[dict]:
    """Write ``wnba_current_impact_{season}.parquet`` (+ ``.csv``, ``.rds``) for each season in ``seasons``.

    The filter runs over every regular season from :data:`CURRENT_IMPACT_START` to ``max(seasons)``, with a
    window box prior (``wnba_current_impact_prior``: the 365 days of box lines before the date, scored with
    that season's model) at each as-of date. A season's file holds its as-of dates (:func:`eval_dates`); the
    newest one's also holds its last game day, so its last two dates are the ratings before and after the last
    night of games. That day is rated with its own prior, and adding it changes no other date (:func:`with_prior`).
    ``season`` is that season and ``off_poss`` / ``def_poss`` count its possessions before the date (0 on
    opening night), and a player is listed while her last game is within :data:`ACTIVE_DAYS` of the date.
    Zero is league average: each date's ratings are shifted by one amount per side
    (``center_current_impact``), so gaps between players and ranks don't move.

    Args:
        seasons: Calendar seasons to write (2007 or later); each needs a box prior model.
        out_dir: Output directory.
        raw_store_dir: Committed wehoop-wnba-stats-raw ``wnba_stats/json`` (local dir or http(s) base).
        poss_dir: The committed possessions directory. Only the newest season may lack regular-season
            possessions (no file, or no rows: not started yet); it is then not written. A missing earlier
            season raises ``ValueError``.
        models: ``{season: BoxPriorModel}``; default :func:`load_box_prior_models`.
        start: The filter's first season (the season before it is read for the window prior).

    Returns:
        ``[{"season", "rows", "path"}]`` per season written.
    """
    want = sorted(seasons)
    if not want:
        return []
    models = load_box_prior_models() if models is None else models
    if want[0] <= start:
        raise ValueError(
            f"seasons start at {want[0]}; the filter's first season {start} is warm-up only"
        )
    newest = want[-1]
    nf = Path(poss_dir) / f"wnba_possessions_{newest}.parquet"
    started = nf.exists() and (
        pl.scan_parquet(nf)
        .filter(pl.col("game_id").cast(pl.Utf8).str.starts_with(RS_PREFIX))
        .select(pl.len())
        .collect()
        .item()
        > 0
    )
    if not started:
        print(f"current-impact: season={newest} has no possessions yet; not written", flush=True)
        want = [w for w in want if w != newest]
        if not want:
            return []
    run = range(start, want[-1] + 1)
    missing = [s for s in run if s not in models]
    if missing:
        raise ValueError(f"no box prior model for seasons {missing}")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    live: set[int] = (
        set()
    )  # the season in progress (newest written, last game within IN_SEASON_DAYS)

    def season(s: int) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
        lp, lt = season_logs(s, raw_store_dir)
        dates = lt.select(
            "game_id", pl.col("game_date").cast(pl.Utf8).str.slice(0, 10).str.to_date()
        ).unique("game_id")
        if s == want[-1] and (_today() - dates["game_date"].max()).days <= IN_SEASON_DAYS:
            live.add(s)
        poss = regular_possessions(s, poss_dir, dates, allow_tail=s in live)
        if poss is None or poss.height == 0:
            raise ValueError(f"season {s} has no regular-season possessions in {poss_dir}")
        return poss.select(_KEEP), lp, lt

    poss_all, priors, dates, night = [], [], {}, None
    prev = season(start - 1)
    for s in run:
        cur = season(s)
        cat = [pl.concat([a, b], how="diagonal_relaxed") for a, b in zip(prev, cur)]
        bio = season_bio(s, raw_store_dir)
        dates[s] = eval_dates(cur[0]["game_date"])
        for d in dates[s]:
            priors.append(wnba_current_impact_prior(cat[1], cat[2], cat[0], bio, models[s], d))
        last_day = cur[0]["game_date"].max()
        if s == run[-1] and last_day not in dates[s]:
            # Kept out of `priors`: the filter would re-read it for that night's games and move the newest date.
            own = wnba_current_impact_prior(cat[1], cat[2], cat[0], bio, models[s], last_day)
            night = (last_day, own)
            dates[s] = sorted([*dates[s], last_day])
        poss_all.append(cur[0])
        prev = cur
        print(
            f"current-impact: season={s} poss={cur[0].height:,} dates={len(dates[s])}", flush=True
        )

    every = [d for s in want for d in dates[s]]
    played = pl.concat(poss_all, how="diagonal_relaxed")
    rating = wnba_current_impact(played, pl.concat(priors), every)
    if night:
        on = pl.col("as_of") == night[0]
        rating = pl.concat([rating.filter(~on), with_prior(rating.filter(on), night[1])])
        rating = rating.sort("as_of", "player_id")
    # After the night's prior goes in, so that date has the same zero as the others.
    rating = center_current_impact(rating, played)
    results = []
    for s in want:
        f = (
            rating.filter(pl.col("as_of").is_in(dates[s]))
            .filter(pl.col("last_game_date") >= pl.col("as_of") - pl.duration(days=ACTIVE_DAYS))
            # The filter's season/possessions are those of the last game before the date: at opening night
            # last season's. Publish the date's own season and its possessions (none yet).
            .with_columns(
                *[
                    pl.when(pl.col("season") == s).then(pl.col(c)).otherwise(0).alias(c)
                    for c in ("off_poss", "def_poss")
                ],
                pl.lit(s, pl.Int64).alias("season"),
            )
        )
        last = f.filter(pl.col("as_of") == dates[s][-1]).height
        early = s in live and (_today() - dates[s][0]).days < EARLY_DAYS
        if not early and last < MIN_PLAYERS_LAST_DATE:
            raise ValueError(
                f"season {s}: {last} players on {dates[s][-1]}, under {MIN_PLAYERS_LAST_DATE}; not written"
            )
        path = out_dir / f"wnba_current_impact_{s}.parquet"
        f.write_parquet(path)
        f.write_csv(path.with_suffix(".csv"))
        write_rds(f, path.with_suffix(".rds"), cls=list(RDS_CLASS))
        results.append({"season": s, "rows": f.height, "path": str(path)})
        print(f"current-impact: season={s} rows={f.height} -> {path}", flush=True)
    return results
