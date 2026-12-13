"""Per-season agreement of ``shot_value.zone_triple`` with stats.wnba.com's own zone cell counts.

For each season: the share of field goals (every game) that land in a different
``shot_zone_basic / _area / _range`` cell than the feed's ``shotchartleaguewide`` table counts
(``shot_value.zone_cells`` / ``misplaced_share``, which the tests gate on two fixture seasons). This produces
the ranges the ``wnba_shot_value`` model card and REGISTRY quote.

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
        feed = json.loads(
            (args.raw_store_dir / "shotchartleaguewide" / f"{season}.json").read_text(
                encoding="utf-8"
            )
        )
        shots = pl.read_parquet(args.shots_dir / f"shots_{season}.parquet")
        print(f"{season} {S.misplaced_share(S.zone_cells(shots, feed, season)):.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
