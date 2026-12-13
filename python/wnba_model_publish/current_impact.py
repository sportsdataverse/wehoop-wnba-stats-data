"""WNBA current impact (NM-0407, release ``wnba_current_impact``): the weekly current rating per player.

``wnba_current_impact`` at opening night and every 7 days after it, one row per player per as-of date, from
the games before the date only. The WNBA sibling of hoopR-nba-stats-data ``prior_informed`` (BB-D39): the
same filter, with the WNBA's own box prior models and filter SDs (sportsdataverse
``sportsdataverse.wnba.wnba_current_impact``).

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
from pathlib import Path
from typing import Optional

import polars as pl
from sportsdataverse._rds import write_rds
from sportsdataverse.nba import nba_raw_store_season_frame
from sportsdataverse.nba.nba_box_prior import BoxPriorModel
from sportsdataverse.nba.nba_player_positions import _position_to_num
from sportsdataverse.wnba.wnba_current_impact import wnba_current_impact, wnba_current_impact_prior
from wnba_data_build.io import RDS_CLASS

REPO = Path(__file__).resolve().parents[2]
MODELS_PATH = REPO / "models" / "box_prior_v2.json"
POSS_DIR = REPO / "wnba_stats" / "possessions" / "parquet"

#: The filter's first season: the box prior is walk-forward from 2006 (earlier models learned from later
#: seasons), matching sportsdataverse-py ``tools/fit_current_impact.py``. 2006 is warm-up only.
CURRENT_IMPACT_START = 2006
STEP_DAYS = 7
#: A player is listed on a date while her last game is at most this many days before it (drops retirees).
ACTIVE_DAYS = 365
#: Regular-season game ids (league 10, season type 2).
RS_PREFIX = "102"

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


def load_box_prior_models(path: Path = MODELS_PATH) -> dict[int, BoxPriorModel]:
    """``{season: BoxPriorModel}`` from the committed JSON; a model that learned from its own season raises."""
    import numpy as np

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

    Raises ``ValueError`` when the player log ends before the team log: the player capture is stale
    (wehoop-wnba-stats-raw's 2026 player log once stopped at Jul 22 while the team log ran to Sep 24), and a
    box prior built from it would silently drop every later game. A game missing from the player log alone
    is not staleness: a forfeit (the Aces', Aug 2018) has team lines and no player lines.
    """
    p = _store("leaguegamelog", season, "regular-season_p", raw)
    t = _store("leaguegamelog", season, "regular-season", raw)
    p = p.with_columns(
        pl.col("game_id").cast(pl.Utf8),
        pl.col("player_id").cast(pl.Int64),
        pl.col("team_id").cast(pl.Int64),
    )
    t = t.with_columns(pl.col("game_id").cast(pl.Utf8), pl.col("team_id").cast(pl.Int64))
    last_p, last_t = str(p["game_date"].max())[:10], str(t["game_date"].max())[:10]
    if last_p < last_t:
        raise ValueError(
            f"season {season}: the player leaguegamelog ends {last_p}, the team log {last_t}; "
            "refresh regular-season_p.json in the raw store"
        )
    return p, t


def _height(h: object) -> Optional[float]:
    ft, _, inch = str(h or "").partition("-")
    try:
        return 12.0 * float(ft) + float(inch)
    except ValueError:
        return None


def season_bio(season: int, raw: str) -> pl.DataFrame:
    """``player_id, age, height_in, position_num`` from the season's ``leaguedashplayerbiostats`` and
    ``playerindex``. A player missing from the bio stats gets a null age (the prior centres it at 27)."""
    idx = _store("playerindex", season, None, raw)
    id_col = "person_id" if "person_id" in idx.columns else "player_id"
    static = idx.select(
        pl.col(id_col).cast(pl.Int64).alias("player_id"),
        pl.col("height").map_elements(_height, return_dtype=pl.Float64).alias("height_in"),
        pl.col("position")
        .map_elements(_position_to_num, return_dtype=pl.Float64)
        .alias("position_num"),
    ).unique("player_id", keep="first", maintain_order=True)
    ages = (
        _store("leaguedashplayerbiostats", season, "regular-season_totals", raw)
        .select(pl.col("player_id").cast(pl.Int64), pl.col("age").cast(pl.Float64))
        .unique("player_id", keep="first", maintain_order=True)
    )
    return static.join(ages, on="player_id", how="full", coalesce=True)


def regular_possessions(
    season: int, poss_dir: Path, game_dates: pl.DataFrame
) -> Optional[pl.DataFrame]:
    """The season's regular-season possessions with a full lineup and points, dated; ``None`` if no file."""
    f = Path(poss_dir) / f"wnba_possessions_{season}.parquet"
    if not f.exists():
        return None
    p = pl.read_parquet(f).with_columns(pl.col("game_id").cast(pl.Utf8))
    p = p.filter(pl.col("game_id").str.starts_with(RS_PREFIX)).drop_nulls(["points", *_OFF, *_DEF])
    undated = p.join(game_dates, on="game_id", how="anti")["game_id"].n_unique()
    if undated:
        raise ValueError(
            f"season {season}: {undated} possession games are not in the leaguegamelog"
        )
    return p.join(game_dates, on="game_id", how="inner").with_columns(
        pl.lit(season, pl.Int64).alias("season")
    )


def eval_dates(game_dates: pl.Series) -> list[dt.date]:
    """Opening night, then every :data:`STEP_DAYS` days through the season's last game day."""
    d0, d1 = game_dates.min(), game_dates.max()
    return [d0 + dt.timedelta(days=k) for k in range(0, (d1 - d0).days + 1, STEP_DAYS)]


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
    that season's model) at each as-of date. A season's file holds its as-of dates (:func:`eval_dates`);
    ``season`` is that season and ``off_poss`` / ``def_poss`` count its possessions before the date (0 on
    opening night), and a player is listed while her last game is within :data:`ACTIVE_DAYS` of the date.

    Args:
        seasons: Calendar seasons to write (2007 or later); each needs a box prior model.
        out_dir: Output directory.
        raw_store_dir: Committed wehoop-wnba-stats-raw ``wnba_stats/json`` (local dir or http(s) base).
        poss_dir: The committed possessions directory. Only the newest season may lack a file (not started
            yet): it is then not written. A missing earlier season raises ``ValueError``.
        models: ``{season: BoxPriorModel}``; default :func:`load_box_prior_models`.
        start: The filter's first season (the season before it is read for the window prior).

    Returns:
        ``[{"season", "rows", "path"}]`` per season written.
    """
    models = load_box_prior_models() if models is None else models
    want = sorted(seasons)
    if want[0] <= start:
        raise ValueError(
            f"seasons start at {want[0]}; the filter's first season {start} is warm-up only"
        )
    newest = want[-1]
    if not (Path(poss_dir) / f"wnba_possessions_{newest}.parquet").exists():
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

    def season(s: int) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
        lp, lt = season_logs(s, raw_store_dir)
        dates = lt.select(
            "game_id", pl.col("game_date").cast(pl.Utf8).str.slice(0, 10).str.to_date()
        ).unique("game_id")
        poss = regular_possessions(s, poss_dir, dates)
        if poss is None or poss.height == 0:
            raise ValueError(f"season {s} has no regular-season possessions in {poss_dir}")
        return poss.select(_KEEP), lp, lt

    poss_all, priors, dates = [], [], {}
    prev = season(start - 1)
    for s in run:
        cur = season(s)
        cat = [pl.concat([a, b], how="diagonal_relaxed") for a, b in zip(prev, cur)]
        bio = season_bio(s, raw_store_dir)
        dates[s] = eval_dates(cur[0]["game_date"])
        for d in dates[s]:
            priors.append(wnba_current_impact_prior(cat[1], cat[2], cat[0], bio, models[s], d))
        poss_all.append(cur[0])
        prev = cur
        print(
            f"current-impact: season={s} poss={cur[0].height:,} dates={len(dates[s])}", flush=True
        )

    every = [d for s in want for d in dates[s]]
    rating = wnba_current_impact(
        pl.concat(poss_all, how="diagonal_relaxed"), pl.concat(priors), every
    )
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
        path = out_dir / f"wnba_current_impact_{s}.parquet"
        f.write_parquet(path)
        f.write_csv(path.with_suffix(".csv"))
        write_rds(f, path.with_suffix(".rds"), cls=list(RDS_CLASS))
        results.append({"season": s, "rows": f.height, "path": str(path)})
        print(f"current-impact: season={s} rows={f.height} -> {path}", flush=True)
    return results
