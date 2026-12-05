"""Schedule master + the single ``games_in_data_repo`` manifest (spec D34/D36).

Two artifacts, one pass, derived from the same in-memory frame so they cannot
drift:

``wnba_stats/wnba_stats_schedule_master.parquet``
    Every game the schedule knows about — the denominator, including games
    with nothing built.

``wnba_stats/wnba_stats_games_in_data_repo.parquet``
    Only games present in at least one compilation — the numerator, and what
    consumers join against.

The committed per-season schedule files (``wnba_stats/schedules/parquet``) are
the ORIGIN of every ``in_*`` flag; this module unions and normalizes but never
invents a flag. The flag SET is derived from the ``DATASETS`` registry
(``level == "game"``), never hand-listed, so a dataset added to the registry
gets its flag with no wiring here.

WNBA divergences from the NBA twin: the yearly schedule files are
``leaguegamelog`` frames of mixed grain — two TEAM rows per game plus the
player game-log rows (``measure_type == "p"``) — so :func:`game_level` keeps
the team rows and pivots them to one row per game before the union; and
seasons are BARE CALENDAR YEARS ("2023" from ``season_id`` 22023), never the
NBA span form ("2023-24").

Game ids are pinned ``Utf8``: WNBA ids carry the "10" league prefix
("1022300001"); an int-typed source is restored via ``zfill(10)`` rather than
a lossy str cast, and never through float.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import polars as pl

from wnba_data_build.datasets import DATASETS, Dataset

#: Game-level datasets that roll up into a season release and so get a flag.
GAME_LEVEL: tuple[Dataset, ...] = tuple(d for d in DATASETS if d.level == "game")

#: Per-game raw files: "10" league prefix + 8 digits.
_GAME_FILE_RE = re.compile(r"^(10\d{8})\.json$")

#: The yearly schedule files use the builder's snake_case leaguegamelog columns.
_YEARLY_GID = "game_id"


def flag_columns() -> tuple[str, ...]:
    """The ``in_*`` column set, derived from the registry."""
    return tuple(f"in_{d.key}" for d in GAME_LEVEL)


def _utf8_game_id(expr: pl.Expr, dtype: pl.DataType) -> pl.Expr:
    if dtype == pl.Utf8:
        return expr
    # An int-origin id is restored to the canonical 10-char form via zfill.
    # Never cast through float.
    return expr.cast(pl.Int64).cast(pl.Utf8).str.zfill(10)


def _ensure_flags(schedule: pl.DataFrame) -> pl.DataFrame:
    """Every registry flag exists (Boolean): absence must be representable."""
    missing = [pl.lit(False).alias(c) for c in flag_columns() if c not in schedule.columns]
    out = schedule.with_columns(missing) if missing else schedule
    return out.with_columns([pl.col(c).cast(pl.Boolean) for c in flag_columns()])


#: Flags read from a committed tree file rather than this run's build output:
#: ``key -> (tree dir, file stem)`` under ``base``, as in the NBA twin's
#: ``FLAG_SOURCES``. ``pbp`` is not written by the build CLI
#: (``published=False``); its published file is the v3 pipeline's
#: ``wnba_play_by_play_{season}``, which the nightly season refresh copies into
#: ``pbp/parquet/``.
TREE_FLAG_SOURCES: dict[str, tuple[str, str]] = {"pbp": ("pbp", "wnba_play_by_play")}


def _flag_path(
    dataset: Dataset, built_dir: str | Path, season: int, base: str | Path | None
) -> Path | None:
    if dataset.key in TREE_FLAG_SOURCES:
        if base is None:
            return None
        tree_dir, stem = TREE_FLAG_SOURCES[dataset.key]
        return Path(base) / tree_dir / "parquet" / f"{stem}_{season}.parquet"
    return Path(built_dir) / dataset.release_tag / f"{dataset.stem}_{season}.parquet"


def _file_game_ids(path: Path) -> list[str]:
    built = pl.read_parquet(path, columns=["game_id"])
    return (
        built.select(_utf8_game_id(pl.col("game_id"), built.schema["game_id"]))["game_id"]
        .unique()
        .to_list()
    )


def stamp_tree_flags(schedule: pl.DataFrame, season: int, base: str | Path) -> pl.DataFrame:
    """Restamp the :data:`TREE_FLAG_SOURCES` flags (``in_pbp``) from the committed tree.

    A game's flag is true only when it is in the season's published tree file
    (``{base}/pbp/parquet/wnba_play_by_play_{season}.parquet``), and false for every
    game when there is no such file: the flag says what the release carries, not
    what was captured or compiled. Idempotent, so any later run repairs a flag a
    run before the tree file landed left false.
    """
    out = schedule
    for dataset in GAME_LEVEL:
        if dataset.key not in TREE_FLAG_SOURCES:
            continue
        path = _flag_path(dataset, "", season, base)
        gids = _file_game_ids(path) if path is not None and path.is_file() else []
        out = out.with_columns(
            _utf8_game_id(pl.col(_YEARLY_GID), out.schema[_YEARLY_GID])
            .is_in(gids)
            .alias(f"in_{dataset.key}")
        )
    return _ensure_flags(out)


def stamp_from_built(
    schedule: pl.DataFrame,
    built_dir: str | Path,
    season: int,
    base: str | Path | None = None,
) -> pl.DataFrame:
    """Restamp ``in_*`` from this run's built season artifacts (the exact truth).

    ``built_dir`` follows the build CLI's output contract:
    ``{out}/{release_tag}/{stem}_{season}.parquet``. A dataset this run wrote no
    file for keeps the flag the season file carries (the build writes each dataset
    it compiled, so a missing file is a dataset it did not run). The datasets in
    :data:`TREE_FLAG_SOURCES` are never read from ``built_dir``: with ``base`` they
    come from the committed tree (:func:`stamp_tree_flags`, false when the tree has
    no file for the season); without it they keep their current value.
    """
    out = schedule
    for dataset in GAME_LEVEL:
        if dataset.key in TREE_FLAG_SOURCES:
            continue
        path = _flag_path(dataset, built_dir, season, base)
        if path is None or not path.is_file():
            continue
        out = out.with_columns(
            _utf8_game_id(pl.col(_YEARLY_GID), out.schema[_YEARLY_GID])
            .is_in(_file_game_ids(path))
            .alias(f"in_{dataset.key}")
        )
    if base is not None:
        out = stamp_tree_flags(out, season, base)
    return _ensure_flags(out)


def raw_store_game_ids(raw_root: str | Path) -> dict[str, set[str]]:
    """Game-id sets per source endpoint of the game-level datasets, one scandir sweep."""
    sets: dict[str, set[str]] = {}
    for endpoint in {d.endpoint for d in GAME_LEVEL if d.endpoint}:
        gids: set[str] = set()
        base = Path(raw_root) / endpoint
        if base.is_dir():
            with os.scandir(base) as seasons:
                season_dirs = [e.path for e in seasons if e.is_dir()]
            for season_dir in season_dirs:
                with os.scandir(season_dir) as files:
                    for file in files:
                        match = _GAME_FILE_RE.match(file.name)
                        if match is not None:
                            gids.add(match.group(1))
        sets[endpoint] = gids
    return sets


def stamp_from_raw(
    schedule: pl.DataFrame,
    endpoint_gids: dict[str, set[str]],
    *,
    season: int | None = None,
    base: str | Path | None = None,
) -> pl.DataFrame:
    """Restamp ``in_*`` from raw-store presence of each dataset's source endpoint.

    ponytail: the reshaper is a pure function of the raw store, so raw presence
    is a faithful proxy for compilation membership — except that a captured
    ``boxscoresummaryv2`` can carry an empty result set. ``stamp_from_built``
    (exact, from the run's artifacts) wins whenever a build just happened.

    Raw presence is no proxy for the :data:`TREE_FLAG_SOURCES` flags: a captured
    game can be one the v3 build dropped, or in a season whose cutover was
    refused. With ``season`` and ``base`` they come from the committed tree
    (:func:`stamp_tree_flags`); without them they keep their current value.
    """
    out = schedule
    for dataset in GAME_LEVEL:
        if dataset.key in TREE_FLAG_SOURCES:
            continue
        gids = endpoint_gids.get(dataset.endpoint or "", set())
        out = out.with_columns(
            _utf8_game_id(pl.col(_YEARLY_GID), out.schema[_YEARLY_GID])
            .is_in(sorted(gids))
            .alias(f"in_{dataset.key}")
        )
    if season is not None and base is not None:
        out = stamp_tree_flags(out, season, base)
    return _ensure_flags(out)


def game_level(yearly: pl.DataFrame) -> pl.DataFrame:
    """Pivot a yearly schedule's TEAM rows (two per game) to one row per game.

    The builder's yearly frame mixes grains: team game-log rows plus player
    game-log rows (``player_id`` set, ``measure_type == "p"``); only the team
    rows describe the schedule. Season and season_type_id come from
    ``season_id`` (leading digit = type, remainder = calendar year) — the rows
    are the truth, not the file label. ``in_*`` flags are stamped per game id,
    so ``any()`` across a game's rows is exact.
    """
    flags = [c for c in yearly.columns if c.startswith("in_")]
    if "player_id" in yearly.columns:
        yearly = yearly.filter(pl.col("player_id").is_null())
    base = yearly.with_columns(
        _utf8_game_id(pl.col(_YEARLY_GID), yearly.schema[_YEARLY_GID]).alias("game_id"),
        pl.col("season_id").str.slice(1).cast(pl.Int64).cast(pl.Utf8).alias("season"),
        pl.col("season_id").str.slice(0, 1).alias("season_type_id"),
        pl.col("game_date").str.to_date("%Y-%m-%d", strict=False).alias("game_date"),
    )
    out = base.group_by("game_id", maintain_order=True).agg(
        pl.col("season").first(),
        pl.col("season_type_id").first(),
        pl.col("game_date").first(),
        *[pl.col(c).any() for c in flags],
    )
    for side, mask in (
        ("home", pl.col("matchup").str.contains(" vs")),
        ("away", pl.col("matchup").str.contains("@")),
    ):
        team = base.filter(mask).select(
            "game_id",
            pl.col("team_id").cast(pl.Int64).alias(f"{side}_team_id"),
            pl.col("team_abbreviation").alias(f"{side}_team_abbreviation"),
            pl.col("team_name").alias(f"{side}_team_name"),
            pl.col("pts").cast(pl.Int64, strict=False).alias(f"{side}_team_score"),
        )
        out = out.join(team, on="game_id", how="left")
    return out


def build_master(season_frames: list[pl.DataFrame]) -> pl.DataFrame:
    """Pivot + union season schedules into one frame with a pinned column order.

    Each yearly frame goes through :func:`game_level` first; ragged seasons
    reconcile via ``diagonal_relaxed``; every registry flag is materialized
    (False, not absent) so the master schema is stable.

    Raises:
        ValueError: If no frames are given.
    """
    if not season_frames:
        raise ValueError("build_master() requires at least one season frame")
    master = pl.concat(
        [_ensure_flags(game_level(f)) for f in season_frames], how="diagonal_relaxed"
    )
    master = master.select(sorted(master.columns))
    keys = [k for k in ("season", "game_id") if k in master.columns]
    return master.sort(keys) if keys else master


def games_in_data_repo(master: pl.DataFrame) -> pl.DataFrame:
    """Only games present in at least one compilation."""
    flags = [c for c in master.columns if c.startswith("in_")]
    if not flags:
        return master.head(0)
    return master.filter(pl.any_horizontal([pl.col(c) == True for c in flags]))


def build_coverage(master: pl.DataFrame) -> pl.DataFrame:
    """One row per (season, season_type_id) with per-dataset build coverage."""
    flags = sorted(c for c in master.columns if c.startswith("in_"))
    keys = [k for k in ("season", "season_type", "season_type_id") if k in master.columns][:2]
    if not keys:
        raise ValueError("master frame has neither season nor a season_type column")
    aggs: list[pl.Expr] = [pl.len().alias("n_games")]
    if "game_date" in master.columns:
        aggs += [
            pl.col("game_date").min().alias("first_date"),
            pl.col("game_date").max().alias("last_date"),
        ]
    aggs += [pl.col(f).mean().alias(f"pct_{f}") for f in flags]
    return master.group_by(keys, maintain_order=True).agg(aggs).sort(keys)
