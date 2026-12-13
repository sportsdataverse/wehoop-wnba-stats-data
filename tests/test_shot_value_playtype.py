"""Stages 10 (wnba_shot_value) and 11 (wnba_playtype_impact) on real WNBA data (tests/fixtures/shot_value_playtype)."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

import polars as pl
import pytest
from sportsdataverse.wnba.wnba_playtype_impact import wnba_matchup_drapm
from wnba_model_publish import cli
from wnba_model_publish import playtype_impact as P
from wnba_model_publish import shot_value as S

FX = Path(__file__).parent / "fixtures" / "shot_value_playtype"


@pytest.fixture
def shots_dir(tmp_path):
    shutil.copytree(FX / "shots", tmp_path / "shots")
    return tmp_path / "shots"


@pytest.fixture
def matchups_dir(tmp_path):
    shutil.copytree(FX / "matchups", tmp_path / "matchups")
    return tmp_path / "matchups"


def _empty_copy(src: Path, dst: Path) -> None:
    pl.read_parquet(src).head(0).write_parquet(dst)


# --- stage 10: shot value ---------------------------------------------------------------------------------


def test_zone_triple_matches_the_feeds_own_cells():
    """2024, every game: the derived cells hold the feed's shotchartleaguewide counts to within 1.5% of shots."""
    rs = json.loads((FX / "shotchartleaguewide" / "2024.json").read_text(encoding="utf-8"))[
        "resultSets"
    ][0]
    feed = pl.DataFrame(rs["rowSet"], schema=rs["headers"], orient="row").select(
        pl.col("SHOT_ZONE_BASIC").alias("shot_zone_basic"),
        pl.col("SHOT_ZONE_AREA").alias("shot_zone_area"),
        pl.col("SHOT_ZONE_RANGE").alias("shot_zone_range"),
        pl.col("FGA").alias("feed"),
    )
    shots = pl.read_parquet(FX / "shots" / "shots_2024.parquet")
    ours = S.zone_triple(shots).group_by(S.ZONE_KEYS).agg(pl.len().alias("ours"))
    j = feed.join(ours, on=S.ZONE_KEYS, how="full", coalesce=True).fill_null(0)
    assert abs(feed["feed"].sum() - shots.height) <= 1  # 35,769 vs 35,770
    moved = (j["ours"] - j["feed"]).abs().sum() / 2 / shots.height
    assert moved < 0.015, moved  # observed 0.0109 on 2026-12-13
    # the cells over 1,000 shots each within 6%
    big = j.filter(pl.col("feed") > 1000)
    assert ((big["ours"] - big["feed"]).abs() / big["feed"]).max() < 0.06  # observed 0.048


def test_unlocated_shots_get_their_own_cell_per_value():
    shots = pl.read_parquet(FX / "shots" / "shots_2024.parquet").head(400)
    gone = shots.with_columns(
        pl.lit(0, pl.Int64).alias("x_legacy"), pl.lit(0, pl.Int64).alias("y_legacy")
    )
    z = S.zone_triple(gone)
    assert z["shot_zone_basic"].unique().to_list() == [S.UNLOCATED]
    assert z["shot_zone_area"].unique().to_list() == [S.UNLOCATED]
    assert z.select((pl.col("shot_zone_range") == pl.format("{}PT", "shot_value")).all()).item()
    located = S.zone_triple(shots)
    assert (located["shot_zone_basic"] != S.UNLOCATED).all()


def test_shot_value_build(shots_dir, tmp_path):
    (res,) = S.build_wnba_shot_value([2024], tmp_path / "out", shots_dir=shots_dir)
    names = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert names == sorted(
        f"wnba_shot_value_{t}_2024.{e}"
        for t in ("players", "teams")
        for e in ("parquet", "csv", "rds")
    )
    # the league table is the season's own: expected FG% equals observed by construction
    assert res["fg_pct"] == pytest.approx(res["xfg_pct"], abs=1e-12)
    assert res["xpoints"] == pytest.approx(res["points"], rel=1e-3)
    players = pl.read_parquet(tmp_path / "out" / "wnba_shot_value_players_2024.parquet")
    teams = pl.read_parquet(tmp_path / "out" / "wnba_shot_value_teams_2024.parquet")
    rs = pl.read_parquet(shots_dir / "shots_2024.parquet").filter(
        pl.col("game_id").str.starts_with("102")
    )
    assert players["fga"].sum() == teams["fga"].sum() == rs.height == 32760
    assert teams.height == 12 and players.height == res["rows"] == 156
    assert players.schema["player_id"] == teams.schema["team_id"] == pl.Int64
    assert (
        players["player_id"].n_unique() == players.height
        and players.null_count().sum_horizontal().item() == 0
    )
    # points above expected sum to the league's (~0), and the shrunk talent never exceeds the raw rate
    assert abs(players["points_above_expected"].sum()) < 1.0
    assert (players["talent_pct"].abs() <= players["raw_above_pct"].abs() + 1e-12).all()
    assert players["selection_quality"].max() > 0 > players["selection_quality"].min()


def test_shot_value_skips_the_newest_season_with_no_shots_yet(shots_dir, tmp_path, capsys):
    built = S.build_wnba_shot_value([2024, 2025], tmp_path / "out", shots_dir=shots_dir)
    assert [b["season"] for b in built] == [2024]
    assert "season=2025 has no regular-season shots yet" in capsys.readouterr().out
    _empty_copy(shots_dir / "shots_2024.parquet", shots_dir / "shots_2025.parquet")
    assert S.build_wnba_shot_value([2025], tmp_path / "empty", shots_dir=shots_dir) == []
    assert not (tmp_path / "empty").exists()


def test_shot_value_raises_when_an_earlier_season_has_no_shots(shots_dir, tmp_path):
    with pytest.raises(ValueError, match="season 2023 has no regular-season shots"):
        S.build_wnba_shot_value([2023, 2024], tmp_path / "out", shots_dir=shots_dir)
    _empty_copy(shots_dir / "shots_2024.parquet", shots_dir / "shots_2023.parquet")
    with pytest.raises(ValueError, match="season 2023 has no regular-season shots"):
        S.build_wnba_shot_value([2023, 2024], tmp_path / "out", shots_dir=shots_dir)
    with pytest.raises(ValueError, match="shots start in 1997"):
        S.build_wnba_shot_value([1996], tmp_path / "out", shots_dir=shots_dir)


def test_a_season_under_the_shooter_floor_is_not_written(shots_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(S, "MIN_SHOOTERS", 10_000)
    with pytest.raises(ValueError, match="under 10000; not written"):
        S.build_wnba_shot_value([2024], tmp_path / "out", shots_dir=shots_dir)
    assert not (tmp_path / "out").exists()
    # the newest season's first two weeks list fewer: the floor waits
    monkeypatch.setattr(S, "season_start", lambda s: dt.date(2024, 5, 14))
    monkeypatch.setattr(S, "_today", lambda: dt.date(2024, 5, 20))
    assert (
        S.build_wnba_shot_value([2024], tmp_path / "early", shots_dir=shots_dir)[0]["rows"] == 156
    )
    monkeypatch.setattr(S, "_today", lambda: dt.date(2024, 6, 1))
    with pytest.raises(ValueError, match="under 10000; not written"):
        S.build_wnba_shot_value([2024], tmp_path / "later", shots_dir=shots_dir)


def test_season_start_reads_the_schedule_master(tmp_path):
    sched = pl.DataFrame(
        {
            "game_id": ["1012400001", "1022400001", "1022400002", "1022300001"],
            "game_date": [
                dt.date(2024, 5, 3),
                dt.date(2024, 5, 14),
                dt.date(2024, 5, 15),
                dt.date(2023, 5, 19),
            ],
            "season": ["2024", "2024", "2024", "2023"],
        }
    )
    sched.write_parquet(tmp_path / "s.parquet")
    assert S.season_start(2024, tmp_path / "s.parquet") == dt.date(
        2024, 5, 14
    )  # preseason not counted
    assert S.season_start(2027, tmp_path / "s.parquet") is None
    assert S.season_start(2024, tmp_path / "missing.parquet") is None


# --- stage 11: playtype impact -----------------------------------------------------------------------------


def test_matchup_drapm_build(matchups_dir, tmp_path):
    (res,) = P.build_wnba_playtype_impact([2023], tmp_path / "out", matchups_dir=matchups_dir)
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        f"wnba_playtype_impact_matchup_drapm_2023.{e}" for e in ("csv", "parquet", "rds")
    ]
    d = pl.read_parquet(res["paths"][0])
    assert d.columns == ["season", "player_id", "player_name", "matchup_drapm", "matchup_poss"]
    assert d.height == res["rows"] == 115 and d["season"].unique().to_list() == [2023]
    assert d.null_count().sum_horizontal().item() == 0 and d["player_id"].n_unique() == d.height
    assert (
        abs(d["matchup_drapm"].mean()) < 1e-9 and d["matchup_drapm"].std() > 1
    )  # centered, not flat
    # the published values are sdv-py's, fed through its matchups= hook
    m = P.regular_matchups(2023, matchups_dir)
    direct = wnba_matchup_drapm("2023", matchups=m).sort("player_id")
    assert d.select("player_id", "matchup_drapm", "matchup_poss").equals(direct)


def test_playtype_skips_the_newest_season_and_raises_on_an_earlier_gap(
    matchups_dir, tmp_path, capsys
):
    built = P.build_wnba_playtype_impact([2023, 2024], tmp_path / "out", matchups_dir=matchups_dir)
    assert [b["season"] for b in built] == [2023]
    assert "season=2024 has no regular-season matchups yet" in capsys.readouterr().out
    src = matchups_dir / "leagueseasonmatchups_regular-season_totals_2023.parquet"
    _empty_copy(src, matchups_dir / "leagueseasonmatchups_regular-season_totals_2024.parquet")
    assert [
        b["season"]
        for b in P.build_wnba_playtype_impact(
            [2023, 2024], tmp_path / "o2", matchups_dir=matchups_dir
        )
    ] == [2023]
    shutil.move(src, matchups_dir / "leagueseasonmatchups_regular-season_totals_2025.parquet")
    with pytest.raises(ValueError, match="season 2023 has no regular-season matchups"):
        P.build_wnba_playtype_impact([2023, 2025], tmp_path / "o3", matchups_dir=matchups_dir)
    with pytest.raises(ValueError, match="leagueseasonmatchups starts in 2023"):
        P.build_wnba_playtype_impact([2022, 2023], tmp_path / "o4", matchups_dir=matchups_dir)


def test_a_season_under_the_defender_floor_is_not_written(matchups_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(P, "MIN_DEFENDERS", 10_000)
    with pytest.raises(ValueError, match="under 10000; not written"):
        P.build_wnba_playtype_impact([2023], tmp_path / "out", matchups_dir=matchups_dir)
    monkeypatch.setattr(S, "season_start", lambda s: dt.date(2023, 5, 19))
    monkeypatch.setattr(S, "_today", lambda: dt.date(2023, 5, 25))
    assert (
        P.build_wnba_playtype_impact([2023], tmp_path / "early", matchups_dir=matchups_dir)[0][
            "rows"
        ]
        == 115
    )


# --- the CLI guards ----------------------------------------------------------------------------------------


@pytest.fixture
def no_upload(monkeypatch):
    calls = []

    def fake(*a, **k):
        calls.append((a, k))
        return {"uploaded": 0, "files": [], "failed": []}

    monkeypatch.setattr(cli, "upload_artifacts", fake)
    return calls


def test_the_cli_parses_both_stages():
    a = cli.build_parser().parse_args(["shot-value", "--seasons", "1997:2026", "--out", "o"])
    assert (
        a.seasons == list(range(1997, 2027))
        and a.tag == "wnba_shot_value"
        and not a.publish
        and a.shots_dir is None
    )
    b = cli.build_parser().parse_args(["playtype-impact", "--seasons", "2023:2026", "--out", "o"])
    assert (
        b.tag == "wnba_playtype_impact" and not (b.publish or b.dry_run) and b.matchups_dir is None
    )


def test_no_upload_without_publish_or_dry_run(shots_dir, matchups_dir, tmp_path, no_upload, capsys):
    assert (
        cli.main(
            [
                "shot-value",
                "--seasons",
                "2024",
                "--out",
                str(tmp_path / "sv"),
                "--shots-dir",
                str(shots_dir),
            ]
        )
        == 0
    )
    assert (
        cli.main(
            [
                "playtype-impact",
                "--seasons",
                "2023",
                "--out",
                str(tmp_path / "pt"),
                "--matchups-dir",
                str(matchups_dir),
            ]
        )
        == 0
    )
    assert not no_upload and capsys.readouterr().out.count("pass --publish or --dry-run") == 2
    argv = [
        "shot-value",
        "--seasons",
        "2024",
        "--out",
        str(tmp_path / "sv"),
        "--shots-dir",
        str(shots_dir),
        "--dry-run",
    ]
    assert cli.main(argv) == 0
    ((a, k),) = no_upload
    assert (
        a[1:] == ("wnba_shot_value", "sportsdataverse/sportsdataverse-data")
        and k["seasons"] == [2024]
        and k["dry_run"]
    )


def test_nothing_built_exits_zero(shots_dir, matchups_dir, tmp_path, no_upload, capsys):
    assert (
        cli.main(
            [
                "shot-value",
                "--seasons",
                "2025",
                "--out",
                str(tmp_path),
                "--shots-dir",
                str(shots_dir),
                "--publish",
            ]
        )
        == 0
    )
    assert (
        cli.main(
            [
                "playtype-impact",
                "--seasons",
                "2024",
                "--out",
                str(tmp_path),
                "--matchups-dir",
                str(matchups_dir),
                "--publish",
            ]
        )
        == 0
    )
    assert not no_upload and capsys.readouterr().out.count("nothing to publish") == 2


def test_publish_refuses_an_out_dir_holding_other_tables(
    shots_dir, matchups_dir, tmp_path, no_upload
):
    (tmp_path / "wnba_current_impact_2024.parquet").write_bytes(b"PAR1")
    (tmp_path / "wnba_current_impact_2023.parquet").write_bytes(b"PAR1")
    with pytest.raises(SystemExit, match="other tables"):
        cli.main(
            [
                "shot-value",
                "--seasons",
                "2024",
                "--out",
                str(tmp_path),
                "--shots-dir",
                str(shots_dir),
                "--dry-run",
            ]
        )
    with pytest.raises(SystemExit, match="other tables"):
        cli.main(
            [
                "playtype-impact",
                "--seasons",
                "2023",
                "--out",
                str(tmp_path),
                "--matchups-dir",
                str(matchups_dir),
                "--dry-run",
            ]
        )
    assert not no_upload
