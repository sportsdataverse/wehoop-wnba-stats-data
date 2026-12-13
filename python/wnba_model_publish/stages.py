"""Shared driver for the by-hand offline stages 10 (``shot-value``) and 11 (``playtype-impact``).

Twin of hoopR-nba-stats-data's ``nba_model_publish/value_stages.py`` ``build_stage`` (change both together):

* the newest requested season with no input is skipped with a message until its due date
  (:func:`due_date`), and raises after it; an earlier season with no input raises. An input that
  scores to 0 rows is not "no input": it meets the row floor below;
* every season has a row floor; a season under it raises. Under ``--allow-partial`` (an
  in-season run) the newest season's floor is waived until its due date, then scales with the
  regular-season games played so far;
* a null or non-finite float, or a null string (``player_name``, ``team_tricode``), in any
  output table raises in every season (stage level checks
  raise inside the stage's own builder);
* each build writes a model card ``{dataset}_card.json``: one row per season (rows, partial,
  games, the stage's numbers, input fingerprints, sdv-py version, build time) plus the caveats.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from importlib.metadata import distribution
from pathlib import Path
from typing import Any, Callable, Optional

import polars as pl
from sportsdataverse._rds import write_rds
from wnba_data_build.io import RDS_CLASS

REPO = Path(__file__).resolve().parents[2]
SCHEDULE = REPO / "wnba_stats" / "wnba_stats_schedule_master.parquet"
#: Regular-season game ids (league 10, season type 2).
RS_PREFIX = "102"


def _today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def due_date(season: int) -> dt.date:
    """Regular-season games exist by July 1 of the season.

    Every opener 1997-2026 was by June 21 (schedule master, 2026-12-13) except 2020's bubble (July 25).
    """
    return dt.date(season, 7, 1)


def season_over(season: int) -> dt.date:
    """After this date a season is complete (the Finals end by mid-October)."""
    return dt.date(season, 10, 31)


def regular_games(season: int, schedule: Path = SCHEDULE) -> Optional[int]:
    """Regular-season games the committed schedule master lists for *season* (``None``: no schedule)."""
    if not Path(schedule).exists():
        return None
    return (
        pl.scan_parquet(schedule)
        .filter(
            pl.col("season").cast(pl.Utf8) == str(season),
            pl.col("game_id").str.starts_with(RS_PREFIX),
        )
        .select(pl.len())
        .collect()
        .item()
    )


def sdv_py_pin() -> dict[str, Optional[str]]:
    """The installed sportsdataverse version and, for a git install, its commit."""
    dist = distribution("sportsdataverse")
    url = json.loads(dist.read_text("direct_url.json") or "{}")
    return {
        "sdv_py_version": dist.version,
        "sdv_py_commit": url.get("vcs_info", {}).get("commit_id"),
    }


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def same_id_dtype(*frames: pl.DataFrame, key: str) -> None:
    """Raise unless *key* has one dtype across *frames* (one dtype per id at a join)."""
    dtypes = {f.schema[key] for f in frames}
    if len(dtypes) != 1:
        raise TypeError(f"join key {key} has mixed dtypes {dtypes}")


def write_table(frame: pl.DataFrame, path: Path) -> None:
    """``path`` (parquet) plus its ``.csv`` and ``.rds`` siblings."""
    frame.write_parquet(path)
    frame.write_csv(path.with_suffix(".csv"))
    write_rds(frame, path.with_suffix(".rds"), cls=list(RDS_CLASS))


def check_values(stem: str, frame: pl.DataFrame) -> None:
    """Raise if a float column of *frame* holds a null, NaN or infinity, or a string column a null."""
    checks = [
        (pl.col(c).is_null() | ~pl.col(c).is_finite()).sum().alias(c)
        for c, t in frame.schema.items()
        if t.is_float()
    ] + [pl.col(c).is_null().sum().alias(c) for c, t in frame.schema.items() if t == pl.Utf8]
    if not checks:
        return
    bad = {c: n for c, n in frame.select(checks).row(0, named=True).items() if n}
    if bad:
        raise ValueError(f"{stem}: null or non-finite values {bad}; not written")


def floor_for(floor: int, season: int, games: Optional[int], partial: bool) -> int:
    """The row floor, scaled by games played over the prior season's for a partial season.

    ponytail: the prior season's game count stands in for this season's full schedule (the schedule
    master lists played games only); a season that grows (2025: 44 games a team) gets a stricter floor.
    """
    if not partial or not games:
        return floor
    ref = regular_games(season - 1) or games
    return math.ceil(floor * min(1.0, games / ref))


BuildSeason = Callable[[int], Optional[tuple[dict[str, pl.DataFrame], dict[str, Any]]]]


def build_stage(
    stage: str,
    seasons: list[int],
    out_dir: Path,
    build_season: BuildSeason,
    *,
    floor_table: str,
    floor: int,
    allow_partial: bool = False,
) -> list[dict]:
    """Build and write every season; returns one card row per season written.

    ``build_season(s)`` returns ``None`` (no input) or ``(tables, meta)``: ``tables`` maps a file
    stem (``..._{s}``) to its frame, ``meta`` carries ``games`` plus the stage's card numbers.
    ``floor_table`` is the stem prefix whose row count the floor applies to.
    """
    newest = max(seasons)
    out_dir = Path(out_dir)
    built = []
    for s in sorted(seasons):
        res = build_season(s)
        if (
            res is None or not res[0]
        ):  # no input (or no tables): not the same as an input scoring 0 rows
            if s != newest:
                raise ValueError(
                    f"{stage}: season {s} has no input, but a later season was requested"
                )
            if _today() > due_date(s):
                raise ValueError(
                    f"{stage}: season {s} has no input on {_today()}, past its due date {due_date(s)}"
                )
            print(f"{stage}: season={s} has no input yet; not written", flush=True)
            continue
        tables, meta = res
        for stem, frame in tables.items():
            check_values(stem, frame)
        rows = {stem.rsplit("_", 1)[0]: f.height for stem, f in tables.items()}
        games = meta.get("games")
        partial = allow_partial and s == newest and _today() <= season_over(s)
        early = partial and _today() <= due_date(s)
        need = floor_for(floor, s, games, partial)
        if rows[floor_table] < need:
            if not early:
                raise ValueError(
                    f"{stage}: season {s}: {floor_table} has {rows[floor_table]} rows, under its "
                    f"floor {need}; not written"
                )
            print(
                f"{stage}: season={s} under its floor {need}; waived before {due_date(s)}",
                flush=True,
            )
            if any(f.height == 0 for f in tables.values()):
                continue  # waived, but a season with an empty table is not written at all
        out_dir.mkdir(parents=True, exist_ok=True)
        for stem, frame in tables.items():
            write_table(frame, out_dir / f"{stem}.parquet")
        built.append(
            {
                "season": s,
                "rows": rows,
                "floor": need,
                "partial": partial,
                **meta,
                **sdv_py_pin(),
                "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
        )
    return built


def write_card(dataset: str, out_dir: Path, built: list[dict], spec: dict[str, Any]) -> Path:
    """Write ``{dataset}_card.json`` in *out_dir*: *spec* (model, inputs, caveats, ...) plus the seasons."""
    path = Path(out_dir) / f"{dataset}_card.json"
    card = {
        "dataset": dataset,
        "producer": "wehoop-wnba-stats-data/python/wnba_model_publish",
        **spec,
    }
    card["seasons"] = built
    path.write_text(json.dumps(card, indent=2, default=str), encoding="utf-8")
    return path


def merge_card(path: Path, base: Optional[dict]) -> None:
    """Keep the release card's other seasons: a one-season run must not drop the history."""
    card = json.loads(path.read_text(encoding="utf-8"))
    rows = {int(r["season"]): r for r in (base or {}).get("seasons", [])}
    rows.update({int(r["season"]): r for r in card["seasons"]})
    card["seasons"] = [rows[s] for s in sorted(rows)]
    path.write_text(json.dumps(card, indent=2, default=str), encoding="utf-8")
