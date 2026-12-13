"""Per-season agreement of ``shot_value.zone_triple`` with stats.wnba.com's own zone cell counts.

For each season: the share of field goals (every game) that land in a different
``shot_zone_basic / _area / _range`` cell than the feed's ``shotchartleaguewide`` table counts. The feed files
an unlocated two in its restricted-area cell, so the Unlocated 2PT cell is moved there before comparing;
unlocated threes (a few a season) stay in their own cell and count as misplaced. This produces the ranges the
``wnba_shot_value`` model card and REGISTRY quote.

    uv run python scripts/check_shot_zones.py --raw-store-dir ../wehoop-wnba-stats-raw/wnba_stats/json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import polars as pl

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))

from wnba_model_publish import shot_value as S  # noqa: E402

RA_CELL = ("Restricted Area", "Center(C)", "Less Than 8 ft.")


def misplaced_share(season: int, raw_store_dir: Path, shots_dir: Path) -> float:
    rs = json.loads(
        (raw_store_dir / "shotchartleaguewide" / f"{season}.json").read_text(encoding="utf-8")
    )
    rs = rs["resultSets"][0]
    feed = pl.DataFrame(rs["rowSet"], schema=rs["headers"], orient="row").select(
        pl.col("SHOT_ZONE_BASIC").alias("shot_zone_basic"),
        pl.col("SHOT_ZONE_AREA").alias("shot_zone_area"),
        pl.col("SHOT_ZONE_RANGE").alias("shot_zone_range"),
        pl.col("FGA").alias("feed"),
    )
    shots = pl.read_parquet(shots_dir / f"shots_{season}.parquet").filter(
        pl.col("shot_value").is_in([2, 3])
    )
    z = S.zone_triple(shots, season)
    two = (pl.col("shot_zone_basic") == S.UNLOCATED) & (pl.col("shot_value") == 2)
    z = z.with_columns(
        pl.when(two).then(pl.lit(v)).otherwise(pl.col(k)).alias(k)
        for k, v in zip(S.ZONE_KEYS, RA_CELL)
    )
    j = feed.join(
        z.group_by(S.ZONE_KEYS).agg(pl.len().alias("ours")),
        on=S.ZONE_KEYS,
        how="full",
        coalesce=True,
    ).fill_null(0)
    return (j["ours"] - j["feed"]).abs().sum() / 2 / shots.height


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--raw-store-dir", required=True, type=Path, help="wehoop-wnba-stats-raw wnba_stats/json"
    )
    ap.add_argument("--shots-dir", type=Path, default=S.SHOTS_DIR)
    ap.add_argument("--seasons", default="1997:2026")
    args = ap.parse_args()
    lo, _, hi = args.seasons.partition(":")
    for season in range(int(lo), int(hi or lo) + 1):
        print(f"{season} {misplaced_share(season, args.raw_store_dir, args.shots_dir):.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
