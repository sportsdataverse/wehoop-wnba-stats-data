# `rosters`

WNBA Stats Rosters from wehoop data repository — `commonteamroster` (season-level).

| | |
|---|---|
| **Builder** | [`python/wnba_stats_05_rosters_creation.py`](../../python/wnba_stats_05_rosters_creation.py) |
| **Release tag** | [`wnba_stats_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_rosters) |
| **File stem** | `rosters_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | 2026-12-28 (newest release asset) |
| **Tag created** | 2026-05-11 |
| **Release assets** | 95 |

## Automation

`.github/workflows/daily_wnba_stats.yml` — nightly build + publish from the raw store (capture runs in `wehoop-wnba-stats-raw`; this repo makes no stats.wnba.com calls; draft additionally refreshes annually via `annual_wnba_stats_draft.yml`). Runs `scripts/daily_wnba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Caveats

**`season_type` is empty here.** `commonteamroster` is captured one file per team and stats.wnba.com gives it no season type. The column stays so the published shape does not change. Copies downloaded before December 28, 2026 repeat `team_id` in it: ignore those values.

## Columns

| col_name | type | description |
|---|---|---|
| `team_id` | Int64 | stats.wnba.com team id (e.g. 1611661313 = New York Liberty). |
| `season` | Int64 | Season the row belongs to, as a BARE calendar year ("2023") — the WNBA season fits one calendar year, unlike the NBA span form. |
| `league_id` | String | stats.wnba.com league id ("10" = WNBA). |
| `player` | String |  |
| `nickname` | String |  |
| `player_slug` | String |  |
| `num` | String |  |
| `position` | String |  |
| `height` | String |  |
| `weight` | String |  |
| `birth_date` | String |  |
| `age` | Float64 |  |
| `exp` | String |  |
| `school` | String |  |
| `player_id` | Int64 | stats.wnba.com person id of the player (Int64); joins rosters, boxscores, game logs and pbp (`person_id`). |
| `how_acquired` | String |  |
| `supplemental_status` | Int64 |  |
| `season_type` | String | First underscore-separated field of the raw capture's filename, which for a season-type-partitioned endpoint IS the season type: "regular-season" or "playoffs" (lower-case and hyphenated, not "Regular Season"). Empty on rosters and coaches, which are captured per TEAM and have no season type; copies downloaded before December 28, 2026 repeat team_id here, see those pages. |

## Coverage

_Coverage is tracked per release asset on [`wnba_stats_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_rosters)._
