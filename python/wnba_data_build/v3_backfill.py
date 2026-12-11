"""Program V (design §9, D28) v3 backfill: D26b-named season parquets into staging.

WNBA mirror of ``hoopR-nba-stats-data``'s ``nba_data_build.v3_backfill``. Builds the
four v3 families -- ``schedule`` / ``play_by_play`` / ``possessions`` / ``lineups`` --
for a range of seasons entirely from the committed ``wehoop-wnba-stats-raw`` store
(no network; the sdv-py engine is pinned read-only on the store by
:mod:`.from_raw`). Output goes to a **staging** directory (default
``{repo}/v3_staging``, gitignored) with the D26b cutover names::

    wnba_schedule_2010.parquet       # WNBA seasons are bare years
    wnba_play_by_play_2010.parquet
    wnba_possessions_2010.parquet
    wnba_lineups_2010.parquet

The committed tree is untouched until the section-9.3 gate (:mod:`.v3_gate`)
passes; the cutover move + tag swap (D26d) is a separate operator decision.

Resumability is two-level: a per-game frame cache (``{repo}/.wnba_pipeline_cache/{key}/``)
and a season whose four staged parquets exist is skipped unless ``--rebuild``. Both levels are
keyed on the installed sportsdataverse-py (:func:`~wnba_data_build.cache_guard.cache_key`:
version + git commit + ``PIPELINE_VERSION``): a game cached, or a season staged (its
``wnba_build_stamp_{season}.json``), by any other engine is rebuilt, never reused.
``--rebuild`` ignores the per-game cache too and recompiles every game of the seasons it
builds. An unpinned sportsdataverse-py (a local checkout or directory install:
:func:`~wnba_data_build.cache_guard.identity_pinned`) rebuilds everything unless
``--allow-unpinned-cache``. Each season logs its cache key and hit/miss counts.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

import polars as pl

from . import raw
from .cache_guard import cache_key, identity_pinned, lock_problem, newest_dirs, sdv_identity
from .from_raw import ProcessedGame, process_game

FAMILIES = ("schedule", "play_by_play", "possessions", "lineups")

#: The staged seasons' own schema, beside the sdv-py identity in the build stamp: bump it when this module
#: changes what a season writes, so a season staged at the same sdv-py pin is rebuilt, not skipped.
#: 1 = the canonical cross-league columns (NM-0064).
SEASON_SCHEMA = 1

#: ProcessedGame field backing each non-schedule family.
_FRAME_OF = {
    "play_by_play": "enhanced_pbp",
    "possessions": "possessions",
    "lineups": "on_court",
}

_FRAME_NAMES = tuple(_FRAME_OF.values())

_GAMELOG_VARIANTS = ("regular-season", "playoffs")

_PLAYER_SLOT_RE = re.compile(r"^(?:off|def|home|away)_player_[1-5]$")


def _log(msg: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {msg}", flush=True)


def with_possession_flags(poss: pl.DataFrame, pbp: pl.DataFrame) -> pl.DataFrame:
    """BB-D7's ``seconds_to_first_shot`` / ``is_transition`` / ``is_garbage_time`` and BB-D44's 2-for-1 columns.

    sportsdataverse-py's :func:`~sportsdataverse.nba.nba_possession_flags.add_possession_flags`
    (NBA and WNBA, the 2002-05 halves included), over the season's possessions and the play-by-play
    they came from. Flags already on the frame are recomputed, so a rebuilt season carries the
    installed window.
    The 2-for-1 columns (sportsdataverse-py's
    :func:`~sportsdataverse.nba.nba_possession_flags.add_two_for_one_flags`) follow, null outside
    the end-of-period window and for a game played in halves.
    """
    from sportsdataverse.nba.nba_possession_flags import (
        POSSESSION_FLAGS_SCHEMA,
        TWO_FOR_ONE_SCHEMA,
        add_possession_flags,
        add_two_for_one_flags,
    )

    if "possession_start_type" not in poss.columns:  # the empty-season placeholder frame
        return poss
    bare = poss.drop(*POSSESSION_FLAGS_SCHEMA, *TWO_FOR_ONE_SCHEMA, strict=False)
    # BB-D44 after BB-D7: two_for_one_summary reads is_garbage_time beside the 2-for-1 columns
    return add_two_for_one_flags(add_possession_flags(bare, pbp), pbp)


def with_canonical_pbp_columns(pbp: pl.DataFrame) -> pl.DataFrame:
    """The NCAA release's names on the season's pbp (sportsdataverse-py ``nba_pbp_canonical``, NM-0064).

    Running score as Int64 (``home_score`` / ``away_score``), ``home_team_id`` / ``away_team_id``,
    ``turnover_type``, ``assist_player_id`` and ``is_paint`` (the WNBA pbp has no ``off_player_n`` slots, so no
    on-floor ids). Run on the season, not per game: it groups by ``game_id`` (identical output) at about a tenth
    of the per-game cost.
    """
    from sportsdataverse.nba.nba_pbp_canonical import nba_pbp_canonical

    if "order_index" not in pbp.columns:  # the empty-season placeholder frame
        return pbp
    # rechunk: a many-chunk season concat panics inside the canonical builder (polars, 2026-12-11)
    out = nba_pbp_canonical(pbp.rechunk())
    # the released columns keep their order (the builder re-derives some at the end); the new ones follow
    return out.select(*pbp.columns, *(c for c in out.columns if c not in pbp.columns))


def with_canonical_possession_columns(poss: pl.DataFrame, pbp: pl.DataFrame) -> pl.DataFrame:
    """The NCAA possessions view's remaining names (sportsdataverse-py ``nba_possessions_canonical``, NM-0064).

    ``home_team_id`` / ``away_team_id``, ``is_home_offense``, ``start_score_off`` / ``start_score_def``,
    ``duration_seconds``, ``is_assisted``, ``first_shot_type`` and, where the possessions carry the slots,
    ``off_player_n_id`` / ``def_player_n_id``. No ``game_date``: neither input carries one (a schedule join).
    Runs after :func:`with_possession_flags`, so the flags it would fill as nulls are already there.
    """
    from sportsdataverse.nba.nba_pbp_canonical import nba_possessions_canonical

    if (
        "start_order_index" not in poss.columns or "order_index" not in pbp.columns
    ):  # empty-season placeholders
        return poss
    if poss.schema["game_id"] != pbp.schema["game_id"]:
        raise ValueError(
            f"game_id dtypes differ: possessions {poss.schema['game_id']} vs pbp {pbp.schema['game_id']}"
        )
    out = nba_possessions_canonical(poss.rechunk(), pbp.rechunk())
    return out.select(*poss.columns, *(c for c in out.columns if c not in poss.columns))


def repo_root_default() -> Path:
    """Repo root inferred from this file (…/python/wnba_data_build/v3_backfill.py)."""
    return Path(__file__).resolve().parents[2]


def season_paths(staging: Union[str, Path], season: int) -> dict[str, Path]:
    """D26b staged parquet path per family for one (bare-year) season."""
    staging = Path(staging)
    return {fam: staging / f"wnba_{fam}_{season}.parquet" for fam in FAMILIES}


def stamp_path(staging: Union[str, Path], season: int) -> Path:
    """The staged season's build stamp: the cache key it was built under, plus hit/miss counts."""
    return Path(staging) / f"wnba_build_stamp_{season}.json"


def read_stamp(staging: Union[str, Path], season: int) -> Optional[dict[str, Any]]:
    """The season's build stamp, or ``None`` when absent, unreadable or for another season."""
    try:
        loaded = json.loads(stamp_path(staging, season).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(loaded, dict) or loaded.get("season") != season:
        return None
    return loaded


def season_done(staging: Union[str, Path], season: int, key: str) -> bool:
    """True when all four staged parquets exist under *key* (the resume checkpoint).

    The season's build stamp must record that same
    :func:`~wnba_data_build.cache_guard.cache_key`: a season staged by another
    sportsdataverse-py (or before stamps existed) is not done, nor one staged under another
    :data:`SEASON_SCHEMA` (this module's own output changed at the same pin). Nor is one whose
    stamp records a failed game: a plain re-run retries it (the per-game cache
    serves the games that built) instead of skipping the season and reporting the
    same failure again.
    """
    if not all(p.exists() for p in season_paths(staging, season).values()):
        return False
    stamp = read_stamp(staging, season)
    if stamp is None or stamp.get("cache_key") != key or stamp.get("season_schema") != SEASON_SCHEMA:
        return False
    return not int(stamp.get("games_failed") or 0)


_SCHEDULE_SCHEMA: dict[str, type[pl.DataType]] = {
    "game_id": pl.Utf8,
    "season": pl.Int64,
    "season_type": pl.Utf8,
    "game_date": pl.Utf8,
    "matchup": pl.Utf8,
    "home_team_id": pl.Int64,
    "home_team_abbreviation": pl.Utf8,
    "home_team_name": pl.Utf8,
    "home_pts": pl.Int64,
    "home_wl": pl.Utf8,
    "away_team_id": pl.Int64,
    "away_team_abbreviation": pl.Utf8,
    "away_team_name": pl.Utf8,
    "away_pts": pl.Int64,
    "away_wl": pl.Utf8,
}


def schedule_from_gamelog(raw_root: Union[str, Path], season: int) -> pl.DataFrame:
    """Game-level schedule pivoted from the raw ``leaguegamelog`` team rows.

    One row per game; the home side is the team whose MATCHUP contains ``vs.``.
    Utf8 zero-filled ``game_id``. Empty frame with the documented schema when
    nothing was captured.
    """
    games: dict[str, dict[str, Any]] = {}
    for variant in _GAMELOG_VARIANTS:
        payload = raw.read_season(raw_root, "leaguegamelog", season, variant)
        if not isinstance(payload, dict):
            continue
        for rs in payload.get("resultSets") or []:
            headers = [str(h).upper() for h in rs.get("headers") or []]
            if "GAME_ID" not in headers:
                continue
            idx = {h: i for i, h in enumerate(headers)}

            def col(row: list[Any], name: str) -> Any:
                i = idx.get(name)
                return row[i] if i is not None and i < len(row) else None

            for row in rs.get("rowSet") or []:
                gid_raw = col(row, "GAME_ID")
                if gid_raw is None:
                    continue
                gid = str(gid_raw).zfill(10)
                rec = games.setdefault(
                    gid,
                    {
                        "game_id": gid,
                        "season": season,
                        "season_type": variant,
                        "game_date": None,
                        "matchup": None,
                    },
                )
                matchup = str(col(row, "MATCHUP") or "")
                side = "home" if " vs. " in matchup else "away"
                rec["game_date"] = rec["game_date"] or col(row, "GAME_DATE")
                if side == "home":
                    rec["matchup"] = matchup or rec["matchup"]
                pts = col(row, "PTS")
                rec[f"{side}_team_id"] = col(row, "TEAM_ID")
                rec[f"{side}_team_abbreviation"] = col(row, "TEAM_ABBREVIATION")
                rec[f"{side}_team_name"] = col(row, "TEAM_NAME")
                rec[f"{side}_pts"] = int(pts) if pts is not None else None
                rec[f"{side}_wl"] = col(row, "WL")
            break
    rows_out = [
        {k: g.get(k) for k in _SCHEDULE_SCHEMA}
        for g in sorted(games.values(), key=lambda g: str(g["game_id"]))
    ]
    return pl.DataFrame(rows_out, schema=_SCHEDULE_SCHEMA)


def _coerce_id_dtypes(df: pl.DataFrame) -> pl.DataFrame:
    """Pin join-key dtypes after a ``diagonal_relaxed`` concat.

    ``game_id`` -> Utf8; other ``*_id`` columns and on-court player-slot
    columns -> Int64 (mirrors the NBA repo's rollup).
    """
    exprs = []
    for name, dtype in df.schema.items():
        if name == "game_id":
            exprs.append(pl.col(name).cast(pl.Utf8))
        elif (name.endswith("_id") or _PLAYER_SLOT_RE.match(name)) and dtype != pl.Utf8:
            exprs.append(pl.col(name).cast(pl.Int64))
    return df.with_columns(exprs) if exprs else df


def identity_cache_dir(
    cache_root: Union[str, Path], identity: Optional[dict[str, Any]] = None
) -> Path:
    """The cache directory for one sdv-py identity: ``{cache_root}/{cache_key(identity)}``."""
    return Path(cache_root) / cache_key(identity)


def _cache_paths(
    cache_root: Union[str, Path],
    season: int,
    game_id: str,
    identity: Optional[dict[str, Any]] = None,
) -> dict[str, Path]:
    d = identity_cache_dir(cache_root, identity) / f"games_{season}"
    return {name: d / f"{game_id}_{name}.parquet" for name in _FRAME_NAMES}


def _read_game_cache(
    cache_root: Union[str, Path],
    season: int,
    game_id: str,
    *,
    identity: Optional[dict[str, Any]] = None,
    allow_unpinned: bool = False,
) -> Optional[ProcessedGame]:
    """One game's cached frames under *identity* (default: the installed sdv-py), else None.

    Only that identity's directory is read, so a game cached by another
    sportsdataverse-py version, source, commit or ``PIPELINE_VERSION`` is a miss. So is
    every game when the identity is not pinned and *allow_unpinned* is False, and a
    cache file that cannot be read.
    """
    ident = sdv_identity() if identity is None else identity
    if not (allow_unpinned or identity_pinned(ident)):
        return None
    paths = _cache_paths(cache_root, season, game_id, ident)
    if not all(p.exists() for p in paths.values()):
        return None
    try:
        frames = {name: pl.read_parquet(path) for name, path in paths.items()}
    except Exception:  # noqa: BLE001 - a truncated/corrupt cache file is a miss, not a crash
        return None
    return ProcessedGame(game_id=str(game_id).zfill(10), **frames)


def _write_game_cache(
    cache_root: Union[str, Path],
    season: int,
    pg: ProcessedGame,
    *,
    identity: Optional[dict[str, Any]] = None,
) -> None:
    ident_file = identity_cache_dir(cache_root, identity) / "identity.json"
    if not ident_file.exists():  # informational: the directory name already is the identity
        ident_file.parent.mkdir(parents=True, exist_ok=True)
        ident = sdv_identity() if identity is None else identity
        ident_file.write_text(json.dumps(ident, sort_keys=True), encoding="utf-8")
    paths = _cache_paths(cache_root, season, pg.game_id, identity)
    # Unlink every frame before the first write, so a rewrite that stops part-way
    # (--rebuild, a crash) leaves at least one path missing and the next read is a
    # miss, never a mix of old and new frames. Each frame is written to a temp name
    # and moved into place, so no reader sees a half-written file.
    for path in paths.values():
        path.unlink(missing_ok=True)
    for name, path in paths.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        getattr(pg, name).write_parquet(tmp)
        os.replace(tmp, path)


def build_season(
    raw_root: Union[str, Path],
    season: int,
    staging: Union[str, Path],
    cache_root: Union[str, Path],
    *,
    rebuild: bool = False,
    identity: Optional[dict[str, Any]] = None,
    allow_unpinned: bool = False,
) -> dict[str, Any]:
    """Build one season's four staged parquets from the raw store.

    Skips entirely (``status="skipped"``) when the four parquets already exist,
    were staged under the installed sdv-py's cache key, and ``rebuild`` is False.
    The per-game cache is read only under that same key, and not at all when
    ``rebuild`` is True. An unpinned sdv-py (a local checkout or directory
    install) rebuilds as if ``rebuild`` were True unless ``allow_unpinned``. A game
    the engine cannot ground costs that game, not the season (mirrors
    :func:`.from_raw.process_game`).

    Args:
        raw_root: Raw-store json root.
        season: Bare-year season.
        staging: Staging directory for the four parquets and the build stamp.
        cache_root: Per-game cache root; entries live under ``{cache_root}/{key}/``.
        rebuild: Rebuild even when the season is staged, recompiling every game
            instead of reading the per-game cache.
        identity: The sdv-py identity to key on. Defaults to the installed one
            (:func:`~wnba_data_build.cache_guard.sdv_identity`).
        allow_unpinned: Reuse the cache and staged seasons even when the identity
            is not pinned (``--allow-unpinned-cache``).

    Returns:
        The season's build summary (also the build stamp), including ``cache_key``,
        ``sdv_pinned``, ``cache_hits`` and ``cache_misses``.
    """
    ident = sdv_identity() if identity is None else identity
    key = cache_key(ident)
    pinned = identity_pinned(ident)
    reuse = pinned or allow_unpinned
    if not reuse and not rebuild:
        _log(
            f"season {season}: sdv-py {key} is not pinned to a commit or archive hash -- "
            "rebuilding without the cache (--allow-unpinned-cache to reuse it)"
        )
    if not rebuild and reuse and season_done(staging, season, key):
        return {**(read_stamp(staging, season) or {}), "season": season, "status": "skipped"}
    prior = read_stamp(staging, season)
    if not rebuild and reuse and prior is not None and prior.get("cache_key") != key:
        _log(
            f"season {season} staged under cache key {prior.get('cache_key')} != {key} "
            "-- rebuilding"
        )

    # Drop the checkpoint first: a rebuild that fails part-way must not leave four parquets that mark
    # the mixed old/new season done. Lineups is the last file written, so all four exist again only
    # once every write has landed.
    season_paths(staging, season)["lineups"].unlink(missing_ok=True)
    stamp_path(staging, season).unlink(missing_ok=True)
    t0 = time.time()
    sched = schedule_from_gamelog(raw_root, season)
    game_ids = sched["game_id"].to_list()

    captured = set(raw.available_games(raw_root, "playbyplayv3", season))
    processed: list[ProcessedGame] = []
    uncaptured: list[str] = []
    failed: list[str] = []
    hits = misses = 0
    for n, gid in enumerate(game_ids, 1):
        if gid not in captured:
            uncaptured.append(gid)
            continue
        pg = (
            None
            if rebuild or not reuse
            else _read_game_cache(
                cache_root, season, gid, identity=ident, allow_unpinned=allow_unpinned
            )
        )
        if pg is not None:
            hits += 1
        else:
            misses += 1
            got = process_game(raw_root, gid)
            if got is None:
                failed.append(gid)
                _log(f"  season {season} game {gid} FAILED (no pbp, or the engine or context step raised: see the warning above)")
                continue
            # Stamp identity onto every frame before caching (process_season parity).
            pg = ProcessedGame(
                game_id=got.game_id,
                enhanced_pbp=got.enhanced_pbp.with_columns(
                    game_id=pl.lit(got.game_id), season=pl.lit(season, dtype=pl.Int64)
                ),
                on_court=got.on_court.with_columns(
                    game_id=pl.lit(got.game_id), season=pl.lit(season, dtype=pl.Int64)
                ),
                possessions=got.possessions.with_columns(
                    game_id=pl.lit(got.game_id), season=pl.lit(season, dtype=pl.Int64)
                ),
            )
            _write_game_cache(cache_root, season, pg, identity=ident)
        processed.append(pg)
        if n % 50 == 0:
            _log(f"  season {season}: {n}/{len(game_ids)} games ({len(failed)} failed)")
    _log(
        f"  season {season} cache key={key}: {hits} hit, {misses} miss"
        + (" (--rebuild: cache not read)" if rebuild else "")
        + ("" if reuse else " (unpinned sdv-py: cache not read)")
    )

    paths = season_paths(staging, season)
    Path(staging).mkdir(parents=True, exist_ok=True)
    rows: dict[str, int] = {}
    # play_by_play is built before possessions (_FRAME_OF order): the flags read it
    built: dict[str, pl.DataFrame] = {}

    sched.write_parquet(paths["schedule"])
    rows["schedule"] = sched.height

    for fam, attr in _FRAME_OF.items():
        frames = [getattr(pg, attr) for pg in processed]
        frames = [f for f in frames if isinstance(f, pl.DataFrame) and not f.is_empty()]
        if frames:
            df = pl.concat(frames, how="diagonal_relaxed")
            df = _coerce_id_dtypes(df)
        else:
            df = pl.DataFrame({"game_id": pl.Series([], dtype=pl.Utf8)})
        if fam == "possessions":
            df = with_possession_flags(df, built["play_by_play"])
            df = with_canonical_possession_columns(df, built["play_by_play"])
        built[fam] = df
        if fam == "play_by_play":
            # the possessions read the engine's own columns (above); only the written pbp gets the canonical ones
            df = with_canonical_pbp_columns(df)
        df.write_parquet(paths[fam])
        rows[fam] = df.height

    # on_court reconstruction needs a `gamerotation` capture, which is sparse in
    # the raw store for older seasons (2010: 27 of 220 games). Report it per
    # season so a near-empty `lineups` family reads as the upstream capture gap
    # it is, rather than looking like a silent compile failure.
    games_with_lineups = sum(
        1
        for pg in processed
        if isinstance(pg.on_court, pl.DataFrame) and not pg.on_court.is_empty()
    )

    summary = {
        "season": season,
        "status": "built",
        "games_indexed": len(game_ids),
        "games_uncaptured": len(uncaptured),
        "games_failed": len(failed),
        "games_processed": len(processed),
        "games_with_lineups": games_with_lineups,
        "rows": rows,
        "cache_key": key,
        "season_schema": SEASON_SCHEMA,
        "sdv_pinned": pinned,
        "cache_hits": hits,
        "cache_misses": misses,
        "secs": round(time.time() - t0, 1),
    }
    # Written after every parquet: the season is done under this key only once all four landed.
    stamp_path(staging, season).write_text(json.dumps(summary), encoding="utf-8")
    return summary


def _log_cache_identity(
    cache_root: Union[str, Path], *, rebuild: bool, allow_unpinned: bool
) -> None:
    """Log the cache identity in use and any cache content it will never read."""
    ident = sdv_identity()
    key = cache_key(ident)
    _log(
        f"sdv-py identity: version={ident['sdv_version']} source={ident['sdv_source']} "
        f"commit={ident['sdv_commit']} archive={ident['sdv_archive']} "
        f"PIPELINE_VERSION={ident['pipeline_version']} -> cache key {key} "
        f"({identity_cache_dir(cache_root, ident)}){' [--rebuild: not read]' if rebuild else ''}"
    )
    unlocked = lock_problem(ident)
    if unlocked:
        _log(f"WARNING: {unlocked}; the gate and cutover will refuse what this run stages")
    if not identity_pinned(ident):
        _log(
            f"WARNING: sportsdataverse-py is not pinned (source={ident['sdv_source']}): "
            + (
                "--allow-unpinned-cache set, so the cache and staged seasons ARE reused and "
                "edits to that code do NOT change the key"
                if allow_unpinned
                else "every season is rebuilt and the cache is not read"
            )
        )
    root = Path(cache_root)
    if root.is_dir():
        dirs = [(p.name, p.stat().st_mtime) for p in root.iterdir() if p.is_dir()]
        legacy = [d for d in dirs if d[0].startswith("games_")]
        others = [d for d in dirs if d[0].startswith("sdv-") and d[0] != key]
        if legacy:
            _log(f"ignoring {len(legacy)} unkeyed legacy cache dirs under {root} (never read)")
        if others:
            _log(
                f"ignoring {len(others)} cache dirs of other sdv-py identities "
                f"(newest: {newest_dirs(others)})"
            )


def main(argv: Optional[list[str]] = None) -> int:
    """CLI: ``python -m wnba_data_build.v3_backfill -s 1997 -e 2026``."""
    ap = argparse.ArgumentParser(
        prog="wnba_data_build.v3_backfill",
        description="Program V v3 backfill (D26/D26b/D28): raw store -> staged season parquets.",
    )
    ap.add_argument("-s", "--start-season", type=int, default=1997, help="first season (bare year)")
    ap.add_argument("-e", "--end-season", type=int, default=2026, help="last season (bare year)")
    ap.add_argument(
        "--raw-root",
        default=None,
        help="wehoop-wnba-stats-raw json root (default: sibling checkout wnba_stats/json)",
    )
    ap.add_argument("--staging", default=None, help="staging dir (default: {repo}/v3_staging)")
    ap.add_argument(
        "--cache-dir",
        default=None,
        help="per-game cache root; entries go under {key}/ (default: {repo}/.wnba_pipeline_cache)",
    )
    ap.add_argument(
        "--rebuild",
        action="store_true",
        help="rebuild seasons whose staged parquets exist, ignoring the per-game cache",
    )
    ap.add_argument(
        "--allow-unpinned-cache",
        action="store_true",
        help="reuse the cache and staged seasons even when sdv-py is a local or directory "
        "install (no commit or archive hash): edits to that code then go unnoticed",
    )
    args = ap.parse_args(argv)

    repo = repo_root_default()
    raw_root = (
        Path(args.raw_root)
        if args.raw_root
        else repo.parent / "wehoop-wnba-stats-raw" / "wnba_stats" / "json"
    )
    staging = Path(args.staging) if args.staging else repo / "v3_staging"
    cache_root = Path(args.cache_dir) if args.cache_dir else repo / ".wnba_pipeline_cache"

    if not Path(raw_root).is_dir():
        _log(f"raw store not found at {raw_root} -- pass --raw-root")
        return 2

    _log(
        f"v3 backfill seasons {args.start_season}-{args.end_season} "
        f"raw={raw_root} staging={staging} cache={cache_root}"
    )
    _log_cache_identity(cache_root, rebuild=args.rebuild, allow_unpinned=args.allow_unpinned_cache)
    failures = 0
    failed_games = 0
    for season in range(args.start_season, args.end_season + 1):
        try:
            summary = build_season(
                raw_root,
                season,
                staging,
                cache_root,
                rebuild=args.rebuild,
                allow_unpinned=args.allow_unpinned_cache,
            )
        except Exception as exc:  # noqa: BLE001 - keep the range going, report at exit
            failures += 1
            _log(f"season {season} ERROR: {type(exc).__name__}: {exc}")
            continue
        n_failed = int(summary.get("games_failed") or 0)
        failed_games += n_failed
        prefix = f"season {season} GAMES_FAILED={n_failed}" if n_failed else f"season {season}"
        _log(f"{prefix}: {summary}")
    # A game that failed to build is missing from the staged parquets: that is an
    # exit-code-worthy result (as in the NBA twin), not a line buried in the log.
    _log(f"done ({failures} season-level failures, {failed_games} game-level failures)")
    return 1 if failures or failed_games else 0


if __name__ == "__main__":
    sys.exit(main())
