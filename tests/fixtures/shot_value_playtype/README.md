# WNBA shot value / playtype impact fixture

Real WNBA data for `tests/test_shot_value_playtype.py`. Nothing is synthetic or edited: columns are only
dropped (zstd 19).

| Path | What |
|---|---|
| `shots/shots_2024.parquet` | This repo's `wnba_stats/shots/parquet/shots_2024.parquet` at `8b38471` (35,770 field goals, regular season and playoffs). Cols: `game_id, team_id, team_tricode, person_id, shot_value, shot_result, x_legacy, y_legacy`. |
| `matchups/leagueseasonmatchups_regular-season_totals_2023.parquet` | This repo's `wnba_stats/matchups/parquet/` file of that name at `8b38471` (13,155 rows). Cols: `off_player_id, def_player_id, def_player_name, partial_poss, player_pts`. |
| `shotchartleaguewide/2024.json` | wehoop-wnba-stats-raw `wnba_stats/json/shotchartleaguewide/2024.json` at `ae6039eb5`, verbatim: stats.wnba.com's zone cell counts for the season (all games), the check on `zone_triple`. |

Rebuild:

```python
import polars as pl
pl.read_parquet("wnba_stats/shots/parquet/shots_2024.parquet").select(
    "game_id", "team_id", "team_tricode", "person_id", "shot_value", "shot_result", "x_legacy", "y_legacy"
).write_parquet(FX / "shots/shots_2024.parquet", compression="zstd", compression_level=19)
pl.read_parquet(M := "wnba_stats/matchups/parquet/leagueseasonmatchups_regular-season_totals_2023.parquet").select(
    "off_player_id", "def_player_id", "def_player_name", "partial_poss", "player_pts"
).write_parquet(FX / "matchups" / Path(M).name, compression="zstd", compression_level=19)
```
