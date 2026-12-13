"""Stages 10 (wnba_shot_value) and 11 (wnba_playtype_impact) on real WNBA data (tests/fixtures/shot_value_playtype)."""

from __future__ import annotations

import datetime as dt
import json
import math
import shutil
from pathlib import Path

import polars as pl
import pytest
from sportsdataverse.wnba.wnba_playtype_impact import wnba_matchup_drapm
from wnba_model_publish import builders as B
from wnba_model_publish import cli
from wnba_model_publish import playtype_impact as P
from wnba_model_publish import shot_value as S
from wnba_model_publish import stages as ST

FX = Path(__file__).parent / "fixtures" / "shot_value_playtype"
RA_CELL = S.FEED_RA_CELL


@pytest.fixture(autouse=True)
def no_schedule(monkeypatch):
    """PR CI has no wnba_stats/ tree: the schedule master's game counts come from the test."""
    for mod in (ST, P):
        monkeypatch.setattr(mod, "regular_games", lambda season, schedule=None: None)


@pytest.fixture
def shots_dir(tmp_path):
    shutil.copytree(FX / "shots", tmp_path / "shots")
    return tmp_path / "shots"


@pytest.fixture
def matchups_dir(tmp_path):
    shutil.copytree(FX / "matchups", tmp_path / "matchups")
    return tmp_path / "matchups"


def _today(monkeypatch, day: dt.date) -> None:
    monkeypatch.setattr(ST, "_today", lambda: day)


def _empty_copy(src: Path, dst: Path) -> None:
    pl.read_parquet(src).head(0).write_parquet(dst)


# --- stage 10: zones ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("season", "bound", "cell_bound"), [(2008, 0.02, 0.12), (2024, 0.015, 0.06)]
)
def test_zone_triple_matches_the_feeds_own_cells(season, bound, cell_bound):
    """Every game of the season: the derived cells hold the feed's shotchartleaguewide counts.

    The feed files an unlocated two in its restricted-area cell, so the comparison moves the Unlocated 2PT
    cell there; the few unlocated threes (5 in 2008) stay in their own cell and count as misplaced.
    Observed 2026-12-13: 2008 0.0162 of shots in another cell, 2024 0.0109; the worst cell over 1,000
    shots is 0.100 off (2008) and 0.048 (2024).
    """
    feed = json.loads((FX / "shotchartleaguewide" / f"{season}.json").read_text(encoding="utf-8"))
    shots = pl.read_parquet(FX / "shots" / f"shots_{season}.parquet")
    cells = S.zone_cells(shots, feed, season)  # the function scripts/check_shot_zones.py prints
    assert 0 <= shots.height - cells["feed"].sum() <= 4  # the shot files hold a few more (README)
    assert cells["ours"].sum() == shots.height
    assert S.misplaced_share(cells) < bound, S.misplaced_share(cells)
    big = cells.filter(pl.col("feed") > 1000)
    assert ((big["ours"] - big["feed"]).abs() / big["feed"]).max() < cell_bound


def test_unlocated_counts_against_the_feeds_restricted_area():
    """2008: the RA cell's excess over the located shots is the unlocated twos (7,131 vs 7,133)."""
    rs = json.loads((FX / "shotchartleaguewide" / "2008.json").read_text(encoding="utf-8"))
    rs = rs["resultSets"][0]
    feed_ra = sum(r[-3] for r in rs["rowSet"] if tuple(r[1:4]) == RA_CELL)
    z = S.zone_triple(pl.read_parquet(FX / "shots" / "shots_2008.parquet"), 2008)
    unlocated_twos = z.filter(
        (pl.col("shot_zone_basic") == S.UNLOCATED) & (pl.col("shot_value") == 2)
    ).height
    located_ra = z.filter(pl.col("shot_zone_basic") == "Restricted Area").height
    assert unlocated_twos > 7000
    assert abs(feed_ra - located_ra - unlocated_twos) <= 5


def test_unlocated_rule_stops_after_2010():
    shots = pl.read_parquet(FX / "shots" / "shots_2024.parquet").head(400)
    gone = shots.with_columns(
        pl.lit(0, pl.Int64).alias("x_legacy"), pl.lit(0, pl.Int64).alias("y_legacy")
    )
    z = S.zone_triple(gone, 2010)
    assert z["shot_zone_basic"].unique().to_list() == [S.UNLOCATED]
    assert z["shot_zone_area"].unique().to_list() == [S.UNLOCATED]
    assert z.select((pl.col("shot_zone_range") == pl.format("{}PT", "shot_value")).all()).item()
    # from 2011 (0, 0) is a real spot: a two there is at the rim
    z = S.zone_triple(gone.filter(pl.col("shot_value") == 2), 2011)
    assert z["shot_zone_basic"].unique().to_list() == ["Restricted Area"]
    nulls = gone.with_columns(pl.lit(None, pl.Int64).alias("x_legacy"))
    assert (S.zone_triple(nulls, 2024)["shot_zone_basic"] == S.UNLOCATED).all()


def test_prepare_shots_drops_unattributed_and_other_rows():
    real = pl.read_parquet(FX / "shots" / "shots_2024.parquet").filter(
        pl.col("game_id").str.starts_with("102")
    )
    row = real.head(1)
    bad = pl.concat(
        [
            row.with_columns(pl.lit(0, pl.Int64).alias("team_id")),
            row.with_columns(pl.lit(0, pl.Int64).alias("person_id")),
            row.with_columns(pl.lit(1, pl.Int64).alias("shot_value")),
            row.with_columns(pl.lit("1042400101").alias("game_id")),  # a playoff game
        ]
    )
    out = S.prepare_shots(pl.concat([real, bad]), 2024)
    assert out.height == real.height == 32760
    assert out.schema["player_id"] == out.schema["team_id"] == pl.Int64


# --- stage 10: build -----------------------------------------------------------------------------------------


def test_shot_value_build(shots_dir, tmp_path):
    (row,) = S.build_wnba_shot_value([2024], tmp_path / "out", shots_dir=shots_dir)
    names = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert names == sorted(
        f"wnba_shot_value_{t}_2024.{e}"
        for t in ("players", "teams")
        for e in ("parquet", "csv", "rds")
    )
    assert row["rows"] == {"wnba_shot_value_players": 156, "wnba_shot_value_teams": 12}
    assert row["fg_pct"] == pytest.approx(row["xfg_pct"], abs=1e-12)
    assert row["xpoints"] == pytest.approx(row["points"], rel=1e-3)
    assert row["games"] == 240 and row["shots"] == 32760 and row["unlocated_shots"] == 0
    assert not row["partial"] and row["floor"] == S.MIN_SHOOTERS
    assert row["inputs"]["shots_2024.parquet"] == ST.sha256(shots_dir / "shots_2024.parquet")
    assert row["sdv_py_version"] and row["generated_at"]
    players = pl.read_parquet(tmp_path / "out" / "wnba_shot_value_players_2024.parquet")
    teams = pl.read_parquet(tmp_path / "out" / "wnba_shot_value_teams_2024.parquet")
    assert players["fga"].sum() == teams["fga"].sum() == 32760
    assert players.schema["player_id"] == teams.schema["team_id"] == pl.Int64
    assert players["player_id"].n_unique() == players.height
    assert players.null_count().sum_horizontal().item() == 0
    assert abs(players["points_above_expected"].sum()) < 1.0
    assert (players["talent_pct"].abs() <= players["raw_above_pct"].abs() + 1e-12).all()
    assert players["selection_quality"].max() > 0 > players["selection_quality"].min()


def test_shot_value_build_scores_a_pre_2011_season(shots_dir, tmp_path):
    (row,) = S.build_wnba_shot_value([2008], tmp_path / "out", shots_dir=shots_dir)
    assert row["fg_pct"] == pytest.approx(row["xfg_pct"], abs=1e-12)
    assert row["shots"] == 31006 and row["unlocated_shots"] > 6000
    assert row["rows"]["wnba_shot_value_teams"] == 14


def test_a_missing_historical_season_raises(shots_dir, tmp_path):
    with pytest.raises(ValueError, match="season 2015 has no input .*past its due date 2015-07-01"):
        S.build_wnba_shot_value([2015], tmp_path / "out", shots_dir=shots_dir)
    _empty_copy(shots_dir / "shots_2024.parquet", shots_dir / "shots_2015.parquet")
    with pytest.raises(ValueError, match="past its due date"):
        S.build_wnba_shot_value([2015], tmp_path / "out", shots_dir=shots_dir)


def test_the_current_season_waits_until_its_due_date(shots_dir, tmp_path, monkeypatch, capsys):
    _today(monkeypatch, dt.date(2025, 5, 1))
    built = S.build_wnba_shot_value([2024, 2025], tmp_path / "out", shots_dir=shots_dir)
    assert [b["season"] for b in built] == [2024]
    assert "season=2025 has no input yet" in capsys.readouterr().out
    _empty_copy(shots_dir / "shots_2024.parquet", shots_dir / "shots_2025.parquet")
    assert S.build_wnba_shot_value([2025], tmp_path / "empty", shots_dir=shots_dir) == []
    assert not (tmp_path / "empty").exists()
    _today(monkeypatch, dt.date(2025, 7, 2))
    with pytest.raises(ValueError, match="past its due date 2025-07-01"):
        S.build_wnba_shot_value([2025], tmp_path / "late", shots_dir=shots_dir)


def test_an_earlier_season_with_no_shots_raises(shots_dir, tmp_path, monkeypatch):
    _today(monkeypatch, dt.date(2023, 5, 1))  # even before the earlier season's due date
    with pytest.raises(ValueError, match="season 2023 has no input, but a later season"):
        S.build_wnba_shot_value([2023, 2024], tmp_path / "out", shots_dir=shots_dir)
    with pytest.raises(ValueError, match="shots start in 1997"):
        S.build_wnba_shot_value([1996], tmp_path / "out", shots_dir=shots_dir)


def test_the_shooter_floor_waits_only_under_allow_partial(shots_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(S, "MIN_SHOOTERS", 10_000)
    _today(monkeypatch, dt.date(2024, 5, 20))
    with pytest.raises(ValueError, match="156 rows, under its floor 10000; not written"):
        S.build_wnba_shot_value([2024], tmp_path / "out", shots_dir=shots_dir)
    assert not (tmp_path / "out").exists()
    (row,) = S.build_wnba_shot_value(
        [2024], tmp_path / "early", shots_dir=shots_dir, allow_partial=True
    )
    assert row["partial"] and row["rows"]["wnba_shot_value_players"] == 156
    # past the due date the floor scales with games played over the prior season's
    _today(monkeypatch, dt.date(2024, 8, 1))
    monkeypatch.setattr(ST, "regular_games", lambda season, schedule=None: 480)
    with pytest.raises(ValueError, match="under its floor 5000"):
        S.build_wnba_shot_value([2024], tmp_path / "late", shots_dir=shots_dir, allow_partial=True)
    # a finished season is never partial
    _today(monkeypatch, dt.date(2024, 11, 1))
    with pytest.raises(ValueError, match="under its floor 10000"):
        S.build_wnba_shot_value([2024], tmp_path / "done", shots_dir=shots_dir, allow_partial=True)


def test_only_the_newest_season_is_partial(shots_dir, tmp_path, monkeypatch):
    shutil.copy(shots_dir / "shots_2024.parquet", shots_dir / "shots_2023.parquet")
    monkeypatch.setattr(S, "MIN_SHOOTERS", 10_000)
    _today(monkeypatch, dt.date(2024, 5, 20))
    with pytest.raises(ValueError, match="season 2023: .* under its floor 10000"):
        S.build_wnba_shot_value(
            [2023, 2024], tmp_path / "out", shots_dir=shots_dir, allow_partial=True
        )
    # 2023 is past its season end anyway; the newest-only rule shows when the newest requested
    # season has not started: mid-2024 with 2025 requested, 2024 keeps its full floor
    with pytest.raises(ValueError, match="season 2024: .* under its floor 10000"):
        S.build_wnba_shot_value(
            [2024, 2025], tmp_path / "out", shots_dir=shots_dir, allow_partial=True
        )


def test_floor_for_scales_only_a_partial_season(monkeypatch):
    monkeypatch.setattr(ST, "regular_games", lambda season, schedule=None: 240)
    assert ST.floor_for(100, 2025, 60, partial=False) == 100
    assert ST.floor_for(100, 2025, 60, partial=True) == 25
    assert ST.floor_for(100, 2025, 300, partial=True) == 100
    assert ST.floor_for(100, 2025, None, partial=True) == 100


def test_level_checks_raise(shots_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(S, "FG_TOLERANCE", -1.0)
    with pytest.raises(ValueError, match="observed FG% .* vs expected"):
        S.build_wnba_shot_value([2024], tmp_path / "a", shots_dir=shots_dir)
    monkeypatch.setattr(S, "FG_TOLERANCE", 1e-9)
    real = S.score_shot_xpoints

    def drop_one_rate(shots, avgs):
        out = real(shots, avgs)
        return out.with_columns(
            pl.when(pl.int_range(pl.len()) == 0)
            .then(None)
            .otherwise(pl.col("base_fg_pct"))
            .alias("base_fg_pct")
        )

    monkeypatch.setattr(S, "score_shot_xpoints", drop_one_rate)
    with pytest.raises(ValueError, match="1 shots have no zone make rate"):
        S.build_wnba_shot_value([2024], tmp_path / "b", shots_dir=shots_dir)
    with pytest.raises(ValueError, match=r"t: null or non-finite values \{'x': 2, 'n': 1\}"):
        ST.check_values(
            "t",
            pl.DataFrame({"x": [1.0, float("nan"), None], "i": [1, 2, 3], "n": ["a", None, "b"]}),
        )
    ST.check_values("t", pl.DataFrame({"x": [1.0, math.pi], "n": ["a", "b"]}))


def _nan_first(frame: pl.DataFrame, col: str) -> pl.DataFrame:
    return frame.with_columns(
        pl.when(pl.int_range(pl.len()) == 0).then(float("nan")).otherwise(pl.col(col)).alias(col)
    )


def test_a_nan_in_a_built_table_stops_the_build(shots_dir, matchups_dir, tmp_path, monkeypatch):
    real_talent, real_drapm = S.shooter_talent, P.wnba_matchup_drapm
    monkeypatch.setattr(
        S, "shooter_talent", lambda *a, **k: _nan_first(real_talent(*a, **k), "talent_pct")
    )
    with pytest.raises(
        ValueError, match=r"players_2024: null or non-finite values \{'talent_pct': 1\}"
    ):
        S.build_wnba_shot_value([2024], tmp_path / "sv", shots_dir=shots_dir)
    assert not (tmp_path / "sv").exists()
    monkeypatch.setattr(
        P, "wnba_matchup_drapm", lambda *a, **k: _nan_first(real_drapm(*a, **k), "matchup_drapm")
    )
    with pytest.raises(ValueError, match="matchup_drapm_2023: null or non-finite"):
        P.build_wnba_playtype_impact([2023], tmp_path / "pt", matchups_dir=matchups_dir)
    assert not (tmp_path / "pt").exists()


def test_a_null_player_name_stops_the_build(matchups_dir, tmp_path, monkeypatch):
    real = P.regular_matchups

    def unnamed(season, d):
        m = real(season, d)
        return m.with_columns(pl.lit(None, pl.Utf8).alias("def_player_name"))

    monkeypatch.setattr(P, "regular_matchups", unnamed)
    with pytest.raises(ValueError, match=r"null or non-finite values \{'player_name': 115\}"):
        P.build_wnba_playtype_impact([2023], tmp_path / "pt", matchups_dir=matchups_dir)


def test_score_season_joins_check_uniqueness_and_dtypes(shots_dir, monkeypatch):
    shots = S.regular_shots(2024, shots_dir)
    real = S.shooter_talent
    monkeypatch.setattr(S, "shooter_talent", lambda *a, **k: pl.concat([real(*a, **k)] * 2))
    with pytest.raises(pl.exceptions.ComputeError, match="1:1"):
        S.score_season(shots)
    monkeypatch.setattr(S, "shooter_talent", real)
    real_sel = S.shot_selection_quality
    monkeypatch.setattr(
        S, "shot_selection_quality", lambda *a, **k: pl.concat([real_sel(*a, **k)] * 2)
    )
    with pytest.raises(pl.exceptions.ComputeError, match="1:1"):
        S.score_season(shots)
    monkeypatch.setattr(S, "shot_selection_quality", real_sel)
    monkeypatch.setattr(
        S,
        "shooter_talent",
        lambda *a, **k: real(*a, **k).with_columns(pl.col("player_id").cast(pl.Utf8)),
    )
    with pytest.raises(TypeError, match="player_id has mixed dtypes"):
        S.score_season(shots)


def test_matchup_drapm_checks_the_name_join_dtype(matchups_dir, monkeypatch):
    real = P.wnba_matchup_drapm
    monkeypatch.setattr(
        P,
        "wnba_matchup_drapm",
        lambda *a, **k: real(*a, **k).with_columns(pl.col("player_id").cast(pl.Int32)),
    )
    with pytest.raises(TypeError, match="player_id has mixed dtypes"):
        P.matchup_drapm(2023, P.regular_matchups(2023, matchups_dir))


def test_same_id_dtype_raises_on_mixed_dtypes():
    with pytest.raises(TypeError, match="mixed dtypes"):
        ST.same_id_dtype(
            pl.DataFrame({"player_id": [1]}),
            pl.DataFrame({"player_id": ["1"]}),
            key="player_id",
        )


# --- stage 11: playtype impact -------------------------------------------------------------------------------


def test_matchup_drapm_build(matchups_dir, tmp_path):
    (row,) = P.build_wnba_playtype_impact([2023], tmp_path / "out", matchups_dir=matchups_dir)
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        f"wnba_playtype_impact_matchup_drapm_2023.{e}" for e in ("csv", "parquet", "rds")
    ]
    assert row["rows"] == {"wnba_playtype_impact_matchup_drapm": 115}
    assert row["matchup_rows"] == 13155 and row["games"] is None  # no schedule in this test
    d = pl.read_parquet(tmp_path / "out" / "wnba_playtype_impact_matchup_drapm_2023.parquet")
    assert d.columns == ["season", "player_id", "player_name", "matchup_drapm", "matchup_poss"]
    assert d["season"].unique().to_list() == [2023]
    assert d.null_count().sum_horizontal().item() == 0 and d["player_id"].n_unique() == d.height
    assert abs(d["matchup_drapm"].mean()) < 1e-9 and d["matchup_drapm"].std() > 1
    # the published values are sdv-py's, fed through its matchups= hook
    direct = wnba_matchup_drapm("2023", matchups=P.regular_matchups(2023, matchups_dir))
    assert d.select("player_id", "matchup_drapm", "matchup_poss").equals(direct.sort("player_id"))


def test_playtype_skips_waits_and_raises(matchups_dir, tmp_path, monkeypatch, capsys):
    _today(monkeypatch, dt.date(2024, 5, 1))
    built = P.build_wnba_playtype_impact([2023, 2024], tmp_path / "o1", matchups_dir=matchups_dir)
    assert [b["season"] for b in built] == [2023]
    assert "season=2024 has no input yet" in capsys.readouterr().out
    _today(monkeypatch, dt.date(2026, 12, 13))
    with pytest.raises(ValueError, match="season 2024 has no input .*past its due date"):
        P.build_wnba_playtype_impact([2023, 2024], tmp_path / "o2", matchups_dir=matchups_dir)
    src = matchups_dir / "leagueseasonmatchups_regular-season_totals_2023.parquet"
    shutil.move(src, matchups_dir / "leagueseasonmatchups_regular-season_totals_2025.parquet")
    with pytest.raises(ValueError, match="season 2023 has no input, but a later season"):
        P.build_wnba_playtype_impact([2023, 2025], tmp_path / "o3", matchups_dir=matchups_dir)
    with pytest.raises(ValueError, match="leagueseasonmatchups starts in 2023"):
        P.build_wnba_playtype_impact([2022, 2023], tmp_path / "o4", matchups_dir=matchups_dir)


def test_the_defender_floor_waits_only_under_allow_partial(matchups_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(P, "MIN_DEFENDERS", 10_000)
    _today(monkeypatch, dt.date(2023, 5, 25))
    with pytest.raises(ValueError, match="115 rows, under its floor 10000; not written"):
        P.build_wnba_playtype_impact([2023], tmp_path / "out", matchups_dir=matchups_dir)
    (row,) = P.build_wnba_playtype_impact(
        [2023], tmp_path / "early", matchups_dir=matchups_dir, allow_partial=True
    )
    assert row["partial"] and row["rows"]["wnba_playtype_impact_matchup_drapm"] == 115


def test_the_defender_floor_scales_with_games_played(matchups_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(P, "MIN_DEFENDERS", 10_000)
    monkeypatch.setattr(P, "regular_games", lambda season, schedule=None: 120)  # 2023 so far
    monkeypatch.setattr(ST, "regular_games", lambda season, schedule=None: 240)  # 2022's full count
    _today(monkeypatch, dt.date(2023, 8, 1))
    with pytest.raises(ValueError, match="115 rows, under its floor 5000"):
        P.build_wnba_playtype_impact(
            [2023], tmp_path / "out", matchups_dir=matchups_dir, allow_partial=True
        )
    monkeypatch.setattr(
        P, "MIN_DEFENDERS", 230
    )  # 230 x 120 / 240 = 115: passes at the scaled floor
    (row,) = P.build_wnba_playtype_impact(
        [2023], tmp_path / "ok", matchups_dir=matchups_dir, allow_partial=True
    )
    assert row["floor"] == 115 and row["games"] == 120 and row["partial"]


def test_a_defender_rated_twice_raises(matchups_dir, monkeypatch):
    real = P.wnba_matchup_drapm
    monkeypatch.setattr(
        P, "wnba_matchup_drapm", lambda s, matchups: pl.concat([real(s, matchups=matchups)] * 2)
    )
    with pytest.raises(ValueError, match="rates a defender twice"):
        P.matchup_drapm(2023, P.regular_matchups(2023, matchups_dir))


# --- the CLI ---------------------------------------------------------------------------------------------------


@pytest.fixture
def uploads(monkeypatch):
    calls = []

    def fake(out, tag, repo, **k):
        calls.append(k)
        if k.get("pattern"):
            files = [p.name for p in Path(out).glob(k["pattern"])]
        else:
            files = [p.name for p in Path(out).iterdir() if p.suffix != ".json"]
        return {
            "uploaded": 0 if k.get("dry_run") else len(files),
            "files": files,
            "failed": calls_fail[:],
        }

    calls_fail: list[str] = []
    monkeypatch.setattr(cli, "upload_artifacts", fake)
    monkeypatch.setattr(B, "published_model_card", lambda repo, tag, card_name=None: None)
    fake.calls, fake.fail = calls, calls_fail
    return fake


def _sv(shots_dir, out, *extra):
    return [
        "shot-value",
        "--seasons",
        "2024",
        "--out",
        str(out),
        "--shots-dir",
        str(shots_dir),
        *extra,
    ]


def _pt(matchups_dir, out, *extra):
    return [
        "playtype-impact",
        "--seasons",
        "2023",
        "--out",
        str(out),
        "--matchups-dir",
        str(matchups_dir),
        *extra,
    ]


def test_the_cli_parses_both_stages():
    a = cli.build_parser().parse_args(["shot-value", "--seasons", "1997:2026", "--out", "o"])
    assert a.seasons == list(range(1997, 2027)) and a.tag == "wnba_shot_value"
    assert not (a.publish or a.dry_run or a.allow_partial) and a.shots_dir is None
    b = cli.build_parser().parse_args(
        ["playtype-impact", "--seasons", "2023:2026", "--out", "o", "--allow-partial"]
    )
    assert b.tag == "wnba_playtype_impact" and b.allow_partial and b.matchups_dir is None


def test_no_upload_without_publish_or_dry_run(shots_dir, matchups_dir, tmp_path, uploads, capsys):
    assert cli.main(_sv(shots_dir, tmp_path / "sv")) == 0
    assert cli.main(_pt(matchups_dir, tmp_path / "pt")) == 0
    assert not uploads.calls and capsys.readouterr().out.count("pass --publish or --dry-run") == 2
    card = json.loads(
        (tmp_path / "pt" / "wnba_playtype_impact_card.json").read_text(encoding="utf-8")
    )
    assert card["dataset"] == "wnba_playtype_impact" and [r["season"] for r in card["seasons"]] == [
        2023
    ]
    assert any("synergyplaytypes returns 0 rows" in c for c in card["caveats"])
    card = json.loads((tmp_path / "sv" / "wnba_shot_value_card.json").read_text(encoding="utf-8"))
    assert any("unfitted k=60 placeholder" in c for c in card["caveats"])
    assert any("without standard errors" in c for c in card["caveats"])


def test_dry_run_plans_the_data_then_the_card(shots_dir, tmp_path, uploads):
    assert cli.main(_sv(shots_dir, tmp_path, "--dry-run")) == 0
    data, card = uploads.calls
    assert data["seasons"] == [2024] and data["dry_run"] and "pattern" not in data
    assert card["pattern"] == "wnba_shot_value_card.json" and card["dry_run"]


def test_publish_merges_the_card_and_holds_it_after_a_failed_data_upload(
    matchups_dir, tmp_path, uploads, monkeypatch
):
    base = {"seasons": [{"season": 2025, "rows": {"x": 1}}]}
    seen = []

    def published(repo, tag, card_name=None):
        seen.append(card_name)
        return base

    monkeypatch.setattr(B, "published_model_card", published)
    assert cli.main(_pt(matchups_dir, tmp_path / "ok", "--publish")) == 0
    assert seen == ["wnba_playtype_impact_card.json"] and len(uploads.calls) == 2
    card = json.loads(
        (tmp_path / "ok" / "wnba_playtype_impact_card.json").read_text(encoding="utf-8")
    )
    assert [r["season"] for r in card["seasons"]] == [2023, 2025]
    uploads.calls.clear()
    uploads.fail.append("wnba_playtype_impact_matchup_drapm_2023.parquet")
    assert cli.main(_pt(matchups_dir, tmp_path / "bad", "--publish")) == 1
    assert len(uploads.calls) == 1  # the card waits for a clean data upload


def test_nothing_built_exits_zero(shots_dir, matchups_dir, tmp_path, uploads, monkeypatch, capsys):
    _today(monkeypatch, dt.date(2025, 5, 1))
    argv = [
        "shot-value",
        "--seasons",
        "2025",
        "--out",
        str(tmp_path),
        "--shots-dir",
        str(shots_dir),
        "--publish",
    ]
    assert cli.main(argv) == 0
    _today(monkeypatch, dt.date(2024, 5, 1))
    argv = [
        "playtype-impact",
        "--seasons",
        "2024",
        "--out",
        str(tmp_path),
        "--matchups-dir",
        str(matchups_dir),
    ]
    assert cli.main([*argv, "--publish"]) == 0
    assert not uploads.calls and capsys.readouterr().out.count("nothing to publish") == 2


def test_publish_refuses_an_out_dir_holding_other_tables(
    shots_dir, matchups_dir, tmp_path, uploads
):
    (tmp_path / "wnba_current_impact_2024.parquet").write_bytes(b"PAR1")
    (tmp_path / "wnba_current_impact_2023.parquet").write_bytes(b"PAR1")
    with pytest.raises(SystemExit, match="other tables"):
        cli.main(_sv(shots_dir, tmp_path, "--dry-run"))
    with pytest.raises(SystemExit, match="other tables"):
        cli.main(_pt(matchups_dir, tmp_path, "--dry-run"))
    assert not uploads.calls


def test_an_input_scoring_to_zero_rows_meets_the_floor_not_the_no_input_skip(tmp_path, monkeypatch):
    def empty(s):
        return {f"wnba_x_{s}": pl.DataFrame(schema={"player_id": pl.Int64})}, {"games": None}

    _today(monkeypatch, dt.date(2026, 6, 1))  # before the newest season's due date
    with pytest.raises(ValueError, match="under its floor"):
        ST.build_stage("t", [2026], tmp_path, empty, floor_table="wnba_x", floor=100)
    # the nightly waives the floor, but an empty table is still never written
    assert (
        ST.build_stage(
            "t", [2026], tmp_path, empty, floor_table="wnba_x", floor=100, allow_partial=True
        )
        == []
    )
    assert not list(tmp_path.iterdir())
