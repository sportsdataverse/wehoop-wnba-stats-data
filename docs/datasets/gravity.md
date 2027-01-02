# `gravity`

WNBA Stats Gravity Leaders from wehoop data repository — `gravityleaders` (season-level).

From stats.wnba.com `gravityleaders` (LeagueID 10), the WNBA twin of nba.com's Inside the Game gravity page. One row per qualified player per season type: gravity score overall and on/off ball x perimeter/interior (frames, score and average score); `minutes` and the box columns (`pts`, `reb`, `ast`, ...) are per-game averages. `season_type` is `regular-season` or `playoffs`. The endpoint filters to qualified players server-side and no parameter lifts it (the 2025 regular-season rows bottom out at GP 28 and 19.1 MPG; playoff rows go down to GP 2), so a player missing here was below the bar, not untracked. Ids are stats.wnba.com ids (`player_id` / `team_id` Int64). Span 2025-present; earlier seasons answer HTTP 500. Columns and slugs match hoopR-nba-stats-data's `nba_stats_gravity`.

| | |
|---|---|
| **Builder** | [`python/wnba_stats_19_gravity_creation.py`](../../python/wnba_stats_19_gravity_creation.py) |
| **Release tag** | [`wnba_stats_gravity`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_gravity) |
| **File stem** | `gravity_{season}.{parquet,csv,rds}` |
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
| `jersey_num` | String |  |
| `team_id` | Int64 | stats.wnba.com team id (e.g. 1611661313 = New York Liberty). |
| `team_abbreviation` | String | Three-letter team code ("NYL"). |
| `team_name` | String | Team nickname or full name as the source endpoint ships it. |
| `team_city` | String | Team city name. |
| `frames` | Int64 | Tracking frames the player's gravity is measured over. |
| `gravity_score` | Float64 | wnba.com gravity: how much defensive attention the player draws over her tracked frames (`frames`); `avg_gravity_score` is wnba.com's average form (it is not `gravity_score / frames`; wnba.com does not publish the definition). The on/off ball x perimeter/interior columns split it by situation. |
| `avg_gravity_score` | Float64 | wnba.com's average gravity score (see `gravity_score`). |
| `on_ball_perimeter_frames` | Int64 |  |
| `on_ball_perimeter_gravity_score` | Float64 |  |
| `avg_on_ball_perimeter_gravity_score` | Float64 |  |
| `off_ball_perimeter_frames` | Int64 |  |
| `off_ball_perimeter_gravity_score` | Float64 |  |
| `avg_off_ball_perimeter_gravity_score` | Float64 |  |
| `on_ball_interior_frames` | Int64 |  |
| `on_ball_interior_gravity_score` | Float64 |  |
| `avg_on_ball_interior_gravity_score` | Float64 |  |
| `off_ball_interior_frames` | Int64 |  |
| `off_ball_interior_gravity_score` | Float64 |  |
| `avg_off_ball_interior_gravity_score` | Float64 |  |
| `games_played` | Int64 | Games the player appeared in, in this season type. |
| `minutes` | Float64 |  |
| `pts` | Float64 | Points. |
| `reb` | Float64 | Total rebounds. |
| `ast` | Float64 | Assists. |

## Coverage

_Coverage is tracked per release asset on [`wnba_stats_gravity`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_gravity)._

_Seasons before 2025 are not built or published; see Caveats._
