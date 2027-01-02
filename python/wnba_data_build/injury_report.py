"""``injury_report`` (stage 22): the WNBA's official injury report, one row per listing per version.

The raw store keeps one JSON per report date, ``injury_report/{YYYY}/{YYYY-MM-DD}.json``
(``{"date", "probed", "published", "slots": [{"report_time", "url", "rows": [...]}]}``). The league
re-publishes the report every 15 minutes; the store keeps the versions whose rows changed, so a
player appears once per kept version she is listed in. ``report_datetime`` (naive US/Eastern)
tells the versions apart.

The twin of hoopR-nba-stats-data's ``reshape/injury_report.py``: same columns, same id matching,
so one reader serves both leagues. The WNBA prints neither ``category`` nor ``previous_status``;
both stay null. Joined here, so readers need no name matching of their own:

* ``game_id`` / ``team_id``: the committed schedule master, on the game's date and the printed
  ``AWY@HOM`` tricodes; ``team_id`` from the printed team name.
* ``person_id`` / ``match_method``: the season's player boxscores, used as rosters only. Tried in
  order: ``exact`` (normalized full name on that team-season), ``family`` (family name and first
  initial unique on that team-season), ``league`` (name unique league-wide that season, e.g. after
  a trade), then ``roster`` (name on that team in the season's committed ``rosters``, which also
  lists players who have not played), else null.

``game_id`` is null when the printed game is not in the schedule on that date (postponed, or a
playoff game that was not needed). A team that had not filed by a version is one row with a null
``report_player_name`` and ``reason`` ``"NOT YET SUBMITTED"``.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import polars as pl

from . import raw
from .master import game_level
from .models import polars_schema

ENDPOINT = "injury_report"
NOT_SUBMITTED = "NOT YET SUBMITTED"
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}

#: Raw row fields, in published order.
RAW_COLUMNS = (
    "report_datetime",
    "game_date",
    "game_time",
    "matchup",
    "away_team_abbr",
    "home_team_abbr",
    "team",
    "player_name",
    "current_status",
    "reason",
)


def _key(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.'`-]", "", s)
    return " ".join(w for w in s.split() if w not in _SUFFIXES)


def _report_key(player_name: str) -> str:  # "Pippen Jr., Scotty" -> "scotty pippen"
    last, _, first = player_name.partition(",")
    return _key(f"{first} {last}")


def season_games(
    base: str | Path, season: int, schedule: pl.DataFrame | None = None
) -> pl.DataFrame:
    """The season's games: date, tricodes, ids and team names.

    From the committed schedule master, plus ``schedule`` (this run's ``schedules`` frame): the
    daily run refreshes the master only after the build, so last night's games are not in it yet.
    """
    master = pl.read_parquet(Path(base) / "wnba_stats_schedule_master.parquet")
    games = master.filter(pl.col("season") == str(season))
    if schedule is not None and not schedule.is_empty():
        fresh = game_level(schedule).select(games.columns)
        games = pl.concat(
            [fresh, games.join(fresh, on="game_id", how="anti")], how="vertical_relaxed"
        )
    return games.select(
        "game_id",
        "game_date",
        pl.col("away_team_abbreviation").alias("away_team_abbr"),
        pl.col("home_team_abbreviation").alias("home_team_abbr"),
        "away_team_id",
        "home_team_id",
        pl.col("away_team_name").alias("away_team"),
        pl.col("home_team_name").alias("home_team"),
    )


def read_reports(root: str | Path, season: int) -> pl.DataFrame:
    """Every listing row in the season's raw files."""
    rows = []
    for payload in raw.read_captures(root, ENDPOINT, season).values():
        for slot in payload["slots"]:
            for r in slot["rows"]:
                if r.get("player_name") or r.get("reason") == NOT_SUBMITTED:
                    rows.append({c: r.get(c) for c in RAW_COLUMNS})
    return pl.DataFrame(rows, schema={c: pl.Utf8 for c in RAW_COLUMNS})


def attach_ids(
    reports: pl.DataFrame,
    games: pl.DataFrame,
    box: pl.DataFrame,
    season: int,
    rosters: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Add ``game_id``, ``team_id``, ``person_id`` and ``match_method`` (see the module doc)."""
    on = ["game_date", "away_team_abbr", "home_team_abbr"]
    # team_id by printed name across the season, so a listing for a game not in the
    # schedule that day (postponed, Summer League) still matches on its team
    by_name = pl.concat(
        [
            games.select(pl.col(f"{s}_team").alias("team"), pl.col(f"{s}_team_id").alias("name_id"))
            for s in ("home", "away")
        ]
    ).unique()
    by_name = by_name.unique("team", keep="none")
    r = (
        reports.join(games, on=on, how="left")
        .join(by_name, on="team", how="left")
        .with_columns(
            pl.when(pl.col("team") == pl.col("home_team"))
            .then(pl.col("home_team_id"))
            .when(pl.col("team") == pl.col("away_team"))
            .then(pl.col("away_team_id"))
            .otherwise(pl.col("name_id"))
            .alias("team_id")
        )
    )
    family_key = pl.col("key").str.split(" ").list.last() + " " + pl.col("key").str.slice(0, 1)
    roster = (
        box.select(
            pl.col("team_id").cast(pl.Int64),
            pl.col("person_id").cast(pl.Int64),
            (pl.col("first_name").fill_null("") + " " + pl.col("family_name").fill_null(""))
            .map_elements(_key, return_dtype=pl.Utf8)
            .alias("key"),
        )
        .unique()
        .with_columns(family_key.alias("family"))
    )
    r = r.with_columns(
        pl.col("player_name").map_elements(_report_key, return_dtype=pl.Utf8).alias("key")
    ).with_columns(family_key.alias("family"))
    assert r.schema["team_id"] == roster.schema["team_id"]
    exact = roster.unique(["team_id", "key"], keep="none").select(
        "team_id", "key", pl.col("person_id").alias("p1")
    )
    family = (
        roster.unique(["team_id", "person_id"])
        .unique(["team_id", "family"], keep="none")
        .select("team_id", "family", pl.col("person_id").alias("p2"))
    )
    league = (
        roster.unique("person_id")
        .unique("key", keep="none")
        .select("key", pl.col("person_id").alias("p3"))
    )
    if rosters is None or rosters.is_empty():
        rosters = pl.DataFrame(
            schema={"team_id": pl.Int64, "player_id": pl.Int64, "player": pl.Utf8}
        )
    listed = (
        rosters.select(
            pl.col("team_id").cast(pl.Int64),
            pl.col("player_id").cast(pl.Int64).alias("p4"),
            pl.col("player").fill_null("").map_elements(_key, return_dtype=pl.Utf8).alias("key"),
        )
        .unique()
        .unique(["team_id", "key"], keep="none")
    )
    j = (
        r.join(exact, on=["team_id", "key"], how="left")
        .join(family, on=["team_id", "family"], how="left")
        .join(league, on="key", how="left")
        .join(listed, on=["team_id", "key"], how="left")
    )
    method = (
        pl.when(pl.col("p1").is_not_null())
        .then(pl.lit("exact"))
        .when(pl.col("p2").is_not_null())
        .then(pl.lit("family"))
        .when(pl.col("p3").is_not_null())
        .then(pl.lit("league"))
        .when(pl.col("p4").is_not_null())
        .then(pl.lit("roster"))
    )
    return j.with_columns(
        pl.lit(season).cast(pl.Int64).alias("season"),
        pl.coalesce("p1", "p2", "p3", "p4").alias("person_id"),
        method.alias("match_method"),
    )


def build_injury_report(
    root: str | Path,
    season: int,
    base: str | Path = "wnba_stats",
    box: pl.DataFrame | None = None,
    rosters: pl.DataFrame | None = None,
    schedule: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """One season of ``injury_report``, sorted by version, game and team.

    ``box`` and ``rosters`` are the season's frames from this run, else the committed files under
    ``base``. With neither, ``person_id`` is null.
    """
    schema = polars_schema("injury_report")
    reports = read_reports(root, season)
    if reports.is_empty():
        return pl.DataFrame(schema=schema)
    reports = reports.with_columns(
        pl.col("report_datetime").str.to_datetime(time_unit="us"),
        pl.col("game_date").str.to_date(),
    )

    def committed(key: str, cols: list[str]) -> pl.DataFrame:
        path = Path(base) / key / "parquet" / f"{key}_{season}.parquet"
        if path.is_file():
            return pl.read_parquet(path, columns=cols)
        return pl.DataFrame(schema=dict.fromkeys(cols, pl.Utf8))

    if box is None or box.is_empty():
        box = committed("player_boxscores", ["team_id", "person_id", "first_name", "family_name"])
    if rosters is None or rosters.is_empty():
        rosters = committed("rosters", ["team_id", "player_id", "player"])
    out = attach_ids(reports, season_games(base, season, schedule), box, season, rosters).rename(
        {"matchup": "report_matchup", "player_name": "report_player_name"}
    )
    return (
        out.with_columns(
            pl.lit(None, pl.Utf8).alias("category"), pl.lit(None, pl.Utf8).alias("previous_status")
        )
        .select(pl.col(c).cast(t) for c, t in schema.items())
        .sort(
            "report_datetime",
            "game_date",
            "report_matchup",
            "team",
            "report_player_name",
            nulls_last=True,
        )
    )
