"""Offline unit tests for the section-9.3 gate diff logic (WNBA)."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest
from wnba_data_build import cache_guard
from wnba_data_build import v3_backfill as vb
from wnba_data_build import v3_cutover as vc
from wnba_data_build import v3_gate as vg
from wnba_data_build.cache_guard import cache_key

K = "sdv-0.2.0-git-" + "a" * 40 + "-pv7"
STALE = "installed sdv-py is sdv-0.2.0-git-0d857c6b-pv7 but uv.lock pins f0c8dcc5"


@pytest.fixture(autouse=True)
def _locked_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Gate tests run as if the installed sdv-py were the uv.lock one; lock tests override."""
    monkeypatch.setattr(cache_guard, "lock_problem", lambda *a, **k: None)


def _sched(rows: list[tuple[str, int, int]]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "game_id": [r[0] for r in rows],
            "home_pts": [r[1] for r in rows],
            "away_pts": [r[2] for r in rows],
        }
    )


def _legacy_sched(rows: list[tuple[str, str, int]]) -> pl.DataFrame:
    """rows: (game_id, matchup, pts) team-level rows -- player_id null."""
    return pl.DataFrame(
        {
            "game_id": [r[0] for r in rows],
            "matchup": [r[1] for r in rows],
            "pts": [r[2] for r in rows],
            "player_id": [None] * len(rows),
        }
    )


def test_core_ids_excludes_noncore_types() -> None:
    ids = {"1021000001", "1041000001", "1011000001", "1031000001", "1051000001"}
    assert vg.core_ids(ids) == {"1021000001", "1041000001"}


def test_gate_schedule_ok_with_explained_preseason() -> None:
    staged = _sched([("1021000001", 80, 75)])
    legacy = _legacy_sched(
        [
            ("1021000001", "AAA vs. BBB", 80),
            ("1021000001", "BBB @ AAA", 75),
            ("1011000001", "AAA vs. BBB", 60),
            ("1011000001", "BBB @ AAA", 55),
        ]
    )
    f = vg.gate_schedule(2010, staged, legacy, raw_game_count=None)
    assert f["verdict"] == "OK"
    assert "legacy_excluded_noncore=1" in f["detail"]


def test_gate_schedule_flags_missing_and_score_mismatch() -> None:
    staged = _sched([("1021000001", 80, 75)])
    legacy = _legacy_sched(
        [
            ("1021000001", "AAA vs. BBB", 79),
            ("1021000001", "BBB @ AAA", 75),
            ("1021000002", "AAA vs. BBB", 60),
            ("1021000002", "BBB @ AAA", 55),
        ]
    )
    f = vg.gate_schedule(2010, staged, legacy, raw_game_count=None)
    assert f["verdict"] == "DIFF"
    assert "missing_in_v3=1" in f["detail"]
    assert "score_mismatch=1" in f["detail"]


def test_legacy_team_rows_filters_player_rows() -> None:
    df = pl.DataFrame({"game_id": ["a", "b"], "player_id": [None, 123]})
    out = vg.legacy_team_rows(df)
    assert out["game_id"].to_list() == ["a"]


def _pbp(games: dict[str, tuple[int, int, int]]) -> pl.DataFrame:
    rows = []
    for gid, (n_events, home, away) in games.items():
        for i in range(n_events):
            last = i == n_events - 1
            rows.append(
                {
                    "game_id": gid,
                    "score_home": home if last else 0,
                    "score_away": away if last else 0,
                }
            )
    return pl.DataFrame(rows)


def test_gate_pbp_legacy_ok() -> None:
    staged = _pbp({"1021000001": (10, 80, 75)})
    sched = _sched([("1021000001", 80, 75)])
    legacy = pl.DataFrame({"game_id": ["1021000001"]})
    f = vg.gate_pbp(2010, staged, sched, legacy, raw_ids=None)
    assert f["verdict"] == "OK"


def test_gate_pbp_score_vs_schedule_mismatch_is_diff() -> None:
    staged = _pbp({"1021000001": (10, 79, 75)})
    sched = _sched([("1021000001", 80, 75)])
    legacy = pl.DataFrame({"game_id": ["1021000001"]})
    f = vg.gate_pbp(2010, staged, sched, legacy, raw_ids=None)
    assert f["verdict"] == "DIFF"
    assert "score_mismatch=1" in f["detail"]


def test_gate_pbp_no_legacy_validates_against_raw_store() -> None:
    staged = _pbp({"1022400001": (10, 90, 85)})
    sched = _sched([("1022400001", 90, 85)])
    ok = vg.gate_pbp(2024, staged, sched, None, raw_ids={"1022400001"})
    assert ok["verdict"] == "NO_LEGACY_OK"
    short = vg.gate_pbp(2024, staged, sched, None, raw_ids={"1022400001", "1022400002"})
    assert short["verdict"] == "DIFF"
    assert "uncompiled=1" in short["detail"]


def test_gate_pbp_no_legacy_ignores_raw_captures_outside_the_v3_scope() -> None:
    """With no legacy pbp (every season after 2026), an All-Star capture is not an
    uncompiled game."""
    staged = _pbp({"1022700001": (10, 90, 85)})
    sched = _sched([("1022700001", 90, 85)])
    f = vg.gate_pbp(2027, staged, sched, None, raw_ids={"1022700001", "1032700001"})
    assert f["verdict"] == "NO_LEGACY_OK"
    assert "uncompiled=0" in f["detail"] and "raw_out_of_scope=1" in f["detail"]


def test_gate_missing_staged_is_fatal() -> None:
    assert vg.gate_schedule(2010, None, None, None)["verdict"] == "MISSING_STAGED"
    assert vg.gate_pbp(2010, None, None, None, None)["verdict"] == "MISSING_STAGED"


def test_run_gate_exit_code(tmp_path) -> None:
    findings, code = vg.run_gate([2010], tmp_path, tmp_path, tmp_path)
    assert code == 1
    assert {f["verdict"] for f in findings} == {"MISSING_STAGED", "MISSING_STAMP"}


def _stamp(**kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "season": 2010,
        "games_indexed": 2,
        "games_failed": 0,
        "games_uncaptured": 0,
        "games_processed": 2,
        "cache_key": K,
        "sdv_pinned": True,
    }
    base.update(kw)
    return base


def test_gate_build_ok_when_staged_by_the_installed_engine() -> None:
    assert vg.gate_build(2010, _stamp(), key=K)["verdict"] == "OK"


def test_gate_build_flags_a_season_with_no_stamp() -> None:
    f = vg.gate_build(2010, None, key=K)
    assert f["verdict"] == "MISSING_STAMP"
    assert "rerun the backfill" in f["detail"]


def test_gate_build_fails_a_season_staged_by_another_engine() -> None:
    other = "sdv-0.2.0-git-" + "b" * 40 + "-pv7"
    f = vg.gate_build(2010, _stamp(cache_key=other), key=K)
    assert f["verdict"] == "DIFF"
    assert other in f["detail"] and K in f["detail"]
    assert "rerun the backfill" in f["detail"]


def test_gate_build_fails_a_season_staged_by_an_unpinned_engine() -> None:
    f = vg.gate_build(2010, _stamp(sdv_pinned=False), key=K)
    assert f["verdict"] == "DIFF"
    assert "unpinned" in f["detail"]


def _write_staged(staging: Path) -> None:
    frames = {
        "schedule": _sched([("1021000001", 80, 70)]),
        "play_by_play": pl.DataFrame(
            {"game_id": ["1021000001"], "score_home": [80], "score_away": [70]}
        ),
    }
    for fam, p in vb.season_paths(staging, 2010).items():
        frames.get(fam, pl.DataFrame({"game_id": ["1021000001"]})).write_parquet(p)


def _stage(tmp_path: Path, stamp: dict[str, object]) -> None:
    _write_staged(tmp_path)
    vb.stamp_path(tmp_path, 2010).write_text(json.dumps(stamp), encoding="utf-8")


def _build_finding(findings: list[dict[str, object]]) -> dict[str, object]:
    return next(f for f in findings if f["family"] == "build")


def test_run_gate_reads_the_stamp_and_compares_the_installed_key(tmp_path: Path) -> None:
    _stage(tmp_path, _stamp(cache_key=cache_key()))
    findings, _ = vg.run_gate([2010], tmp_path, tmp_path, tmp_path)
    assert _build_finding(findings)["verdict"] == "OK"

    _stage(tmp_path, _stamp(cache_key=K))
    findings, code = vg.run_gate([2010], tmp_path, tmp_path, tmp_path)
    assert _build_finding(findings)["verdict"] == "DIFF"
    assert code == 1


def test_cutover_blocks_a_season_staged_by_another_engine(tmp_path: Path) -> None:
    _stage(tmp_path, _stamp(cache_key=K))
    ok, bad, _ = vc.check_gate([2010], tmp_path, tmp_path, tmp_path, set())
    assert not ok
    assert any(f["family"] == "build" and f["verdict"] == "DIFF" for f in bad)


def test_cutover_blocks_a_season_with_no_stamp(tmp_path: Path) -> None:
    _write_staged(tmp_path)
    ok, bad, _ = vc.check_gate([2010], tmp_path, tmp_path, tmp_path, set())
    assert not ok
    assert any(f["family"] == "build" and f["verdict"] == "MISSING_STAMP" for f in bad)


def test_gate_build_fails_a_season_that_built_no_game() -> None:
    """0 games built passes every other check: the build finding must not read OK."""
    f = vg.gate_build(2010, _stamp(games_processed=0, games_indexed=0), key=K)
    assert f["verdict"] == "DIFF" and f["family"] == "build_empty"
    assert "0 games built" in f["detail"] and "--allow-diff 2010:build_empty" in f["detail"]
    no_count = _stamp()
    del no_count["games_processed"]
    old = vg.gate_build(2010, no_count, key=K)
    assert old["verdict"] == "DIFF" and old["family"] == "build_empty"


@pytest.mark.parametrize(
    "over",
    [
        {"games_failed": 3, "games_processed": 0},  # failed games are never "empty"
        {"games_processed": 0, "cache_key": "stale"},
        {"games_processed": 0, "sdv_pinned": False},
    ],
)
def test_build_empty_never_carries_a_failed_or_stale_season(over: dict[str, object]) -> None:
    """A waiver for build_empty must not reach failed games or a stale/unpinned engine."""
    f = vg.gate_build(2010, _stamp(**over), key=K)
    assert f["verdict"] == "DIFF" and f["family"] == "build"


def test_cutover_blocks_a_zero_game_season_unless_explained(tmp_path: Path) -> None:
    _stage(tmp_path, _stamp(cache_key=cache_key(), games_processed=0))
    ok, bad, _ = vc.check_gate([2010], tmp_path, tmp_path, tmp_path, set())
    assert not ok and any(f["family"] == "build_empty" for f in bad)
    # The old blanket key no longer explains it...
    _, bad, _ = vc.check_gate([2010], tmp_path, tmp_path, tmp_path, {"2010:build"})
    assert any(f["family"] == "build_empty" for f in bad)
    # ...only the narrow one does.
    _, bad, allowed = vc.check_gate([2010], tmp_path, tmp_path, tmp_path, {"2010:build_empty"})
    assert not any(str(f["family"]).startswith("build") for f in bad)
    assert any(f["family"] == "build_empty" for f in allowed)


def test_build_empty_waiver_does_not_carry_failed_games(tmp_path: Path) -> None:
    _stage(tmp_path, _stamp(cache_key=cache_key(), games_failed=4, games_processed=0))
    ok, bad, _ = vc.check_gate([2010], tmp_path, tmp_path, tmp_path, {"2010:build_empty"})
    assert not ok and any(f["family"] == "build" for f in bad)


def test_gate_build_fails_a_season_with_failed_games() -> None:
    f = vg.gate_build(2010, _stamp(games_failed=2), key=K)
    assert f["verdict"] == "DIFF" and "games_failed=2" in f["detail"]


def test_gate_build_fails_every_season_when_the_engine_is_not_the_locked_one() -> None:
    f = vg.gate_build(2010, _stamp(), key=K, unlocked=STALE)
    assert f["verdict"] == "DIFF"
    assert STALE in f["detail"] and "--allow-unlocked-sdv" in f["detail"]


def test_run_gate_checks_the_installed_engine_against_uv_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stale but pinned venv (python/.venv at 0d857c6b) stages under its own key; its gate refuses."""
    _stage(tmp_path, _stamp(cache_key=cache_key()))
    monkeypatch.setattr(cache_guard, "lock_problem", lambda *a, **k: STALE)
    findings, code = vg.run_gate([2010], tmp_path, tmp_path, tmp_path)
    assert _build_finding(findings)["verdict"] == "DIFF" and code == 1
    assert STALE in str(_build_finding(findings)["detail"])
    findings, _ = vg.run_gate([2010], tmp_path, tmp_path, tmp_path, allow_unlocked=True)
    assert _build_finding(findings)["verdict"] == "OK"


def test_cutover_blocks_when_the_engine_is_not_the_locked_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stage(tmp_path, _stamp(cache_key=cache_key()))
    monkeypatch.setattr(cache_guard, "lock_problem", lambda *a, **k: STALE)
    ok, bad, _ = vc.check_gate([2010], tmp_path, tmp_path, tmp_path, set())
    assert not ok and any(STALE in f["detail"] for f in bad)
    _, bad, _ = vc.check_gate([2010], tmp_path, tmp_path, tmp_path, set(), allow_unlocked=True)
    assert not any(f["family"] == "build" for f in bad)


def test_gate_cli_passes_allow_unlocked_sdv_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict = {}

    def fake_run_gate(seasons, staging, repo, raw, **kw):  # noqa: ANN001, ANN202
        seen.update(kw)
        return [], 0

    monkeypatch.setattr(vg, "run_gate", fake_run_gate)
    args = ["-s", "2010", "-e", "2010", "--repo-root", str(tmp_path)]
    assert vg.main(args) == 0 and seen == {"allow_unlocked": False}
    assert vg.main([*args, "--allow-unlocked-sdv"]) == 0 and seen == {"allow_unlocked": True}
