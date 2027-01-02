# `injury_report`

WNBA Stats Official Injury Report from wehoop data repository — `injury_report` (season-level).

The WNBA's official injury report -- every version whose listings changed, one row per listing. The league re-publishes the report every 15 minutes, so a player appears once per kept version she is listed in, and `report_datetime` (US/Eastern, naive) tells the versions apart. `current_status` is the printed status; a team that had not filed by a version is one row with a null `report_player_name` and `reason` "NOT YET SUBMITTED". `game_id` and `team_id` are joined from the schedule (`game_id` is null for a game not played on its printed date); `person_id` is matched by name on the team from the season's player boxscores, then its rosters (`match_method` exact / family / league / roster, null when unmatched). `category` and `previous_status` are always null: the WNBA does not print them, and they stay so the columns match hoopR-nba-stats-data's `nba_stats_injury_report`. Span 2026-05-07 (the archive's first report) to present; seasons are calendar years.

| | |
|---|---|
| **Builder** | [`python/wnba_stats_22_injury_report_creation.py`](../../python/wnba_stats_22_injury_report_creation.py) |
| **Release tag** | [`wnba_stats_injury_report`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_injury_report) |
| **File stem** | `injury_report_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | 2027-01-02 (newest release asset) |
| **Tag created** | 2027-01-02 |
| **Release assets** | 6 |

## Automation

`.github/workflows/daily_wnba_stats.yml` — nightly build + publish from the raw store (capture runs in `wehoop-wnba-stats-raw`; this repo makes no stats.wnba.com calls; draft additionally refreshes annually via `annual_wnba_stats_draft.yml`). Runs `scripts/daily_wnba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `season` | Int64 | Season the row belongs to, as a BARE calendar year ("2023") — the WNBA season fits one calendar year, unlike the NBA span form. |
| `report_datetime` | Datetime(time_unit='us', time_zone=None) | Publish time of the injury-report version the row comes from (US Eastern, naive). The league re-publishes the report through the day, so one listing repeats once per version. |
| `game_date` | Date | Game date as the source ships it (calendar date, US Eastern; a Date column in the schedule master). |
| `game_time` | String | Tip time as the injury report prints it ("07:30 (ET)", no AM/PM). |
| `report_matchup` | String | Game as the injury report prints it, away@home tricodes ("CLE@ATL"). |
| `away_team_abbr` | String | Away team tricode ("CLE"). |
| `home_team_abbr` | String | Home team tricode ("ATL"). |
| `team` | String | Team the listing belongs to, full name as the injury report prints it ("Cleveland Cavaliers"). |
| `report_player_name` | String | Player as the injury report prints it, "Last, First" ("James, LeBron"); null on a team's "NOT YET SUBMITTED" row. |
| `current_status` | String | Listed status in that version: Available, Probable, Questionable, Doubtful or Out (null on a "NOT YET SUBMITTED" row). |
| `reason` | String | Reason as printed ("Injury/Illness - Left Ankle; Sprain", "G League - Two-Way", "NOT YET SUBMITTED" for a team that had not filed). |
| `category` | String | Category column of the early report format; last printed 2019-11-14, null after. In `game_report_moments`: nba.com's label for the defining moment ("Scoring", "Highlight", ...). |
| `previous_status` | String | Previous Status column of the early report format (the player's status in the prior version); last printed 2019-12-17, null after. |
| `game_id` | String | stats.wnba.com game id, 10-char string carrying the "10" WNBA league prefix ("1022400001"); pinned Utf8 so it never round-trips through int. |
| `team_id` | Int64 | stats.wnba.com team id (e.g. 1611661313 = New York Liberty). |
| `person_id` | Int64 | stats.wnba.com person id of the player (or official) the row describes; the same id space as player_id. |
| `match_method` | String | How person_id was matched to the printed name: exact (full name on the team that season), family (family name + first initial, unique on the team), league (name unique league-wide that season), roster (name on the team's roster, which also lists players who have not played), or null (unmatched). |

## Coverage

_Coverage is tracked per release asset on [`wnba_stats_injury_report`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_injury_report)._

_Seasons before 2026 are not built or published; see Caveats._
