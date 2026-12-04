"""Section-9.3 gate: diff staged v3 seasons against legacy + the raw store (WNBA).

WNBA mirror of ``nba_data_build.v3_gate``. For every requested season (bare
year) and each of the two comparable families:

``schedule``
    Staged ``wnba_schedule_{Y}.parquet`` vs legacy
    ``wnba_stats/schedules/parquet/wnba_stats_schedule_{Y}.parquet``. The
    legacy dataset carries team-level AND player-level (``measure_type='p'``)
    rows; team rows (``player_id`` null) drive the game set and the per-game
    home/away score reconciliation. Legacy game types outside the v3 scope
    (game-id type digit not in {2, 4}) are reported as *explained* exclusions.

``play_by_play``
    Staged ``wnba_play_by_play_{Y}.parquet`` vs legacy
    ``wnba_stats/pbp/parquet/play_by_play_{Y}.parquet`` game-id sets, plus a
    final-score reconciliation of the staged pbp (max ``score_home`` /
    ``score_away`` per game) against the staged schedule.

``build`` and ``build_empty``
    The backfill's build stamp: any failed game, or a season staged by an
    unlocked, unpinned or other sdv-py, is a ``build`` ``DIFF``. A season that
    built no game is its own family, ``build_empty``, so that
    ``--allow-diff SEASON:build_empty`` explains only that case and never a
    failed game or a stale engine.

Seasons with no legacy counterpart are validated against the raw store
instead: staged games vs captured ``playbyplayv3/{Y}/*.json`` files in the v3
scope, and a min-events-per-game floor. The daily build no longer writes
``play_by_play_{Y}`` (the release's pbp is the v3 file), so every season after
2026 takes this path. Exit is nonzero on any unexplained DIFF.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Optional, Union

import polars as pl

#: v3 scope: regular season (2) + playoffs (4) by game-id type digit.
CORE_TYPE_DIGITS = frozenset({"2", "4"})

MIN_EVENTS_PER_GAME = 1


def _ids(df: pl.DataFrame, col: str = "game_id") -> set[str]:
    if col not in df.columns:
        return set()
    return {str(v).zfill(10) for v in df[col].cast(pl.Utf8).drop_nulls().unique().to_list()}


def core_ids(ids: "set[str]") -> "set[str]":
    """Subset of ids whose game-type digit is in the v3 scope."""
    return {g for g in ids if len(g) >= 3 and g[2] in CORE_TYPE_DIGITS}


def legacy_schedule_path(repo_root: Union[str, Path], season: int) -> Path:
    return (
        Path(repo_root)
        / "wnba_stats"
        / "schedules"
        / "parquet"
        / f"wnba_stats_schedule_{season}.parquet"
    )


def legacy_pbp_path(repo_root: Union[str, Path], season: int) -> Path:
    return Path(repo_root) / "wnba_stats" / "pbp" / "parquet" / f"play_by_play_{season}.parquet"


def legacy_team_rows(df: pl.DataFrame) -> pl.DataFrame:
    """Team-level rows of the legacy schedule (player rows carry ``player_id``)."""
    if "player_id" in df.columns:
        return df.filter(pl.col("player_id").is_null())
    return df


def legacy_schedule_scores(df: pl.DataFrame) -> pl.DataFrame:
    """``game_id, home_pts, away_pts`` pivoted from legacy team rows."""
    t = legacy_team_rows(df)
    if not {"game_id", "matchup", "pts"} <= set(t.columns):
        return pl.DataFrame(schema={"game_id": pl.Utf8, "home_pts": pl.Int64, "away_pts": pl.Int64})
    t = t.select(
        pl.col("game_id").cast(pl.Utf8).str.zfill(10),
        pl.col("matchup").cast(pl.Utf8),
        pl.col("pts").cast(pl.Int64, strict=False),
    )
    home = (
        t.filter(pl.col("matchup").str.contains(" vs. ", literal=True))
        .group_by("game_id")
        .agg(pl.col("pts").max().alias("home_pts"))
    )
    away = (
        t.filter(pl.col("matchup").str.contains(" @ ", literal=True))
        .group_by("game_id")
        .agg(pl.col("pts").max().alias("away_pts"))
    )
    return home.join(away, on="game_id", how="full", coalesce=True)


def staged_schedule_scores(df: pl.DataFrame) -> pl.DataFrame:
    return df.select(
        pl.col("game_id").cast(pl.Utf8).str.zfill(10),
        pl.col("home_pts").cast(pl.Int64, strict=False),
        pl.col("away_pts").cast(pl.Int64, strict=False),
    )


def pbp_final_scores(df: pl.DataFrame) -> pl.DataFrame:
    """Per-game final score from staged pbp (max running score per game)."""
    if not {"game_id", "score_home", "score_away"} <= set(df.columns):
        return pl.DataFrame(schema={"game_id": pl.Utf8, "home_pts": pl.Int64, "away_pts": pl.Int64})
    return (
        df.select(
            pl.col("game_id").cast(pl.Utf8).str.zfill(10),
            pl.col("score_home").cast(pl.Int64, strict=False),
            pl.col("score_away").cast(pl.Int64, strict=False),
        )
        .group_by("game_id")
        .agg(
            pl.col("score_home").max().alias("home_pts"),
            pl.col("score_away").max().alias("away_pts"),
        )
    )


def compare_scores(a: pl.DataFrame, b: pl.DataFrame) -> "tuple[int, int, list[str]]":
    """(games compared, mismatches, sample mismatched ids) on the id overlap.

    Only rows where both sides carry both scores are compared -- a null score
    is a coverage note, not a mismatch.
    """
    j = a.join(b, on="game_id", how="inner", suffix="_b")
    j = j.filter(
        pl.col("home_pts").is_not_null()
        & pl.col("away_pts").is_not_null()
        & pl.col("home_pts_b").is_not_null()
        & pl.col("away_pts_b").is_not_null()
    )
    bad = j.filter(
        (pl.col("home_pts") != pl.col("home_pts_b")) | (pl.col("away_pts") != pl.col("away_pts_b"))
    )
    return j.height, bad.height, bad["game_id"].head(5).to_list()


def _finding(season: int, family: str, verdict: str, detail: str) -> dict[str, Any]:
    return {"season": season, "family": family, "verdict": verdict, "detail": detail}


def gate_build(
    season: int,
    stamp: Optional[dict[str, Any]],
    *,
    key: str,
    unlocked: Optional[str] = None,
) -> dict[str, Any]:
    """One season's build-family finding: was it staged by the installed sdv-py?

    Reads the backfill's build stamp (:func:`~wnba_data_build.v3_backfill.read_stamp`).
    A season with no stamp (staged before stamps existed) is ``MISSING_STAMP``; one
    whose stamp records another :func:`~wnba_data_build.cache_guard.cache_key` than
    *key*, or an unpinned identity (a local checkout), is ``DIFF``. Both block the
    cutover, which runs this gate, so a season the current engine did not build is
    never published beside seasons it did. A season where any game failed to build
    is ``DIFF`` too, as in the NBA gate: the parquets cannot show a game that raised.
    A season that built no game at all, with every other check passed, is reported
    under its own family, ``build_empty`` (``DIFF``), so the allowlist key
    ``SEASON:build_empty`` waives only that case.
    Matching the installed engine is not enough when that engine is stale:
    *unlocked* (from :func:`~wnba_data_build.cache_guard.lock_problem`) makes every
    season ``DIFF`` unless the installed sdv-py is the git commit ``uv.lock`` pins.

    Args:
        season: Bare-year season.
        stamp: The season's build stamp dict, or ``None`` when absent.
        key: The installed sdv-py's cache key.
        unlocked: Why the installed sdv-py is not the locked one, or ``None``.

    Returns:
        A ``build`` finding whose verdict is ``OK`` / ``DIFF`` / ``MISSING_STAMP``,
        or a ``build_empty`` ``DIFF``.
    """
    if stamp is None:
        return _finding(
            season,
            "build",
            "MISSING_STAMP",
            f"no wnba_build_stamp_{season}.json -- rerun the backfill for this season "
            f"(--rebuild -s {season} -e {season})",
        )
    detail = (
        f"games_indexed={stamp.get('games_indexed')} games_failed={stamp.get('games_failed')} "
        f"games_uncaptured={stamp.get('games_uncaptured')} "
        f"games_processed={stamp.get('games_processed')}"
    )
    if unlocked:
        detail = f"{unlocked} (or --allow-unlocked-sdv); {detail}"
        return _finding(season, "build", "DIFF", detail)
    staged_key = stamp.get("cache_key")
    if staged_key != key:
        detail = (
            f"staged by sdv-py {staged_key}, installed is {key} -- rerun the backfill for "
            f"this season (--rebuild -s {season} -e {season}); {detail}"
        )
        return _finding(season, "build", "DIFF", detail)
    if stamp.get("sdv_pinned") is not True:
        detail = (
            f"staged by an unpinned sdv-py ({staged_key}: no commit or archive hash) -- rerun "
            f"the backfill for this season from a locked install; {detail}"
        )
        return _finding(season, "build", "DIFF", detail)
    failed = int(stamp.get("games_failed") or 0)
    if not failed and int(stamp.get("games_processed") or 0) == 0:
        # A season that built no game can read green everywhere else: with no legacy
        # file, the schedule and pbp checks compare against raw captures, which pass
        # when nothing in scope was captured, and the cutover drops empty families
        # before publishing. Only an explained --allow-diff SEASON:build_empty passes
        # it; every other build check passed to reach here, so that key waives nothing
        # else.
        detail = (
            f"0 games built -- check the raw store for this season, or explain it with "
            f"--allow-diff {season}:build_empty; {detail}"
        )
        return _finding(season, "build_empty", "DIFF", detail)
    return _finding(season, "build", "DIFF" if failed else "OK", detail)


def gate_schedule(
    season: int,
    staged: Optional[pl.DataFrame],
    legacy: Optional[pl.DataFrame],
    raw_game_count: Optional[int],
) -> dict[str, Any]:
    """One season's schedule-family finding."""
    if staged is None:
        return _finding(season, "schedule", "MISSING_STAGED", "staged parquet absent")
    staged_set = _ids(staged)
    if legacy is None:
        detail = f"staged_games={len(staged_set)} raw_pbp_files={raw_game_count}"
        return _finding(season, "schedule", "NO_LEGACY", detail)
    legacy_all = _ids(legacy_team_rows(legacy))
    legacy_core = core_ids(legacy_all)
    explained = len(legacy_all) - len(legacy_core)
    missing = sorted(legacy_core - staged_set)
    extra = sorted(staged_set - legacy_core)
    n_cmp, n_bad, bad_ids = compare_scores(
        staged_schedule_scores(staged), legacy_schedule_scores(legacy)
    )
    detail = (
        f"staged={len(staged_set)} legacy_core={len(legacy_core)} "
        f"legacy_excluded_noncore={explained} missing_in_v3={len(missing)} "
        f"extra_in_v3={len(extra)} scores_compared={n_cmp} score_mismatch={n_bad}"
    )
    if missing:
        detail += f" missing_sample={missing[:5]}"
    if extra:
        detail += f" extra_sample={extra[:5]}"
    if n_bad:
        detail += f" mismatch_sample={bad_ids}"
    verdict = "OK" if not missing and not extra and n_bad == 0 else "DIFF"
    return _finding(season, "schedule", verdict, detail)


def gate_pbp(
    season: int,
    staged_pbp: Optional[pl.DataFrame],
    staged_sched: Optional[pl.DataFrame],
    legacy_pbp: Optional[pl.DataFrame],
    raw_ids: "Optional[set[str]]",
) -> dict[str, Any]:
    """One season's pbp-family finding."""
    if staged_pbp is None:
        return _finding(season, "play_by_play", "MISSING_STAGED", "staged parquet absent")
    staged_games = _ids(staged_pbp)
    events_per_game = (
        staged_pbp.group_by(pl.col("game_id").cast(pl.Utf8)).agg(pl.len())["len"]
        if "game_id" in staged_pbp.columns and staged_pbp.height
        else pl.Series([], dtype=pl.UInt32)
    )
    min_events = int(events_per_game.min()) if len(events_per_game) else 0

    n_cmp = n_bad = 0
    bad_ids: list[str] = []
    if staged_sched is not None:
        n_cmp, n_bad, bad_ids = compare_scores(
            pbp_final_scores(staged_pbp), staged_schedule_scores(staged_sched)
        )

    if legacy_pbp is not None:
        legacy_core = core_ids(_ids(legacy_pbp))
        missing = sorted(legacy_core - staged_games)
        extra = sorted(staged_games - legacy_core)
        detail = (
            f"staged_games={len(staged_games)} legacy_core_games={len(legacy_core)} "
            f"missing_in_v3={len(missing)} extra_in_v3={len(extra)} "
            f"min_events={min_events} scores_vs_sched={n_cmp} score_mismatch={n_bad}"
        )
        if missing:
            detail += f" missing_sample={missing[:5]}"
        if extra:
            detail += f" extra_sample={extra[:5]}"
        if n_bad:
            detail += f" mismatch_sample={bad_ids}"
        ok = not missing and not extra and n_bad == 0 and min_events >= MIN_EVENTS_PER_GAME
        return _finding(season, "play_by_play", "OK" if ok else "DIFF", detail)

    # Raw captures outside the v3 scope (an All-Star or preseason game) are not
    # uncompiled games, as legacy ones are not missing ones in the branch above.
    # Since the daily build stopped writing play_by_play_{Y} (2026-12), every new
    # season takes this branch.
    captured = raw_ids or set()
    raw_ids = core_ids(captured)
    uncompiled = sorted(raw_ids - staged_games)
    phantom = sorted(staged_games - raw_ids)
    detail = (
        f"staged_games={len(staged_games)} raw_captured={len(raw_ids)} "
        f"uncompiled={len(uncompiled)} phantom={len(phantom)} min_events={min_events} "
        f"scores_vs_sched={n_cmp} score_mismatch={n_bad}"
    )
    if len(captured) > len(raw_ids):
        detail += f" raw_out_of_scope={len(captured) - len(raw_ids)}"
    if uncompiled:
        detail += f" uncompiled_sample={uncompiled[:5]}"
    if phantom:
        detail += f" phantom_sample={phantom[:5]}"
    ok = (
        not uncompiled
        and not phantom
        and n_bad == 0
        and (min_events >= MIN_EVENTS_PER_GAME or not staged_games)
    )
    return _finding(season, "play_by_play", "NO_LEGACY_OK" if ok else "DIFF", detail)


def _read_optional(path: Path) -> Optional[pl.DataFrame]:
    return pl.read_parquet(path) if path.exists() else None


def raw_captured_ids(raw_root: Union[str, Path], season: int) -> "set[str]":
    d = Path(raw_root) / "playbyplayv3" / str(season)
    if not d.is_dir():
        return set()
    return {p.stem[:10] for p in d.glob("*.json")}


def run_gate(
    seasons: "list[int]",
    staging: Union[str, Path],
    repo_root: Union[str, Path],
    raw_root: Union[str, Path],
    *,
    allow_unlocked: bool = False,
) -> "tuple[list[dict[str, Any]], int]":
    """Gate every season; returns (findings, exit_code).

    ``allow_unlocked`` skips the check that the installed sdv-py is the ``uv.lock``
    commit (:func:`~wnba_data_build.cache_guard.lock_problem`); the staged-key check
    still runs.
    """
    from . import cache_guard
    from .v3_backfill import read_stamp, season_paths

    key = cache_guard.cache_key()
    unlocked = None if allow_unlocked else cache_guard.lock_problem()
    findings: list[dict[str, Any]] = []
    for season in seasons:
        paths = season_paths(staging, season)
        staged_sched = _read_optional(paths["schedule"])
        staged_pbp = _read_optional(paths["play_by_play"])
        raw_ids = raw_captured_ids(raw_root, season)
        findings.append(gate_build(season, read_stamp(staging, season), key=key, unlocked=unlocked))
        findings.append(
            gate_schedule(
                season,
                staged_sched,
                _read_optional(legacy_schedule_path(repo_root, season)),
                len(raw_ids) or None,
            )
        )
        findings.append(
            gate_pbp(
                season,
                staged_pbp,
                staged_sched,
                _read_optional(legacy_pbp_path(repo_root, season)),
                raw_ids,
            )
        )
    bad = {"DIFF", "MISSING_STAGED", "MISSING_STAMP"}
    exit_code = 1 if any(f["verdict"] in bad for f in findings) else 0
    return findings, exit_code


def main(argv: Optional[list[str]] = None) -> int:
    """CLI: ``python -m wnba_data_build.v3_gate -s 1997 -e 2026``."""
    ap = argparse.ArgumentParser(
        prog="wnba_data_build.v3_gate",
        description="Program V section-9.3 gate: staged v3 vs legacy + raw store.",
    )
    ap.add_argument("-s", "--start-season", type=int, default=1997)
    ap.add_argument("-e", "--end-season", type=int, default=2026)
    ap.add_argument("--staging", default=None, help="default: {repo}/v3_staging")
    ap.add_argument("--repo-root", default=None)
    ap.add_argument(
        "--raw-root", default=None, help="default: sibling wehoop-wnba-stats-raw wnba_stats/json"
    )
    ap.add_argument(
        "--allow-unlocked-sdv",
        action="store_true",
        help="do not require the installed sportsdataverse-py to be the uv.lock commit",
    )
    args = ap.parse_args(argv)

    from .v3_backfill import repo_root_default

    repo = Path(args.repo_root) if args.repo_root else repo_root_default()
    staging = Path(args.staging) if args.staging else repo / "v3_staging"
    raw_root = (
        Path(args.raw_root)
        if args.raw_root
        else repo.parent / "wehoop-wnba-stats-raw" / "wnba_stats" / "json"
    )

    seasons = list(range(args.start_season, args.end_season + 1))
    findings, exit_code = run_gate(
        seasons, staging, repo, raw_root, allow_unlocked=args.allow_unlocked_sdv
    )
    print(f"{'season':>6} {'family':<14} {'verdict':<14} detail")
    for f in findings:
        print(f"{f['season']:>6} {f['family']:<14} {f['verdict']:<14} {f['detail']}")
    print(f"gate: {'FAIL' if exit_code else 'PASS'} ({len(findings)} findings)")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
