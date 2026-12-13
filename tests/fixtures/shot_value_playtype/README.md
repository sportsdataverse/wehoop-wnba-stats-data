# WNBA shot value / playtype impact fixture

Real WNBA data for `tests/test_shot_value_playtype.py`. Nothing is synthetic or edited: columns are only
dropped (zstd 19).

| Path | What |
|---|---|
| `shots/shots_2008.parquet` | This repo's `wnba_stats/shots/parquet/shots_2008.parquet` at `0c4c673` (33,620 field goals, regular season and playoffs; 31,006 regular season). The pre-2011 season: about a fifth of its shots sit at `(0, 0)`, unlocated. |
| `shots/shots_2024.parquet` | This repo's `wnba_stats/shots/parquet/shots_2024.parquet` at `8b38471` (35,770 field goals; 32,760 regular season). |
| `matchups/leagueseasonmatchups_regular-season_totals_2023.parquet` | This repo's `wnba_stats/matchups/parquet/` file of that name at `8b38471` (13,155 rows). |
| `shotchartleaguewide/{2008,2024}.json` | wehoop-wnba-stats-raw `wnba_stats/json/shotchartleaguewide/{season}.json` at `ae6039eb5`, verbatim: stats.wnba.com's zone cell counts for the season (all games), the check on `zone_triple`. |

Columns and dtypes:

- shots: `game_id` (String), `team_id` (Int64), `team_tricode` (String), `person_id` (Int64),
  `shot_value` (Int64), `shot_result` (String, `Made` / `Missed`), `x_legacy` / `y_legacy` (Int64, tenths of
  a foot from the hoop).
- matchups: `off_player_id` / `def_player_id` (Int64), `def_player_name` (String), `partial_poss` /
  `player_pts` (Float64).

Known gaps: the shots carry surnames only; neither season has an unattributed play (`team_id` / `person_id`
0; other seasons have about one), so the build's filter for them is tested on a synthetic row. The shot files
hold more field goals than the feed's table (2008: 33,620 vs 33,616; 2024: 35,770 vs 35,769). 2024 has 7
shots at `(0, 0)`, real at-rim spots (the unlocated rule stops after 2010). Matchups start in 2023.

Rebuild from the repo root:

```python
from pathlib import Path

import polars as pl

FX = Path("tests/fixtures/shot_value_playtype")
SHOT_COLS = ["game_id", "team_id", "team_tricode", "person_id", "shot_value", "shot_result", "x_legacy", "y_legacy"]
for season in (2008, 2024):
    pl.read_parquet(f"wnba_stats/shots/parquet/shots_{season}.parquet").select(SHOT_COLS).write_parquet(
        FX / "shots" / f"shots_{season}.parquet", compression="zstd", compression_level=19
    )
m = Path("wnba_stats/matchups/parquet/leagueseasonmatchups_regular-season_totals_2023.parquet")
pl.read_parquet(m).select(
    "off_player_id", "def_player_id", "def_player_name", "partial_poss", "player_pts"
).write_parquet(FX / "matchups" / m.name, compression="zstd", compression_level=19)
```

The JSON files are copied as they are.
