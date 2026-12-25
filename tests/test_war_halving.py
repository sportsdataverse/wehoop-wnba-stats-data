"""``war`` counts each possession once (ACC-2026-0643). Real 2026 files, published before the repair."""

import json
from pathlib import Path

import polars as pl
import pytest
from wnba_model_publish import war_halving as wh
from wnba_model_publish.builders import _team_season, calibrate_pts_per_win, player_war
from wnba_model_publish.gates import scale_checks, war_per_game

FIXTURES = Path(__file__).parent / "fixtures" / "war_halving"
GAMES = 330


@pytest.fixture
def published():
    return pl.read_parquet(FIXTURES / "impact_2026.parquet")


@pytest.fixture
def logs():
    return pl.read_parquet(FIXTURES / "team_logs_2026.parquet")


def test_the_builder_gives_the_league_fewer_wins_above_replacement_than_games(published, logs):
    regular = published.filter(pl.col("season_type") == "Regular Season")
    team_season = _team_season(logs)
    assert team_season["wins"].sum() == GAMES
    war = player_war(regular, replacement_level=-2.0, pts_per_win=calibrate_pts_per_win(team_season))
    assert regular["war"].sum() > GAMES, "the published file, before the repair"
    # 330 wins less 215 above replacement leave a team of replacement players 8 of its 44 games
    assert war["war"].sum() == pytest.approx(214.6, abs=0.5)


def test_the_publish_check_refuses_the_doubled_file(published):
    def status(frame):
        return {c["gate"]: c["status"] for c in scale_checks({2026: frame})}["war_per_game"]

    assert war_per_game(published) == pytest.approx(1.29, abs=0.02)
    assert status(published) == "FAIL"
    assert status(published.with_columns(pl.col("war") / 2)) == "PASS"


def test_factor_reads_two_then_one_and_nothing_else(published, logs):
    assert wh.factor(published, logs) == 2.0
    assert wh.factor(published.with_columns(pl.col("war") / 2), logs) == 1.0
    with pytest.raises(ValueError, match="neither"):
        wh.factor(published.with_columns(pl.col("war") * 1.001), logs)


def _release(root: Path, published: pl.DataFrame) -> Path:
    root.mkdir()
    published.write_parquet(root / "wnba_player_impact_2026.parquet")
    averages = pl.read_parquet(FIXTURES / "league_averages_2026.parquet")
    averages.write_parquet(root / "wnba_player_impact_league_averages_2026.parquet")
    (root / wh.CARD_NAME).write_text(json.dumps({"models": {"war": "old"}, "seasons": [{"season": 2026}]}))
    return root


def test_repair_changes_war_and_nothing_else(published, logs, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    assert wh.repair([2026], _release(tmp_path / "rel", published), out, lambda _: logs) == [2026]

    fixed = pl.read_parquet(out / "wnba_player_impact_2026.parquet")
    assert fixed.drop("war").equals(published.drop("war"))
    assert (fixed["war"] * 2 - published["war"]).abs().max() < 1e-12

    old = pl.read_parquet(FIXTURES / "league_averages_2026.parquet")
    new = pl.read_parquet(out / "wnba_player_impact_league_averages_2026.parquet")
    other = pl.col("metric") != "war"
    assert new.filter(other).equals(old.filter(other))
    regular = fixed.filter(pl.col("season_type") == "Regular Season")["war"]
    row = new.filter(~other, pl.col("category") == "player_impact_regular_season").row(0, named=True)
    assert (row["mean"], row["median"], row["sd"]) == pytest.approx(
        (regular.mean(), regular.median(), regular.std())
    )

    card = json.loads((out / wh.CARD_NAME).read_text())
    assert "counted once" in card["models"]["war"]
    assert {p.suffix for p in out.iterdir()} == {".parquet", ".csv", ".rds", ".json"}


def test_a_season_already_right_is_left_alone(published, logs, tmp_path):
    rel = _release(tmp_path / "rel", published.with_columns(pl.col("war") / 2))
    out = tmp_path / "out"
    out.mkdir()
    assert wh.repair([2026], rel, out, lambda _: logs) == [] and not list(out.iterdir())


def test_the_publish_check_waits_for_a_hundred_games(published):
    young = published.with_columns(pl.col("min") * 0.25, pl.col("war") * 0.25)
    assert war_per_game(young) is None
