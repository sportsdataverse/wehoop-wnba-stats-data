"""Stage 99 — schedule master, games-in-data-repo manifest, and coverage index.

Runs LAST in the daily processor, after every dataset is built. Thin shim over
``wnba_data_build.master``; emits both D34 artifacts from one in-memory frame
so they cannot drift:

* ``wnba_stats/wnba_stats_schedule_master.parquet`` — every game the schedule
  knows about (the denominator), one row per game.
* ``wnba_stats/wnba_stats_games_in_data_repo.parquet`` — only games with >=1
  ``in_*`` flag true (the numerator; what consumers join against).
* ``wnba_stats/wnba_stats_schedule_coverage.parquet`` — one row per
  (season, season_type_id) with per-dataset build coverage.

The ``in_*`` flag set is derived from the ``DATASETS`` registry
(``level == "game"``) and is stamped into the committed per-season schedule
files — the origin of every flag — by one of two sources:

* ``--built-dir <out> --season <year>``: this run's built artifacts
  (exact; used in-loop by ``daily_wnba_stats_python_processor.sh``), except
  ``in_pbp``, read from the committed v3 ``pbp/parquet/wnba_play_by_play_{year}``
  under ``--base`` (the build no longer writes a pbp file).
* ``--raw-root <json base>``: raw-store presence of each dataset's source
  endpoint (faithful proxy — the reshaper is a pure function of the raw
  store; used for full-history backfills on a machine with the -raw sibling),
  except ``in_pbp``, read from the committed v3 tree file as above.

Every run that rebuilds the master (no ``--stamp-only``) first restamps
``in_pbp`` in every season file from the committed v3 tree files, rewriting
only the files whose flag changes. The nightly season refresh commits a
season's v3 pbp file after that day's in-loop stamp, so without this the
season's last games would keep ``in_pbp`` false until the season was built
again; the next daily run repairs them instead.

WNBA seasons are bare calendar years (``--season 2025`` targets
``wnba_stats_schedule_2025.parquet``) — no span conversion, unlike the NBA
twin. The yearly files are mixed-grain leaguegamelog frames (team rows plus
player game-log rows); the master build keeps the team rows and pivots them
to one row per game.

Stage 99 is not a dataset shim: it has no registry entry and no ``DATASET``
constant. Number 99 is reserved for the schedule master (spec D16/D34).

Example:
    Union the committed season schedules into the master + manifest::

        uv run python python/wnba_stats_99_schedule_master_creation.py

    Restamp every season from the local -raw sibling, then rebuild::

        uv run python python/wnba_stats_99_schedule_master_creation.py \
            --raw-root ../wehoop-wnba-stats-raw/wnba_stats/json
"""

from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl
from wnba_data_build.master import (
    build_coverage,
    build_master,
    flag_columns,
    games_in_data_repo,
    raw_store_game_ids,
    stamp_from_built,
    stamp_from_raw,
    stamp_tree_flags,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
LEAGUE = "wnba_stats"


def _season_of(path: Path) -> int:
    """``wnba_stats_schedule_2025.parquet`` -> 2025."""
    return int(path.stem.rsplit("_", 1)[1])


def restamp_tree_flags(base: Path, paths: list[Path]) -> int:
    """Restamp ``in_pbp`` in each season file from the tree; return how many changed.

    A file is rewritten only when a flag changes, so an unchanged season leaves
    nothing for the schedule commit to pick up.
    """
    changed = 0
    for path in paths:
        current = pl.read_parquet(path)
        stamped = stamp_tree_flags(current, _season_of(path), base)
        flags = list(flag_columns())
        if all(c in current.columns for c in flags) and stamped.select(flags).equals(
            current.select(flags)
        ):
            continue
        stamped.write_parquet(path)
        changed += 1
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=str(REPO_ROOT / LEAGUE), help="dataset tree root")
    parser.add_argument("--built-dir", default=None, help="build --out dir to restamp from")
    parser.add_argument(
        "--season", type=int, default=None, help="calendar-year season for --built-dir"
    )
    parser.add_argument(
        "--raw-root", default=None, help="raw json base to restamp every season from"
    )
    parser.add_argument(
        "--stamp-only",
        action="store_true",
        help="restamp season files without rebuilding the master (in-loop use)",
    )
    args = parser.parse_args(argv)

    base = Path(args.base)
    season_dir = base / "schedules" / "parquet"
    paths = sorted(season_dir.glob("wnba_stats_schedule_*.parquet"))
    if not paths:
        print(f"::error ::no season schedules under {season_dir}")
        return 1

    if args.built_dir is not None:
        if args.season is None:
            print("::error ::--built-dir requires --season <year>")
            return 1
        target = season_dir / f"wnba_stats_schedule_{args.season}.parquet"
        if not target.is_file():
            print(f"::warning ::no season schedule at {target}; nothing to restamp")
        else:
            stamped = stamp_from_built(
                pl.read_parquet(target), args.built_dir, args.season, base=base
            )
            stamped.write_parquet(target)
            print(f"restamped {target.name} from {args.built_dir}")
    elif args.raw_root is not None:
        endpoint_gids = raw_store_game_ids(args.raw_root)
        for path in paths:
            stamp_from_raw(
                pl.read_parquet(path), endpoint_gids, season=_season_of(path), base=base
            ).write_parquet(path)
        print(f"restamped {len(paths)} season file(s) from raw store {args.raw_root}")

    if args.stamp_only:
        return 0

    n = restamp_tree_flags(base, paths)
    print(f"in_pbp restamped from the v3 tree in {n} season file(s)")

    master = build_master(
        [pl.read_parquet(p) for p in sorted(season_dir.glob("wnba_stats_schedule_*.parquet"))]
    )
    manifest = games_in_data_repo(master)
    coverage = build_coverage(master)

    for frame, path in (
        (master, base / f"{LEAGUE}_schedule_master.parquet"),
        (manifest, base / f"{LEAGUE}_games_in_data_repo.parquet"),
        (coverage, base / f"{LEAGUE}_schedule_coverage.parquet"),
    ):
        frame.write_parquet(path)

    print(f"master:   {master.height} games across {len(paths)} seasons")
    print(f"manifest: {manifest.height} games in >=1 compilation")
    print(f"coverage: {coverage.height} rows")
    for flag in sorted(c for c in master.columns if c.startswith("in_")):
        print(f"  {flag}: {master[flag].sum()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
