"""The league office datasets (stages 21-22) built from real 2026 files.

``fixtures/league_office/raw`` holds wehoop-wnba-stats-raw files (the injury report cut to its first
and last version of the day); ``fixtures/league_office/wnba_stats`` holds the matching rows of the
committed schedule master, boxscores and rosters.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest
from wnba_data_build import raw
from wnba_data_build.injury_report import build_injury_report, season_games
from wnba_data_build.models import check_frame, polars_schema
from wnba_data_build.referee_assignments import build_referee_assignments

FIXTURES = Path(__file__).parent / "fixtures" / "league_office"
RAW, BASE = FIXTURES / "raw", FIXTURES / "wnba_stats"


def test_referee_assignments_keeps_games_on_the_day_they_were_played():
    df = build_referee_assignments(RAW, 2026, BASE)
    assert check_frame("referee_assignments", df) == []
    assert df.columns == list(polars_schema("referee_assignments"))
    # three games on opening night; the 2026-06-30 listing was postponed, so it is left out
    assert df["game_id"].unique().sort().to_list() == ["1022600001", "1022600002", "1022600003"]
    assert df["game_date"].unique().to_list() == [date(2026, 5, 8)]
    assert df.select("game_id", "crew_position").is_duplicated().sum() == 0
    assert df["season_type_id"].unique().to_list() == ["2"]


def test_injury_report_joins_games_teams_and_players():
    df = build_injury_report(RAW, 2026, BASE)
    assert check_frame("injury_report", df) == []
    assert df.columns == list(polars_schema("injury_report"))
    assert (df.height, df["report_datetime"].n_unique()) == (53, 2)
    assert df["game_id"].null_count() == df["team_id"].null_count() == 0
    players = df.filter(pl.col("report_player_name").is_not_null())
    assert players["match_method"].unique().to_list() == ["exact"]
    assert players["person_id"].null_count() == 0
    # not printed by the WNBA: kept so the columns match nba_stats_injury_report
    assert df["category"].null_count() == df["previous_status"].null_count() == df.height


def test_this_runs_schedule_adds_games_the_master_does_not_have_yet(monkeypatch):
    fresh = season_games(BASE, 2026).head(0)
    assert season_games(BASE, 2026, pl.DataFrame()).height == 11
    master = pl.read_parquet(BASE / "wnba_stats_schedule_master.parquet")
    new = master.head(1).with_columns(game_id=pl.lit("1022699999"))
    monkeypatch.setattr("wnba_data_build.injury_report.game_level", lambda s: s)
    games = season_games(BASE, 2026, new)
    assert games.height == 12 and "1022699999" in games["game_id"]
    assert games.columns == fresh.columns


def test_an_unreadable_listed_file_raises(tmp_path):
    folder = tmp_path / "injury_report" / "2026"
    folder.mkdir(parents=True)
    (folder / "2026-05-08.json").write_text("")
    with pytest.raises(ValueError, match="2026-05-08"):
        raw.read_captures(tmp_path, "injury_report", 2026)
