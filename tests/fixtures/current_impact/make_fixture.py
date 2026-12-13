"""Rebuild this fixture from a wehoop-wnba-stats-raw checkout and this repo's possessions (README here).

    python tests/fixtures/current_impact/make_fixture.py RAW_JSON_DIR POSS_DIR

Rows are only filtered (the raw JSON keeps its own format and headers); nothing is edited.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import polars as pl

OUT = Path(__file__).parent
#: Season -> (first, last) game date kept: the end of 2013 (the filter's lead-in season), the end of 2014,
#: the first two weeks of 2015.
WINDOWS = {
    2013: ("2013-09-08", "2013-09-15"),
    2014: ("2014-08-10", "2014-08-17"),
    2015: ("2015-06-05", "2015-06-18"),
}
POSS_COLS = ["game_id", "offense_team_id", "defense_team_id", "points"] + [
    f"{s}_player_{i}" for s in ("off", "def") for i in range(1, 6)
]


def _filter(src: Path, dst: Path, keep) -> set:
    doc = json.loads(src.read_text(encoding="utf-8"))
    rs = doc["resultSets"][0]
    h = rs["headers"]
    rs["rowSet"] = [r for r in rs["rowSet"] if keep(dict(zip(h, r)))]
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(doc), encoding="utf-8", newline="\n")
    return {dict(zip(h, r)).get("PLAYER_ID") for r in rs["rowSet"]}


def main(raw: Path, poss_dir: Path) -> None:
    players: set = set()
    for s, (a, b) in WINDOWS.items():
        games: set = set()
        for v in ("regular-season", "regular-season_p"):
            src = raw / "leaguegamelog" / str(s) / f"{v}.json"
            keep = lambda r: a <= str(r["GAME_DATE"])[:10] <= b  # noqa: E731
            got = _filter(src, OUT / "raw" / "leaguegamelog" / str(s) / f"{v}.json", keep)
            players |= got - {None}
            doc = json.loads(
                (OUT / "raw" / "leaguegamelog" / str(s) / f"{v}.json").read_text(encoding="utf-8")
            )
            h = doc["resultSets"][0]["headers"]
            games |= {dict(zip(h, r))["GAME_ID"] for r in doc["resultSets"][0]["rowSet"]}
        p = pl.read_parquet(poss_dir / f"wnba_possessions_{s}.parquet").select(POSS_COLS)
        p = p.filter(pl.col("game_id").cast(pl.Utf8).is_in(sorted(games)))
        (OUT / "possessions").mkdir(exist_ok=True)
        p.write_parquet(
            OUT / "possessions" / f"wnba_possessions_{s}.parquet",
            compression="zstd",
            compression_level=19,
        )
    for s in (2014, 2015):  # the filter seasons read their own bio
        _filter(raw / "playerindex" / f"{s}.json", OUT / "raw" / "playerindex" / f"{s}.json",
                lambda r: r.get("PERSON_ID", r.get("PLAYER_ID")) in players)  # fmt: skip
        src = raw / "leaguedashplayerbiostats" / str(s) / "regular-season_totals.json"
        _filter(src, OUT / "raw" / "leaguedashplayerbiostats" / str(s) / "regular-season_totals.json",
                lambda r: r["PLAYER_ID"] in players)  # fmt: skip


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
