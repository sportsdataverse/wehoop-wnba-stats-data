# `shot_quality`

WNBA Stats Shot Quality Leaders from wehoop data repository — `shotqualityleaders` (season-level).

From stats.wnba.com `shotqualityleaders` (LeagueID 10), the WNBA twin of nba.com's Inside the Game shot difficulty page. One row per qualified shooter per season type: average shot quality (all, made, missed; 2PT and 3PT), FG% above expected, defender distance, hand height and pressure, with the league rank of each. `season_type` is `regular-season` or `playoffs`. The endpoint filters to qualified players server-side and no parameter lifts it (the 2025 regular-season rows bottom out at FGA 207; the playoff bar is lower), so a player missing here was below the bar, not untracked. Ids are stats.wnba.com ids (`player_id` / `team_id` Int64). Span 2025-present; earlier seasons answer HTTP 500. Columns and slugs match hoopR-nba-stats-data's `nba_stats_shot_quality`.

| | |
|---|---|
| **Builder** | [`python/wnba_stats_18_shot_quality_creation.py`](../../python/wnba_stats_18_shot_quality_creation.py) |
| **Release tag** | [`wnba_stats_shot_quality`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_shot_quality) |
| **File stem** | `shot_quality_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | 2026-12-07 (newest release asset) |
| **Tag created** | 2026-12-07 |
| **Release assets** | 9 |

## Automation

`.github/workflows/daily_wnba_stats.yml` — nightly build + publish from the raw store (capture runs in `wehoop-wnba-stats-raw`; this repo makes no stats.wnba.com calls; draft additionally refreshes annually via `annual_wnba_stats_draft.yml`). Runs `scripts/daily_wnba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `season` | Int64 | Season the row belongs to, as a BARE calendar year ("2023") — the WNBA season fits one calendar year, unlike the NBA span form. |
| `season_type` | String | First underscore-separated field of the raw capture's filename, which for a season-type-partitioned endpoint IS the season type: "regular-season" or "playoffs" (lower-case and hyphenated, not "Regular Season"). Empty on rosters and coaches, which are captured per TEAM and have no season type; copies downloaded before December 28, 2026 repeat team_id here, see those pages. |
| `player_id` | Int64 | stats.wnba.com person id of the player (Int64); joins rosters, boxscores, game logs and pbp (`person_id`). |
| `first_name` | String |  |
| `last_name` | String |  |
| `player_name` | String | Player display name as the stats API ships it ("Breanna Stewart"). |
| `jersey_num` | String |  |
| `position` | String |  |
| `team_id` | Int64 | stats.wnba.com team id (e.g. 1611661313 = New York Liberty). |
| `team_city` | String | Team city name. |
| `team_name` | String | Team nickname or full name as the source endpoint ships it. |
| `team_abbreviation` | String | Three-letter team code ("NYL"). |
| `avg_shot_quality` | Float64 | Mean expected field-goal percentage of the player's shot attempts (wnba.com's shot quality model), all attempts; `_2pt` / `_3pt` split by shot value and `avg_made_` / `avg_missed_` by result. |
| `avg_made_shot_quality` | Float64 |  |
| `avg_missed_shot_quality` | Float64 |  |
| `min_shot_quality_on_make` | Float64 | Lowest shot quality among the player's made shots. |
| `avg_shot_quality_2pt` | Float64 |  |
| `avg_made_shot_quality_2pt` | Float64 |  |
| `avg_missed_shot_quality_2pt` | Float64 |  |
| `avg_shot_quality_3pt` | Float64 |  |
| `avg_made_shot_quality_3pt` | Float64 |  |
| `avg_missed_shot_quality_3pt` | Float64 |  |
| `fg2m` | Int64 |  |
| `fg2m_rank` | Int64 | Meant as the rank of `fg2m` (1 = the highest), but wnba.com fills it with the `fg2a` rank (equal to `fg2a_rank` on every 2025 row); rank `fg2m` yourself. |
| `fg2a` | Int64 |  |
| `fg2a_rank` | Int64 | Rank of `fg2a` among the endpoint's rows of the same season type, 1 = the highest value. |
| `fg3m` | Int64 | Three-point field goals made. |
| `fg3m_rank` | Int64 |  |
| `fg3a` | Int64 | Three-point field goals attempted. |
| `fg3a_rank` | Int64 |  |
| `fgm` | Int64 | Field goals made. |
| `fgm_rank` | Int64 |  |
| `fga` | Int64 | Field goals attempted. |
| `fga_rank` | Int64 |  |
| `fg_pct` | Float64 | Field-goal percentage (0-1). |
| `fg_pct_above_expected` | Float64 | Actual FG% minus the mean shot quality (expected FG%); positive = making more than the shots' difficulty predicts. `fg3_pct_above_expected` for threes. |
| `fg3_pct` | Float64 | Three-point percentage (0-1). |
| `fg3_pct_above_expected` | Float64 |  |
| `avg_defensive_hand_height` | Float64 |  |
| `avg_defender_ball_distance` | Float64 |  |
| `avg_shooter_speed` | Float64 |  |
| `avg_rotation_degrees` | Float64 | Mean shooter rotation (degrees) on the player's attempts. |
| `avg_defender_pressure_score` | Float64 | Mean defender pressure score on the player's attempts. |
| `avg_shot_quality_rank` | Int64 | Rank of `avg_shot_quality` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_made_shot_quality_rank` | Int64 | Rank of `avg_made_shot_quality` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_missed_shot_quality_rank` | Int64 | Rank of `avg_missed_shot_quality` among the endpoint's rows of the same season type, 1 = the highest value. |
| `min_shot_quality_on_make_rank` | Int64 | Rank of `min_shot_quality_on_make` among the endpoint's rows of the same season type, 1 = the LOWEST value. |
| `avg_shot_quality_2pt_rank` | Int64 | Rank of `avg_shot_quality_2pt` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_made_shot_quality_2pt_rank` | Int64 | Rank of `avg_made_shot_quality_2pt` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_missed_shot_quality_2pt_rank` | Int64 | Rank of `avg_missed_shot_quality_2pt` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_shot_quality_3pt_rank` | Int64 | Rank of `avg_shot_quality_3pt` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_made_shot_quality_3pt_rank` | Int64 | Rank of `avg_made_shot_quality_3pt` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_missed_shot_quality_3pt_rank` | Int64 | Rank of `avg_missed_shot_quality_3pt` among the endpoint's rows of the same season type, 1 = the highest value. |
| `fg_pct_rank` | Int64 |  |
| `fg_pct_above_expected_rank` | Int64 | Rank of `fg_pct_above_expected` among the endpoint's rows of the same season type, 1 = the highest value. |
| `fg3_pct_rank` | Int64 |  |
| `fg3_pct_above_expected_rank` | Int64 | Rank of `fg3_pct_above_expected` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_defensive_hand_height_rank` | Int64 | Rank of `avg_defensive_hand_height` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_defender_ball_distance_rank` | Int64 | Rank of `avg_defender_ball_distance` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_shooter_speed_rank` | Int64 | Rank of `avg_shooter_speed` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_rotation_degrees_rank` | Int64 | Rank of `avg_rotation_degrees` among the endpoint's rows of the same season type, 1 = the highest value. |
| `avg_defender_pressure_score_rank` | Int64 | Rank of `avg_defender_pressure_score` among the endpoint's rows of the same season type, 1 = the highest value. |

## Coverage

_Coverage is tracked per release asset on [`wnba_stats_shot_quality`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_shot_quality)._

_Seasons before 2025 are not built or published; see Caveats._
