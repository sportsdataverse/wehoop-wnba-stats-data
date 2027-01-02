# `referee_assignments`

WNBA Stats Referee Assignments from wehoop data repository — `official_nba_referee_assignments` (season-level).

Referee crews from official.nba.com's daily assignments: one row per official per game, for regular season and playoffs (`season_type_id`). `crew_position` is the league's order; it does not name the roles, but the first is the crew chief by custom, and a fourth is the alternate. A postponed game appears once, on the day it was played, and a game that was called off does not appear. The crew is the one announced that morning, so a late change can differ from `wnba_stats_officials`, which has the officials of the box score. Match officials between the two by `official_id` first and then by name: in 2018 a dozen or so carry another id there, and in 2022 two do. The league's files for 2018-05-18 to 2018-05-21 (8 games) and 2021-07-04 (2 games) list no crew, so those games are missing. Columns match hoopR-nba-stats-data's `nba_stats_referee_assignments`. Span 2018-05-22 to present (seasons are calendar years).

| | |
|---|---|
| **Builder** | [`python/wnba_stats_21_referee_assignments_creation.py`](../../python/wnba_stats_21_referee_assignments_creation.py) |
| **Release tag** | [`wnba_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_referee_assignments) |
| **File stem** | `referee_assignments_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | 2027-01-02 (newest release asset) |
| **Tag created** | 2027-01-02 |
| **Release assets** | 30 |

## Automation

`.github/workflows/daily_wnba_stats.yml` — nightly build + publish from the raw store (capture runs in `wehoop-wnba-stats-raw`; this repo makes no stats.wnba.com calls; draft additionally refreshes annually via `annual_wnba_stats_draft.yml`). Runs `scripts/daily_wnba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `season` | Int64 | Season the row belongs to, as a BARE calendar year ("2023") — the WNBA season fits one calendar year, unlike the NBA span form. |
| `season_type_id` | String | Leading digit of season_id encoding the season type (2 = regular season, 4 = playoffs). |
| `game_id` | String | stats.wnba.com game id, 10-char string carrying the "10" WNBA league prefix ("1022400001"); pinned Utf8 so it never round-trips through int. |
| `game_date` | Date | Game date as the source ships it (calendar date, US Eastern; a Date column in the schedule master). |
| `home_team_id` | Int64 | stats.wnba.com team id of the home team. |
| `away_team_id` | Int64 | stats.wnba.com team id of the away team. |
| `home_team_abbr` | String | Home team tricode ("ATL"). |
| `away_team_abbr` | String | Away team tricode ("CLE"). |
| `crew_position` | Int64 | Place in the league's crew list, 1 to 4. The first is the crew chief by custom and the fourth the alternate; the source does not name the roles. |
| `official_id` | Int64 | stats.wnba.com person id of the game official. |
| `official_name` | String | The official's full name. |
| `jersey_num` | String |  |

## Coverage

_Coverage is tracked per release asset on [`wnba_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_referee_assignments)._

_Seasons before 2018 are not built or published; see Caveats._
