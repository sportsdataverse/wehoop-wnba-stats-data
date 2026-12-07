"""wnba.com "Inside the Game" tracking leaderboards (stages 18-19).

The WNBA twin of hoopR-nba-stats-data's ``reshape/inside_the_game.py``: same column
names, same ``season_type`` slugs, same dtypes, so sdv-db serves the two leagues'
tables from one model. stats.wnba.com answers two of the six NBA endpoints --
``shotqualityleaders`` and ``gravityleaders`` (LeagueID 10).

Neither uses the ``resultSets`` envelope: each payload is ``{params, <rows key>:
[{row}, ...]}``, so they have their own builder. The rows key is the registry's
``result_set``. The raw store keeps one payload per season type, swept by the shared
engine (``sportsdataverse.scrape.stats.endpoints.season_variants``)::

    {endpoint}/{season}/regular-season.json
    {endpoint}/{season}/playoffs.json

The filename is the provenance: its stem publishes as ``season_type``. Upstream runs
its words together (``AVGSHOTQUALITY``), so each dataset carries an explicit map to
snake_case. The declared model (``models.py``) fixes the order and the dtypes (ids
Int64); an upstream column the model does not know is kept after them, with a
warning, rather than dropped.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl

from . import raw
from .datasets import Dataset
from .models import polars_schema

_PLAYER = {
    "PLAYERID": "player_id",
    "FIRSTNAME": "first_name",
    "LASTNAME": "last_name",
    "PLAYERNAME": "player_name",
    "JERSEYNUM": "jersey_num",
    "TEAMID": "team_id",
    "TEAMCITY": "team_city",
    "TEAMNAME": "team_name",
    "TEAMABBREVIATION": "team_abbreviation",
    "GAMESPLAYED": "games_played",
}

_SHOT_QUALITY = {
    **_PLAYER,
    "MINSHOTQUALITYONMAKE": "min_shot_quality_on_make",
    "FGPCT": "fg_pct",
    "FGPCTABOVEEXPECTED": "fg_pct_above_expected",
    "FG3PCT": "fg3_pct",
    "FG3PCTABOVEEXPECTED": "fg3_pct_above_expected",
    "AVGDEFENSIVEHANDHEIGHT": "avg_defensive_hand_height",
    "AVGDEFENDERBALLDISTANCE": "avg_defender_ball_distance",
    "AVGSHOOTERSPEED": "avg_shooter_speed",
    "AVGROTATIONDEGREES": "avg_rotation_degrees",
    "AVGDEFENDERPRESSURESCORE": "avg_defender_pressure_score",
}
for _up, _snake in (
    ("AVGSHOTQUALITY", "avg_shot_quality"),
    ("AVGMADESHOTQUALITY", "avg_made_shot_quality"),
    ("AVGMISSEDSHOTQUALITY", "avg_missed_shot_quality"),
):
    _SHOT_QUALITY |= {_up: _snake, f"{_up}2PT": f"{_snake}_2pt", f"{_up}3PT": f"{_snake}_3pt"}

_GRAVITY = {**_PLAYER, "GRAVITYSCORE": "gravity_score", "AVGGRAVITYSCORE": "avg_gravity_score"}
for _up, _snake in (
    ("ONBALLPERIMETER", "on_ball_perimeter"),
    ("OFFBALLPERIMETER", "off_ball_perimeter"),
    ("ONBALLINTERIOR", "on_ball_interior"),
    ("OFFBALLINTERIOR", "off_ball_interior"),
):
    _GRAVITY |= {
        f"{_up}FRAMES": f"{_snake}_frames",
        f"{_up}GRAVITYSCORE": f"{_snake}_gravity_score",
        f"AVG{_up}GRAVITYSCORE": f"avg_{_snake}_gravity_score",
    }

#: dataset key -> upstream-name map; unmapped names fall back to lower-case.
RENAMES: dict[str, dict[str, str]] = {"shot_quality": _SHOT_QUALITY, "gravity": _GRAVITY}

#: Season-type slugs a capture may carry (the engine sweeps these two). Any other
#: filename is a capture this builder was not written for, so it raises rather than
#: binding rows nobody can label.
SEASON_TYPES = ("regular-season", "playoffs")

#: Join keys a release must never ship empty (a renamed upstream id would otherwise
#: publish as an all-null column that still passes the dtype check).
_KEYS = ("player_id", "team_id")


def snake(name: str, mapping: dict[str, str]) -> str:
    """The published name of one upstream column."""
    base, rank = (name[: -len("_RANK")], "_rank") if name.endswith("_RANK") else (name, "")
    return mapping.get(base, base.lower()) + rank


def _conform(df: pl.DataFrame, key: str) -> pl.DataFrame:
    """Cast to the declared schema (declared columns first, extras kept after)."""
    schema = polars_schema(key)
    for c, t in schema.items():
        # a cast to Int64 truncates a fraction silently; an id or count that stops
        # being whole is an upstream change to look at, not to round away
        if t == pl.Int64 and c in df.columns and df.schema[c].is_float():
            if df.filter(pl.col(c) % 1 != 0).height:
                raise ValueError(f"{key}: {c} has fractional values; ids and counts must be whole")
    missing = [c for c in schema if c not in df.columns]
    extra = [c for c in df.columns if c not in schema]
    if missing or extra:
        print(f"warn {key}: upstream columns changed; missing {missing}, new {extra}")
    return df.select(
        *(
            pl.col(c).cast(t) if c in df.columns else pl.lit(None, dtype=t).alias(c)
            for c, t in schema.items()
        ),
        # an all-null new column would ship as dtype Null, which no table can type
        *(pl.col(c).cast(pl.String) if df.schema[c] == pl.Null else pl.col(c) for c in extra),
    )


def build_inside_the_game(root: str | Path, dataset: Dataset, season: int) -> pl.DataFrame:
    """One Inside the Game dataset for one season, every captured season type bound.

    Returns a zero-row frame with the declared schema when the season was not captured.
    """
    if dataset.endpoint is None or dataset.result_set is None:
        raise ValueError(f"{dataset.key} is not an Inside the Game dataset")
    mapping = RENAMES[dataset.key]
    schema = polars_schema(dataset.key)
    frames: list[pl.DataFrame] = []
    for stem in raw.season_variants(root, dataset.endpoint, season):
        where = f"{dataset.endpoint}/{season}/{stem}.json"
        if stem not in SEASON_TYPES:
            raise ValueError(f"{where}: unexpected capture variant")
        payload: Any = raw.read_season(root, dataset.endpoint, season, stem)
        rows = payload.get(dataset.result_set) if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            # the file was listed, so None means unparseable; an error envelope or a
            # renamed rows key would otherwise publish the season without these rows
            raise ValueError(f"{where}: no {dataset.result_set!r} list in the payload")
        if not rows:  # an explicit empty list: nothing captured for this season type
            continue
        df = pl.from_dicts(rows, infer_schema_length=None, strict=False)
        df = df.rename({c: snake(c, mapping) for c in df.columns})
        # per variant: another variant's ids must not mask this one's lost key column
        for c in _KEYS:
            if c not in df.columns or df[c].null_count() == df.height:
                raise ValueError(f"{where}: {c} is missing or all null upstream")
        frames.append(df.with_columns(season=pl.lit(season), season_type=pl.lit(stem)))
    if not frames:
        return pl.DataFrame(schema=schema)
    return _conform(pl.concat(frames, how="diagonal_relaxed"), dataset.key)
