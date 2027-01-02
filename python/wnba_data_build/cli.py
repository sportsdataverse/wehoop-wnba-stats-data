"""``python -m wnba_data_build``: build released datasets from the raw store, optionally publish.

For each requested ``(dataset, season)`` this builds the frame, writes the three
release formats (parquet + rds + csv) under ``{out}/{release_tag}/``, and — only
when ``--publish`` is passed and ``--dry-run`` is not — uploads them to the
``wnba_stats_*`` GitHub release tags, creating any tag that does not exist yet.

Build dispatch
--------------
Most datasets go through :func:`~wnba_data_build.build.build` (the resultSets
path). Three v3-nested datasets need their dedicated builders instead, and the
CLI is where that routing lives:

* ``pbp`` -> :func:`~wnba_data_build.build.build_pbp` (rows under ``game.actions``)
* ``player_boxscores`` / ``team_boxscores`` -> :func:`~wnba_data_build.build.build_boxscores`
* ``shots`` -> :func:`~wnba_data_build.build.build_shots`, *derived* from that
  season's pbp frame — so pbp is built once per season and reused, never twice.
* ``rolling_windows`` -> :func:`~wnba_data_build.build.build_rolling_windows`,
  *derived* the same way, plus every earlier committed ``shots`` season under
  ``--base``, dated by the committed schedule master and this run's ``schedules``.
* ``metric_curves`` -> :func:`~wnba_data_build.build.build_metric_curves`, *derived*
  from that season's ``shots`` -- the frame this run just built when ``shots`` is in
  the run (the daily processor), else the committed
  ``{--base}/shots/parquet/shots_{season}.parquet`` (a standalone backfill).
* ``shot_quality`` / ``gravity`` -> :func:`~wnba_data_build.inside_the_game.build_inside_the_game`
  (flat ``{params, rows}`` payloads, one per season type).
* ``referee_assignments`` / ``injury_report`` -> their own modules (one raw file per date, joined to
  the schedule; ``injury_report`` takes its player ids from this run's boxscores and rosters).

Publish is controller-gated
---------------------------
The default (no flags) and ``--dry-run`` both stop after writing locally under
``--out``: nothing is uploaded. ``--dry-run`` wins if both it and ``--publish``
are passed.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import polars as pl

from . import build as _build
from .datasets import (
    BY_KEY,
    DATASETS,
    INSIDE_THE_GAME,
    NIGHTLY_ONLY,
    RELEASE_NOTES,
    Dataset,
)
from .injury_report import build_injury_report
from .inside_the_game import build_inside_the_game
from .io import write_release_formats
from .manifest import check_tags
from .publish import upload_artifacts
from .referee_assignments import build_referee_assignments
from .v3_cutover import EXIT_MANIFEST_DRIFT

_REPO = "sportsdataverse/sportsdataverse-data"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="wnba_data_build")
    ap.add_argument(
        "--seasons",
        type=int,
        nargs="+",
        required=True,
        help="season calendar years to build, e.g. 2024 (WNBA seasons are single years)",
    )
    ap.add_argument(
        "--datasets",
        nargs="+",
        default=None,
        metavar="KEY",
        help=f"subset of dataset keys to build (default: all but team_strength). Choices: {', '.join(BY_KEY)}",
    )
    ap.add_argument(
        "--root",
        default="wnba_stats/json",
        help="raw-store json base (the dir holding {endpoint}/{season}/), local path or a "
        "raw.githubusercontent URL; default matches sdv-py's read-through store",
    )
    ap.add_argument("--out", default="build_out", help="artifact output directory")
    ap.add_argument(
        "--base",
        default="wnba_stats",
        help="committed tree (the dir holding shots/parquet/) that metric_curves reads the "
        "season's shots from when shots is not built in the same run; default = this "
        "repo's tree relative to the cwd the drivers cd into",
    )
    ap.add_argument("--repo", default=_REPO, help="release repo for --publish")
    ap.add_argument(
        "--publish",
        action="store_true",
        help="upload built artifacts to their release tags (creating missing tags)",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="plan the publish without uploading; wins over --publish if both are set",
    )
    return ap


def _resolve_datasets(keys: Optional[list[str]]) -> list[Dataset]:
    """Datasets to build, in registry order (None: all but ``NIGHTLY_ONLY``). Raises on an unknown key."""
    if keys is None:
        return [d for d in DATASETS if d.key not in NIGHTLY_ONLY]
    unknown = [k for k in keys if k not in BY_KEY]
    if unknown:
        raise SystemExit(f"unknown dataset key(s): {', '.join(unknown)}")
    order = {d.key: i for i, d in enumerate(DATASETS)}
    return sorted((BY_KEY[k] for k in dict.fromkeys(keys)), key=lambda d: order[d.key])


def build_dataset(
    root: str | Path,
    dataset: Dataset,
    season: int,
    *,
    _pbp: Optional[pl.DataFrame] = None,
    _shots: Optional[pl.DataFrame] = None,
    _schedule: Optional[pl.DataFrame] = None,
    _box: Optional[pl.DataFrame] = None,
    _rosters: Optional[pl.DataFrame] = None,
    base: str | Path = "wnba_stats",
) -> pl.DataFrame:
    """Build one dataset for one season, routing v3-nested datasets to their builders.

    ``_pbp`` lets the caller pass an already-built play-by-play frame so ``shots``
    (derived from pbp) and ``pbp`` itself share one bind per season; ``_shots`` does
    the same for ``rolling_windows`` and ``metric_curves`` (derived from shots), which
    otherwise read the committed tree under ``base``, and ``_schedule`` hands
    ``rolling_windows`` this run's ``schedules`` frame to date games the committed
    master does not hold yet (``referee_assignments`` and ``injury_report`` too). ``_box`` and
    ``_rosters`` are this run's ``player_boxscores`` and ``rosters``, for ``injury_report``.
    """
    if dataset.key == "pbp":
        return _pbp if _pbp is not None else _build.build_pbp(root, season)
    if dataset.key == "shots":
        pbp = _pbp if _pbp is not None else _build.build_pbp(root, season)
        return _build.build_shots(pbp)
    if dataset.key == "rolling_windows":
        return _build.build_rolling_windows(base, season, _shots, _schedule)
    if dataset.key == "team_strength":
        return _build.build_team_strength(base, season)
    if dataset.key == "metric_curves":
        shots = _shots if _shots is not None else _build.committed_shots(base, season)
        return _build.build_metric_curves(shots)
    if dataset.key == "player_boxscores":
        return _build.build_boxscores(root, season, team_level=False)
    if dataset.key == "team_boxscores":
        return _build.build_boxscores(root, season, team_level=True)
    if dataset.key in INSIDE_THE_GAME:
        return build_inside_the_game(root, dataset, season)
    if dataset.key == "referee_assignments":
        return build_referee_assignments(root, season, base, _schedule)
    if dataset.key == "injury_report":
        return build_injury_report(root, season, base, _box, _rosters, _schedule)
    return _build.build(root, dataset, season)


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root)
    out = Path(args.out)
    seasons = sorted(set(args.seasons))
    datasets = _resolve_datasets(args.datasets)
    stamp = datetime.now(timezone.utc)

    # pbp and shots share one bind per season; build it lazily, once, when needed.
    want_keys = {d.key for d in datasets}
    built_tags: set[str] = set()

    for season in seasons:
        pbp: Optional[pl.DataFrame] = None
        if {"pbp", "shots"} & want_keys:
            pbp = _build.build_pbp(root, season)
        # rolling_windows / metric_curves derive from THIS run's shots and schedule
        # (registry order builds both first), never from yesterday's committed files
        # when they are in the run.
        shots: Optional[pl.DataFrame] = None
        schedule: Optional[pl.DataFrame] = None
        box: Optional[pl.DataFrame] = None
        rosters: Optional[pl.DataFrame] = None
        for dataset in datasets:
            if dataset.first_season is not None and season < dataset.first_season:
                print(
                    f"skip {dataset.key} {season}: before first_season "
                    f"{dataset.first_season} (upstream coverage starts there)"
                )
                continue
            df = build_dataset(
                root,
                dataset,
                season,
                _pbp=pbp,
                _shots=shots,
                _schedule=schedule,
                _box=box,
                _rosters=rosters,
                base=args.base,
            )
            if dataset.key == "shots":
                shots = df
            if dataset.key == "schedules":
                schedule = df
            if dataset.key == "player_boxscores":
                box = df
            if dataset.key == "rosters":
                rosters = df
            if df.is_empty():
                print(f"skip {dataset.key} {season}: no rows")
                continue
            if not dataset.published:
                # Nothing under --out, so no upload and no tree copy either.
                print(
                    f"built {dataset.key} {season}: {df.height} rows, not written "
                    f"({dataset.release_tag} carries the v3 pipeline's files)"
                )
                continue
            paths = write_release_formats(
                df,
                out / dataset.release_tag,
                f"{dataset.stem}_{season}",
                wehoop_type=dataset.wehoop_type,
                timestamp=stamp,
            )
            built_tags.add(dataset.release_tag)
            print(f"built {dataset.key} {season}: {df.height} rows -> {paths['parquet'].name}")

    failed_tags: list[str] = []
    if args.publish or args.dry_run:
        for tag in sorted(built_tags):
            result = upload_artifacts(
                out / tag,
                tag,
                args.repo,
                seasons=seasons,
                notes=RELEASE_NOTES.get(tag),
                dry_run=args.dry_run,
            )
            print(f"publish {tag}: {result}")
            # Best-effort per file: a failed upload must fail the run, or the tree copy that
            # follows a 0 exit shows a season the release does not have.
            if result.get("failed"):
                failed_tags.append(tag)
                print(f"ERROR: {tag} is INCOMPLETE: {result['failed']}", file=sys.stderr)
        # Uploading season assets does NOT refresh `<tag>_in_data_repo.csv`, which
        # wehoop's load_*_manifest() reads to discover published seasons. That is
        # how seven tags ended up serving full history behind a one-row manifest.
        # Publishing stays upload-only; this makes the resulting drift loud.
        # A NEW tag trips this by design on its first --publish (assets, no manifest
        # yet): the exit 4 makes the daily processor `continue` past the tree sync,
        # skipping that whole season's commit, so run
        # `manifest build --tags <tag> --publish` right after a first publish.
        if args.publish and not args.dry_run:
            if problems := check_tags(sorted(built_tags), args.repo):
                for msg in problems:
                    print(f"MANIFEST DRIFT: {msg}", file=sys.stderr)
                print(
                    "assets uploaded, but the manifest is now stale. Refresh it with: "
                    "python -m wnba_data_build.manifest build --tags "
                    f"{' '.join(sorted(built_tags))} --publish",
                    file=sys.stderr,
                )
                # A failed upload outranks a stale manifest: the nightly copies the tree on drift.
                return 1 if failed_tags else EXIT_MANIFEST_DRIFT
    else:
        print("no --publish/--dry-run: artifacts written locally, nothing uploaded")
    return 1 if failed_tags else 0
