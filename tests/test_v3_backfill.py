"""Offline unit tests for the Program V backfill (WNBA): gamelog pivot + checkpoint/resume."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest
from wnba_data_build import v3_backfill as vb
from wnba_data_build.cache_guard import cache_key


def _write_gamelog(raw_root: Path, season: int, variant: str, rows: list[list]) -> None:
    headers = [
        "SEASON_ID",
        "TEAM_ID",
        "TEAM_ABBREVIATION",
        "TEAM_NAME",
        "GAME_ID",
        "GAME_DATE",
        "MATCHUP",
        "WL",
        "PTS",
    ]
    d = raw_root / "leaguegamelog" / str(season)
    d.mkdir(parents=True, exist_ok=True)
    payload = {"resultSets": [{"name": "LeagueGameLog", "headers": headers, "rowSet": rows}]}
    (d / f"{variant}.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture()
def raw_root(tmp_path: Path) -> Path:
    root = tmp_path / "raw"
    _write_gamelog(
        root,
        2010,
        "regular-season",
        [
            ["12010", 1, "AAA", "Alphas", "1021000001", "2010-06-01", "AAA vs. BBB", "W", 80],
            ["12010", 2, "BBB", "Betas", "1021000001", "2010-06-01", "BBB @ AAA", "L", 75],
        ],
    )
    _write_gamelog(
        root,
        2010,
        "playoffs",
        [
            ["42010", 1, "AAA", "Alphas", "1041000001", "2010-09-01", "AAA vs. BBB", "L", 70],
            ["42010", 2, "BBB", "Betas", "1041000001", "2010-09-01", "BBB @ AAA", "W", 72],
        ],
    )
    return root


def test_schedule_from_gamelog_pivots_home_away(raw_root: Path) -> None:
    df = vb.schedule_from_gamelog(raw_root, 2010)
    assert df.height == 2
    assert df.schema["game_id"] == pl.Utf8
    reg = df.filter(pl.col("game_id") == "1021000001").row(0, named=True)
    assert reg["home_team_abbreviation"] == "AAA"
    assert reg["home_pts"] == 80 and reg["away_pts"] == 75
    assert reg["season"] == 2010 and reg["season_type"] == "regular-season"
    po = df.filter(pl.col("game_id") == "1041000001").row(0, named=True)
    assert po["season_type"] == "playoffs" and po["home_wl"] == "L"


def test_schedule_from_gamelog_empty_when_uncaptured(tmp_path: Path) -> None:
    df = vb.schedule_from_gamelog(tmp_path, 2010)
    assert df.height == 0
    assert set(vb._SCHEDULE_SCHEMA) == set(df.columns)


def test_season_done_checkpoint(tmp_path: Path) -> None:
    staging = tmp_path / "v3_staging"
    key = cache_key()
    assert not vb.season_done(staging, 2010, key)
    staging.mkdir()
    paths = vb.season_paths(staging, 2010)
    assert paths["schedule"].name == "wnba_schedule_2010.parquet"
    assert paths["play_by_play"].name == "wnba_play_by_play_2010.parquet"
    for p in paths.values():
        p.touch()
    # the parquets alone are not a checkpoint: the stamp must name this key
    assert not vb.season_done(staging, 2010, key)
    vb.stamp_path(staging, 2010).write_text(
        json.dumps({"season": 2010, "cache_key": key}), encoding="utf-8"
    )
    assert vb.season_done(staging, 2010, key)
    assert not vb.season_done(staging, 2010, "sdv-0.0.1-git-" + "b" * 40 + "-pv7")


def test_a_season_with_failed_games_is_retried_without_rebuild(
    tmp_path: Path, raw_root: Path
) -> None:
    """A stamp that records a failed game is no checkpoint: a plain re-run builds again."""
    staging = tmp_path / "v3_staging"
    staging.mkdir()
    for p in vb.season_paths(staging, 2010).values():
        p.touch()
    stamp = {"season": 2010, "cache_key": cache_key(), "games_failed": 2}
    vb.stamp_path(staging, 2010).write_text(json.dumps(stamp), encoding="utf-8")
    assert not vb.season_done(staging, 2010, cache_key())
    out = vb.build_season(raw_root, 2010, staging, tmp_path / "cache")
    assert out["status"] == "built" and out["games_failed"] == 0
    assert vb.season_done(staging, 2010, cache_key())


def test_build_season_skips_when_done(tmp_path: Path, raw_root: Path) -> None:
    staging = tmp_path / "v3_staging"
    staging.mkdir()
    for p in vb.season_paths(staging, 2010).values():
        p.touch()
    vb.stamp_path(staging, 2010).write_text(
        json.dumps({"season": 2010, "cache_key": cache_key()}), encoding="utf-8"
    )
    out = vb.build_season(raw_root, 2010, staging, tmp_path / "cache")
    assert out["status"] == "skipped"
    assert out["season"] == 2010
    assert out["cache_key"] == cache_key()


def test_build_season_uncaptured_games_dont_fail(tmp_path: Path, raw_root: Path) -> None:
    # No per-game pbp captures exist in the fixture store: build still writes the
    # schedule + empty frames and reports the games as uncaptured.
    staging = tmp_path / "v3_staging"
    out = vb.build_season(raw_root, 2010, staging, tmp_path / "cache")
    assert out["status"] == "built"
    assert out["games_indexed"] == 2
    assert out["games_uncaptured"] == 2
    assert out["games_processed"] == 0
    assert out["rows"]["schedule"] == 2
    sched = pl.read_parquet(vb.season_paths(staging, 2010)["schedule"])
    assert sched["game_id"].to_list() == ["1021000001", "1041000001"]
    # Checkpoint now holds: a rerun skips.
    assert vb.build_season(raw_root, 2010, staging, tmp_path / "cache")["status"] == "skipped"


def test_coerce_id_dtypes_pins_game_id_utf8_and_id_cols_int() -> None:
    # game_id always -> Utf8; a non-Utf8 *_id / player-slot column (e.g. the all-null
    # Null-dtype column diagonal_relaxed produces when a source frame lacked it) -> Int64.
    df = pl.DataFrame(
        {
            "game_id": [1021000001],
            "player_id": [12345],
            "off_player_1": [None],
        }
    )
    out = vb._coerce_id_dtypes(df)
    assert out.schema["game_id"] == pl.Utf8
    assert out.schema["player_id"] == pl.Int64
    assert out.schema["off_player_1"] == pl.Int64


_TREE = Path(__file__).resolve().parents[1] / "wnba_stats"


def test_possessions_get_bb_d7_flags() -> None:
    """The staged possessions carry seconds_to_first_shot / is_transition / is_garbage_time, rows unchanged.

    On the committed 2025 tree (the first ten games of the published possessions and play-by-play).
    """
    from sportsdataverse.nba import nba_possession_flags as flags

    assert (
        flags.TRANSITION_SECONDS == 8.0
    )  # the pin must be past sportsdataverse-py BB-D7 decision 2
    poss = pl.read_parquet(_TREE / "possessions" / "parquet" / "wnba_possessions_2025.parquet")
    games = poss.select("game_id").unique().sort("game_id").head(10)
    poss = poss.join(games, on="game_id", how="semi").drop(
        *flags.POSSESSION_FLAGS_SCHEMA, *flags.TWO_FOR_ONE_SCHEMA, strict=False
    )
    pbp = pl.read_parquet(_TREE / "pbp" / "parquet" / "wnba_play_by_play_2025.parquet").join(
        games, on="game_id", how="semi"
    )
    out = vb.with_possession_flags(poss, pbp)
    assert out.columns == [*poss.columns, *flags.POSSESSION_FLAGS_SCHEMA, *flags.TWO_FOR_ONE_SCHEMA]
    assert out.select(poss.columns).equals(poss)
    assert out["is_transition"].sum() > 0
    assert out["two_for_one"].is_not_null().sum() > 0  # BB-D44: the pin must be past sdv-py #1346
    # a rebuilt season re-flags rather than failing on the existing columns
    assert vb.with_possession_flags(out, pbp).equals(out)


def test_a_failed_rebuild_leaves_the_season_undone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--rebuild drops the checkpoint before it rewrites anything, so a crash mid-build is retried."""
    staging = tmp_path / "v3_staging"
    staging.mkdir()
    for p in vb.season_paths(staging, 2025).values():
        pl.DataFrame({"game_id": ["1022500001"]}).write_parquet(p)
    vb.stamp_path(staging, 2025).write_text(
        json.dumps({"season": 2025, "cache_key": cache_key()}), encoding="utf-8"
    )
    assert vb.season_done(staging, 2025, cache_key())

    def boom(*_a, **_k):
        raise RuntimeError("mid-build failure")

    monkeypatch.setattr(vb, "schedule_from_gamelog", boom)
    with pytest.raises(RuntimeError):
        vb.build_season(tmp_path / "raw", 2025, staging, tmp_path / "cache", rebuild=True)
    assert not vb.season_done(staging, 2025, cache_key())


def _main_kwargs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *flags: str) -> dict:
    """Run the CLI with build_season stubbed; return the kwargs it passed."""
    seen: dict = {}

    def fake_build_season(raw_root, season, staging, cache_root, **kw):  # noqa: ANN001, ANN202
        seen.update(kw)
        return {"season": season, "status": "built", "games_failed": 0}

    monkeypatch.setattr(vb, "build_season", fake_build_season)
    monkeypatch.setattr(vb, "_log_cache_identity", lambda *a, **k: None)
    (tmp_path / "raw").mkdir(parents=True)
    argv = ["-s", "2010", "-e", "2010", "--raw-root", str(tmp_path / "raw")]
    argv += ["--staging", str(tmp_path / "s"), "--cache-dir", str(tmp_path / "c"), *flags]
    assert vb.main(argv) == 0
    return seen


def test_main_passes_allow_unpinned_cache_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _main_kwargs(tmp_path / "a", monkeypatch)["allow_unpinned"] is False
    flagged = _main_kwargs(tmp_path / "b", monkeypatch, "--allow-unpinned-cache")
    assert flagged["allow_unpinned"] is True


def test_main_exits_nonzero_when_a_game_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed game is dropped from the staged parquets, so the run must not exit 0."""
    summaries = {2010: {"games_failed": 0}, 2011: {"games_failed": 3}}

    def fake_build_season(raw_root, season, staging, cache_root, **kw):  # noqa: ANN001, ANN202
        return {"season": season, "status": "built", **summaries[season]}

    monkeypatch.setattr(vb, "build_season", fake_build_season)
    monkeypatch.setattr(vb, "_log_cache_identity", lambda *a, **k: None)
    (tmp_path / "raw").mkdir()
    argv = ["--raw-root", str(tmp_path / "raw"), "--staging", str(tmp_path / "s")]
    argv += ["--cache-dir", str(tmp_path / "c")]
    assert vb.main(["-s", "2010", "-e", "2010", *argv]) == 0
    assert vb.main(["-s", "2010", "-e", "2011", *argv]) == 1
    # An earlier season's failures count too, under a clean final season.
    summaries[2010], summaries[2011] = {"games_failed": 3}, {"games_failed": 0}
    assert vb.main(["-s", "2011", "-e", "2011", *argv]) == 0
    assert vb.main(["-s", "2010", "-e", "2011", *argv]) == 1
    summaries[2010] = {"games_failed": 0}
    # A skipped season carries its stamp's failures through: still nonzero.
    summaries[2011] = {"games_failed": 3, "status": "skipped"}
    assert vb.main(["-s", "2011", "-e", "2011", *argv]) == 1
