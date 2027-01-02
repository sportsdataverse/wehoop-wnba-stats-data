# **wehoop-wnba-stats-data** <a href='https://wehoop.sportsdataverse.org/'><img alt="wehoop hex logo" src='https://raw.githubusercontent.com/sportsdataverse/wehoop/main/logo.png' align="right" width="20%" min-width="100px"/></a>

**Season-level stats.wnba.com data (play-by-play, possessions, shots, box scores, tracking and player ratings), rebuilt daily in season and read by the `wehoop` R package and `sportsdataverse` for Python.**

<!-- badges: start -->

[![tests](https://img.shields.io/github/actions/workflow/status/sportsdataverse/wehoop-wnba-stats-data/tests.yml?branch=main&label=tests&logo=github&style=for-the-badge)](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/tests.yml?query=branch%3Amain)
[![orphan scripts](https://img.shields.io/github/actions/workflow/status/sportsdataverse/wehoop-wnba-stats-data/orphan_scripts.yml?branch=main&label=orphan%20scripts&logo=github&style=for-the-badge)](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/orphan_scripts.yml?query=branch%3Amain)
[![License: CC BY 4.0](https://img.shields.io/badge/License-CC%20BY%204.0-blue.svg?style=for-the-badge)](https://github.com/sportsdataverse/wehoop-wnba-stats-data/blob/main/LICENSE)
[![Contributors](https://img.shields.io/github/contributors/sportsdataverse/wehoop-wnba-stats-data?style=for-the-badge)](https://github.com/sportsdataverse/wehoop-wnba-stats-data/graphs/contributors)
[![GitHub stars](https://img.shields.io/github/stars/sportsdataverse/wehoop-wnba-stats-data?logo=github&style=for-the-badge)](https://github.com/sportsdataverse/wehoop-wnba-stats-data)
[![X Follow](https://img.shields.io/twitter/follow/SportsDataverse?color=blue&label=%40SportsDataverse&logo=x&style=for-the-badge)](https://x.com/SportsDataverse)

<!-- badges: end -->

## **wehoop WNBA Stats workflow diagram**

[`wehoop-wnba-stats-raw`](https://github.com/sportsdataverse/wehoop-wnba-stats-raw) stores what stats.wnba.com returns. This repository
compiles those files into one table per season and publishes them as GitHub releases on [`sportsdataverse-data`](https://github.com/sportsdataverse/sportsdataverse-data/releases). The league dashboards are fetched from stats.wnba.com directly.

```mermaid
  graph LR;
    S[stats.wnba.com]-->A[wehoop-wnba-stats-raw];
    A[wehoop-wnba-stats-raw]-->B[wehoop-wnba-stats-data];
    A[wehoop-wnba-stats-raw]-->D[wnba-stats-raw-json season bundles];
    B[wehoop-wnba-stats-data]-->C1[wnba_stats_schedules];
    B[wehoop-wnba-stats-data]-->C2[wnba_stats_pbp];
    B[wehoop-wnba-stats-data]-->C3[wnba_stats_possessions];
    B[wehoop-wnba-stats-data]-->C4[wnba_stats_game_lineups];
    B[wehoop-wnba-stats-data]-->C5[wnba_stats_lineups];
    B[wehoop-wnba-stats-data]-->C6[wnba_stats_shots];
    B[wehoop-wnba-stats-data]-->C7[wnba_stats_player_boxscores];
    B[wehoop-wnba-stats-data]-->C8[wnba_stats_team_boxscores];
    B[wehoop-wnba-stats-data]-->C9[wnba_stats_player_game_logs];
    B[wehoop-wnba-stats-data]-->C10[wnba_stats_player_season_stats];
    B[wehoop-wnba-stats-data]-->C11[wnba_stats_team_season_stats];
    B[wehoop-wnba-stats-data]-->C12[wnba_stats_game_rosters];
    B[wehoop-wnba-stats-data]-->C13[wnba_stats_rosters];
    B[wehoop-wnba-stats-data]-->C14[wnba_stats_standings];
    B[wehoop-wnba-stats-data]-->C15[wnba_stats_officials];
    B[wehoop-wnba-stats-data]-->C16[wnba_stats_coaches];
    B[wehoop-wnba-stats-data]-->C17[wnba_stats_draft];
    B[wehoop-wnba-stats-data]-->C18[wnba_stats_leaguedash];
```

```mermaid
flowchart TB;
    subgraph A[wehoop-wnba-stats-raw];
        direction TB;
        A0[scripts/daily_refresh.sh]-->A1[python/wnba_stats_01_season_endpoints.py];
        A1[python/wnba_stats_01_season_endpoints.py]-->A2[python/wnba_stats_02_game_endpoints.py];
        A2[python/wnba_stats_02_game_endpoints.py]-->A3[python/wnba_stats_03_period_boxscores.py];
        A3[python/wnba_stats_03_period_boxscores.py]-->A4[python/wnba_stats_10_leaguegamelog_player_topup.py];
        A4[python/wnba_stats_10_leaguegamelog_player_topup.py]-->A5[python/wnba_stats_20_refill_empty.py];
        A5[python/wnba_stats_20_refill_empty.py]-->A6[python/wnba_stats_99_schedule_master_creation.py];
        A6[python/wnba_stats_99_schedule_master_creation.py]-->A7[ops/publish_season_bundles.sh];
    end;

    subgraph B[wehoop-wnba-stats-data];
        direction TB;
        B0[scripts/daily_wnba_stats_python_processor.sh]-->B1[python/wnba_stats_01_standings_creation.py];
        B1[python/wnba_stats_01_standings_creation.py]-->B2[python/wnba_stats_02_player_season_stats_creation.py];
        B2[python/wnba_stats_02_player_season_stats_creation.py]-->B3[python/wnba_stats_03_team_season_stats_creation.py];
        B3[python/wnba_stats_03_team_season_stats_creation.py]-->B4[python/wnba_stats_04_lineups_creation.py];
        B4[python/wnba_stats_04_lineups_creation.py]-->B5[python/wnba_stats_05_rosters_creation.py];
        B5[python/wnba_stats_05_rosters_creation.py]-->B6[python/wnba_stats_06_coaches_creation.py];
        B6[python/wnba_stats_06_coaches_creation.py]-->B7[python/wnba_stats_07_draft_creation.py];
        B7[python/wnba_stats_07_draft_creation.py]-->B8[python/wnba_stats_08_schedules_creation.py];
        B8[python/wnba_stats_08_schedules_creation.py]-->B9[python/wnba_stats_09_player_game_logs_creation.py];
        B9[python/wnba_stats_09_player_game_logs_creation.py]-->B10[python/wnba_stats_10_pbp_creation.py];
        B10[python/wnba_stats_10_pbp_creation.py]-->B11[python/wnba_stats_11_game_rosters_creation.py];
        B11[python/wnba_stats_11_game_rosters_creation.py]-->B12[python/wnba_stats_12_officials_creation.py];
    end;

    subgraph C[sportsdataverse-data Releases];
        direction TB;
        C1[wnba_stats_schedules];
        C2[wnba_stats_pbp];
        C3[wnba_stats_possessions];
        C4[wnba_stats_game_lineups];
        C5[wnba_stats_lineups];
        C6[wnba_stats_shots];
        C7[wnba_stats_player_boxscores];
        C8[wnba_stats_team_boxscores];
        C9[wnba_stats_player_game_logs];
        C10[wnba_stats_player_season_stats];
        C11[wnba_stats_team_season_stats];
        C12[wnba_stats_game_rosters];
        C13[wnba_stats_rosters];
        C14[wnba_stats_standings];
        C15[wnba_stats_officials];
        C16[wnba_stats_coaches];
        C17[wnba_stats_draft];
        C18[wnba_stats_leaguedash];
    end;

    A-->B;
    B-->C;
```

`scripts/daily_refresh.sh` (raw) and `scripts/daily_wnba_stats_python_processor.sh`
(data) are the drivers; the raw side also publishes whole-season JSON bundles to
its own `wnba-stats-raw-json` release. Stage numbers are intended build order,
not run order.

## **What it produces**

Each release holds its files as `parquet` plus, for most datasets, `rds` and `csv`. The `parquet` files of the stats datasets are also
committed here under `wnba_stats/<dataset>/parquet/`; several model outputs are in the releases only. A season is the calendar year it is played in.

| Release tag | What it holds | Seasons | R | Python |
|---|---|---|---|---|
| [`wnba_stats_schedules`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_schedules) | One row per game: date, teams, venue, score and status | 1997 to current | `load_wnba_stats_schedule()` | `load_wnba_stats_schedules()` |
| [`wnba_stats_pbp`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_pbp) | Every play, with score and clock | 1997 to current | `load_wnba_stats_pbp()` | `load_wnba_stats_pbp()` |
| [`wnba_stats_possessions`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_possessions) | One row per possession | 1997 to current | `load_wnba_stats_possessions()` | `load_wnba_stats_possessions()` |
| [`wnba_stats_game_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_game_lineups) | Five-player lineups on the floor in each game | 1997 to current | `load_wnba_stats_game_lineups()` | `load_wnba_stats_game_lineups()` |
| [`wnba_stats_player_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_player_boxscores) | One row per player per game | 2026 to current | `load_wnba_stats_player_boxscores()` | `load_wnba_stats_player_boxscores()` |
| [`wnba_stats_team_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_team_boxscores) | One row per team per game | 2026 to current | `load_wnba_stats_team_boxscores()` | `load_wnba_stats_team_boxscores()` |
| [`wnba_stats_player_game_logs`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_player_game_logs) | Player game logs | 1997 to current | `load_wnba_stats_player_game_logs()` | `load_wnba_stats_player_game_logs()` |
| [`wnba_stats_player_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_player_season_stats) | Season statistics by player | 2026 to current | — | — |
| [`wnba_stats_team_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_team_season_stats) | Season statistics by team | 2026 to current | — | — |
| [`wnba_stats_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_lineups) | Season totals for each five-player lineup | 2026 to current | — | — |
| [`wnba_stats_leaguedash`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_leaguedash) | League dashboard tables, by season type and per-game mode | 1997 to current | `load_wnba_stats_player_stats()`, `load_wnba_stats_lineups()`, `load_wnba_stats_team_stats()`, `load_wnba_stats_standings()`, `load_wnba_stats_leaguedash()` | — |
| [`wnba_stats_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_rosters) | Team rosters | 1997 to current | `load_wnba_stats_rosters()` | `load_wnba_stats_rosters()` |
| [`wnba_stats_game_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_game_rosters) | Who was on each team's roster for each game | 1997 to current | `load_wnba_stats_game_rosters()` | `load_wnba_stats_game_rosters()` |
| [`wnba_stats_coaches`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_coaches) | Coaching staffs | 1997 to current | `load_wnba_stats_coaches()` | `load_wnba_stats_coaches()` |
| [`wnba_stats_standings`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_standings) | Season standings | 2026 to current | — | — |
| [`wnba_stats_officials`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_officials) | The officials who worked each game | 2004 to current | `load_wnba_stats_officials()` | `load_wnba_stats_officials()` |
| [`wnba_stats_draft`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_draft) | Draft picks | 1997 to current | `load_wnba_stats_draft()` | `load_wnba_stats_draft()` |
| [`wnba_stats_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_shots) | Every shot, with its location | 1997 to current | `load_wnba_stats_shots()` | `load_wnba_stats_shots()` |
| [`wnba_stats_rolling_windows`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_rolling_windows) | Each shooter's last 50 and 200 attempts against the ones before | 1997 to current | `load_wnba_stats_rolling_windows()` | `load_wnba_stats_rolling_windows()` |
| [`wnba_stats_metric_curves`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_metric_curves) | Field-goal percentage by shot distance, for the league, teams and shooters | 1997 to current | `load_wnba_stats_metric_curves()` | `load_wnba_stats_metric_curves()` |
| [`wnba_stats_matchups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_matchups) | Season totals for each scorer and defender pair | 2023 to current | `load_wnba_stats_matchups()` | — |
| [`wnba_stats_team_strength`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_team_strength) | Adjusted ratings, schedule strength, pace and four factors by team | 1997 to current | `load_wnba_stats_team_strength()` | `load_wnba_stats_team_strength()` |
| [`wnba_stats_shot_quality`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_shot_quality) | WNBA.com shot quality leaders | 2025 to current | `load_wnba_stats_shot_quality()` | `load_wnba_stats_shot_quality()` |
| [`wnba_stats_gravity`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_gravity) | WNBA.com gravity leaders | 2025 to current | — | — |
| [`wnba_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_referee_assignments) | Referee crews by game, in the league's crew order | 2018 to current | — | `load_wnba_stats_referee_assignments()` |
| [`wnba_stats_injury_report`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_injury_report) | The league's official injury report, each version whose rows changed | 2026 to current | — | `load_wnba_stats_injury_report()` |
| [`wnba_player_impact`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_player_impact) | Player ratings: RAPM, SPM, BPM, DARKO and WAR | 1997 to current | `load_wnba_player_impact()` | `load_wnba_player_impact()` |
| [`wnba_current_impact`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_current_impact) | A current player rating, updated daily in season | 2007 to current | `load_wnba_current_impact()` | `load_wnba_current_impact()` |
| [`wnba_shot_value`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_shot_value) | Points above expected by shot zone, for players and teams | 1997 to current | `load_wnba_shot_value_players()`, `load_wnba_shot_value_teams()` | `load_wnba_shot_value_players()`, `load_wnba_shot_value_teams()` |
| [`wnba_playtype_impact`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_playtype_impact) | Defensive matchup ratings | 2023 to current | `load_wnba_playtype_impact()` | `load_wnba_playtype_impact()` |

Some loaders are in the GitHub versions of the packages and reach CRAN and PyPI with the next releases.

### **Dataset inventory**

The build scripts, their data dictionaries and when each dataset was last published:

<!-- BEGIN GENERATED: datasets -->
| Script | Dataset | Release tag | Last published |
|---|---|---|---|
| [`python/wnba_stats_01_standings_creation.py`](python/wnba_stats_01_standings_creation.py) | [`standings`](docs/datasets/standings.md) | [`wnba_stats_standings`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_standings) | 2026-10-11 |
| [`python/wnba_stats_02_player_season_stats_creation.py`](python/wnba_stats_02_player_season_stats_creation.py) | [`player_season_stats`](docs/datasets/player_season_stats.md) | [`wnba_stats_player_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_player_season_stats) | 2026-12-23 |
| [`python/wnba_stats_03_team_season_stats_creation.py`](python/wnba_stats_03_team_season_stats_creation.py) | [`team_season_stats`](docs/datasets/team_season_stats.md) | [`wnba_stats_team_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_team_season_stats) | 2026-12-23 |
| [`python/wnba_stats_04_lineups_creation.py`](python/wnba_stats_04_lineups_creation.py) | [`lineups`](docs/datasets/lineups.md) | [`wnba_stats_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_lineups) | 2026-12-23 |
| [`python/wnba_stats_05_rosters_creation.py`](python/wnba_stats_05_rosters_creation.py) | [`rosters`](docs/datasets/rosters.md) | [`wnba_stats_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_rosters) | 2026-12-28 |
| [`python/wnba_stats_06_coaches_creation.py`](python/wnba_stats_06_coaches_creation.py) | [`coaches`](docs/datasets/coaches.md) | [`wnba_stats_coaches`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_coaches) | 2026-12-28 |
| [`python/wnba_stats_07_draft_creation.py`](python/wnba_stats_07_draft_creation.py) | [`draft`](docs/datasets/draft.md) | [`wnba_stats_draft`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_draft) | 2026-10-11 |
| [`python/wnba_stats_08_schedules_creation.py`](python/wnba_stats_08_schedules_creation.py) | [`schedules`](docs/datasets/schedules.md) | [`wnba_stats_schedules`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_schedules) | 2026-12-27 |
| [`python/wnba_stats_09_player_game_logs_creation.py`](python/wnba_stats_09_player_game_logs_creation.py) | [`player_game_logs`](docs/datasets/player_game_logs.md) | [`wnba_stats_player_game_logs`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_player_game_logs) | 2026-12-23 |
| [`python/wnba_stats_10_pbp_creation.py`](python/wnba_stats_10_pbp_creation.py) | [`pbp`](docs/datasets/pbp.md) | [`wnba_stats_pbp`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_pbp) | 2026-12-27 |
| [`python/wnba_stats_11_game_rosters_creation.py`](python/wnba_stats_11_game_rosters_creation.py) | [`game_rosters`](docs/datasets/game_rosters.md) | [`wnba_stats_game_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_game_rosters) | 2026-12-23 |
| [`python/wnba_stats_12_officials_creation.py`](python/wnba_stats_12_officials_creation.py) | [`officials`](docs/datasets/officials.md) | [`wnba_stats_officials`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_officials) | 2026-12-23 |
| [`python/wnba_stats_13_player_boxscores_creation.py`](python/wnba_stats_13_player_boxscores_creation.py) | [`player_boxscores`](docs/datasets/player_boxscores.md) | [`wnba_stats_player_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_player_boxscores) | 2026-12-23 |
| [`python/wnba_stats_14_team_boxscores_creation.py`](python/wnba_stats_14_team_boxscores_creation.py) | [`team_boxscores`](docs/datasets/team_boxscores.md) | [`wnba_stats_team_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_team_boxscores) | 2026-12-23 |
| [`python/wnba_stats_15_shots_creation.py`](python/wnba_stats_15_shots_creation.py) | [`shots`](docs/datasets/shots.md) | [`wnba_stats_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_shots) | 2026-12-23 |
| [`python/wnba_stats_16_rolling_windows_creation.py`](python/wnba_stats_16_rolling_windows_creation.py) | [`rolling_windows`](docs/datasets/rolling_windows.md) | [`wnba_stats_rolling_windows`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_rolling_windows) | 2026-12-23 |
| [`python/wnba_stats_17_metric_curves_creation.py`](python/wnba_stats_17_metric_curves_creation.py) | [`metric_curves`](docs/datasets/metric_curves.md) | [`wnba_stats_metric_curves`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_metric_curves) | 2026-12-24 |
| [`python/wnba_stats_18_shot_quality_creation.py`](python/wnba_stats_18_shot_quality_creation.py) | [`shot_quality`](docs/datasets/shot_quality.md) | [`wnba_stats_shot_quality`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_shot_quality) | 2026-12-07 |
| [`python/wnba_stats_19_gravity_creation.py`](python/wnba_stats_19_gravity_creation.py) | [`gravity`](docs/datasets/gravity.md) | [`wnba_stats_gravity`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_gravity) | 2026-12-07 |
| [`python/wnba_stats_20_team_strength_creation.py`](python/wnba_stats_20_team_strength_creation.py) | [`team_strength`](docs/datasets/team_strength.md) | [`wnba_stats_team_strength`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_team_strength) | 2026-12-31 |
| [`python/wnba_stats_21_referee_assignments_creation.py`](python/wnba_stats_21_referee_assignments_creation.py) | [`referee_assignments`](docs/datasets/referee_assignments.md) | [`wnba_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_referee_assignments) | 2027-01-02 |
| [`python/wnba_stats_22_injury_report_creation.py`](python/wnba_stats_22_injury_report_creation.py) | [`injury_report`](docs/datasets/injury_report.md) | [`wnba_stats_injury_report`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_injury_report) | 2027-01-02 |
| [`python/wnba_stats_99_schedule_master_creation.py`](python/wnba_stats_99_schedule_master_creation.py) | [`schedule_master`](docs/datasets/schedule_master.md) | `wnba_stats/wnba_stats_schedule_master.parquet` (committed) | — |
| [`python/wnba_stats_99_schedule_master_creation.py`](python/wnba_stats_99_schedule_master_creation.py) | [`games_in_data_repo`](docs/datasets/games_in_data_repo.md) | `wnba_stats/wnba_stats_games_in_data_repo.parquet` (committed) | — |
<!-- END GENERATED: datasets -->

## **Usage**

### **Load the data**

In R:

```r
library(wehoop)

pbp <- load_wnba_stats_pbp(seasons = 2026)
player_logs <- load_wnba_stats_player_game_logs(seasons = 2024:2026)
```

In Python:

```python
from sportsdataverse.wnba import load_wnba_stats_pbp

pbp = load_wnba_stats_pbp(seasons=[2026])
```

### **Rebuild it**

| Command | What it does |
|---|---|
| `bash scripts/daily_wnba_stats_python_processor.sh -s 2026 -e 2026` | Builds the daily datasets for the season range, **publishes the releases** and commits the `parquet` files. Play-by-play, possessions, dashboards and ratings are built by the scripts below |
| `uv run python -m wnba_data_build --root <raw store> --seasons 2026 --out wnba_stats` | Builds the same daily datasets locally. It uploads only with `--publish` |
| `bash scripts/nightly_wnba_season_refresh.sh 2026 -n` | Builds the current season's play-by-play, possessions and dashboards, checks them and prints the upload plan. Without `-n` it publishes |
| `bash scripts/leaguedash_backfill.sh` | Rebuilds the dashboards for past seasons. It can't publish |
| `uv run python -m wnba_data_build.manifest check` | Compares each release's season list with the files that are really there |

- **Reprocess or recreate:** everything above except the dashboards rebuilds from the stored JSON in `wehoop-wnba-stats-raw`. To fetch a game again, run the scrapers there. The dashboards are fetched from stats.wnba.com, which doesn't answer cloud servers, so the commands that build them need the proxy settings (`PROXY_ENDPOINT`, `PROXY_KEY`, `PROXY_PKG`).
- **The nightly script reads a local copy of the raw store.** Set `WNBA_RAW_STORE` if it isn't in the default place.
- **The player ratings** are built by `scripts/nightly_wnba_impact.sh`.
- **When it runs:** `daily_wnba_stats.yml` starts when `wehoop-wnba-stats-raw` pushes new files. The draft runs once a year, on April 15 and 16 (`annual_wnba_stats_draft.yml`).
- **After adding a season to a release,** rebuild that release's season list with `uv run python -m wnba_data_build.manifest build --tags <tag> --publish`. The R loaders read it to see which seasons exist.

## **Repository layout**

<!-- BEGIN GENERATED: layout -->

```
wehoop-wnba-stats-data/
├── R/   # R pipeline stages and publish toolchain
│   ├── manifest_upload_helper.R
│   ├── minify_json_folders.R
│   └── utils.R
├── build_out/
│   ├── wnba_stats_draft/
│   ├── wnba_stats_pbp/
│   ├── wnba_stats_player_boxscores/
│   ├── wnba_stats_schedules/
│   └── wnba_stats_team_boxscores/
├── docs/   # explainers, model reports and dataset docs
│   ├── datasets/
│   └── models/
├── logs/   # per-run logs (gitignored where large)
├── models/   # model artifacts, cards and the registry
├── ops/   # cron definitions and runbooks
│   ├── init/
│   └── oneoff/
├── python/   # Python pipeline stages, numbered in build order
│   ├── build_out/
│   ├── wehoop_wnba_stats_data_build.egg-info/
│   ├── wnba_data_build/
│   ├── wnba_model_publish/
│   ├── wnba_model_01_possessions.py
│   ├── wnba_model_02_rapm.py
│   ├── wnba_model_03_spm.py
│   ├── wnba_model_04_adj_rapm.py
│   ├── wnba_model_05_bpm.py
│   ├── wnba_model_06_war.py
│   ├── wnba_model_07_darko.py
│   ├── wnba_model_08_impact.py
│   ├── wnba_stats_01_standings_creation.py
│   ├── wnba_stats_02_player_season_stats_creation.py
│   ├── wnba_stats_03_team_season_stats_creation.py
│   ├── wnba_stats_04_lineups_creation.py
│   └── … 12 more
├── scripts/   # bash drivers (the daily/weekly entry points)
│   ├── backfill_historical_seasons.sh
│   ├── daily_wnba_stats_python_processor.sh
│   ├── leaguedash_backfill.sh
│   ├── render_model_docs.sh
│   ├── run_v3_backfill.sh
│   ├── run_v3_cutover.sh
│   └── wnba_models.sh
├── tests/   # test suite
│   ├── fixtures/
│   ├── test_build.py
│   ├── test_cli.py
│   ├── test_docs.py
│   ├── test_from_raw.py
│   ├── test_from_raw_offline.py
│   ├── test_impact_stages.py
│   ├── test_manifest.py
│   ├── test_model_manifest.py
│   ├── test_model_matches_loader_schema.py
│   ├── test_model_publish_cli.py
│   ├── test_model_registry.py
│   ├── test_models.py
│   ├── test_partial_guard.py
│   ├── test_publish.py
│   ├── test_raw.py
│   └── … 7 more
├── v3_staging/
│   └── _release_build/
└── wnba_stats/
    ├── coaches/
    ├── draft/
    ├── game_rosters/
    ├── lineups/
    ├── officials/
    ├── pbp/
    ├── player_boxscores/
    ├── player_game_logs/
    └── … 7 more
```

<!-- END GENERATED: layout -->

## **Reports & explainers**

<!-- BEGIN GENERATED: reports -->

| Report | What it is | Last updated |
|---|---|---|
| [Model registry](models/REGISTRY.md) | model | artifact | gates | retrain, one row per published model | 2026-09-01 |
| [Model reports & cards](docs/models/) | 1 files, one per item | 2026-09-01 |
| [Dataset docs (column-level, generated)](docs/datasets/) | 17 files, one per item | 2026-08-13 |

<!-- END GENERATED: reports -->

## **Automation & status**

<!-- BEGIN GENERATED: status -->

| workflow | schedule | last run |
|---|---|---|
| [![annual_wnba_stats_draft.yml](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/annual_wnba_stats_draft.yml/badge.svg)](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/annual_wnba_stats_draft.yml) | day 15 08:00 UTC in Apr; day 16 08:00 UTC in Apr | 2026-05-30 |
| [![daily_wnba_stats.yml](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/daily_wnba_stats.yml/badge.svg)](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/daily_wnba_stats.yml) | daily 14:00 UTC in May-Sep; days 1-20 14:00 UTC in Oct | 2026-09-02 |
| [![orphan_scripts.yml](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/orphan_scripts.yml/badge.svg)](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/orphan_scripts.yml) | on push / dispatch | 2026-09-02 |
| [![tests.yml](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/tests.yml/badge.svg)](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/tests.yml) | on push / PR / dispatch | 2026-09-02 |
| [![wnba_models.yml](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/wnba_models.yml/badge.svg)](https://github.com/sportsdataverse/wehoop-wnba-stats-data/actions/workflows/wnba_models.yml) | on dispatch | never run |

| release tag | assets | size | last publish |
|---|---:|---:|---|
| [`wnba_stats_schedules`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_schedules) | 105 | 1.7 MB | 2026-09-02 |
| [`wnba_stats_pbp`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_pbp) | 99 | 197.0 MB | 2026-09-02 |
| [`wnba_stats_player_game_logs`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_player_game_logs) | 95 | 30.2 MB | 2026-09-02 |
| [`wnba_stats_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_rosters) | 95 | 1.1 MB | 2026-09-02 |
| [`wnba_stats_player_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_player_season_stats) | 8 | 1.6 MB | 2026-09-02 |
| [`wnba_stats_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_lineups) | 8 | 17.0 MB | 2026-09-02 |
| [`wnba_stats_team_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_team_season_stats) | 8 | 0.2 MB | 2026-09-02 |
| [`wnba_stats_standings`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_standings) | 8 | 0.0 MB | 2026-09-02 |
| [`wnba_stats_draft`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_draft) | 95 | 0.3 MB | 2026-09-02 |
| [`wnba_stats_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_shots) | 95 | 150.3 MB | 2026-09-02 |
| [`wnba_stats_game_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_game_rosters) | 95 | 0.6 MB | 2026-09-02 |
| [`wnba_stats_officials`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_officials) | 74 | 0.9 MB | 2026-09-02 |
| [`wnba_stats_coaches`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_coaches) | 92 | 0.2 MB | 2026-09-02 |
| [`wnba_stats_team_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_team_boxscores) | 4 | 0.1 MB | 2026-09-02 |
| [`wnba_stats_player_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_player_boxscores) | 4 | 1.4 MB | 2026-09-02 |
| [`wnba_stats_possessions`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_possessions) | 91 | 37.2 MB | 2026-08-12 |
| [`wnba_stats_game_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_game_lineups) | 91 | 6.2 MB | 2026-08-12 |
| [`wnba_player_impact`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_player_impact) | 91 | 5.0 MB | 2026-07-29 |

<!-- END GENERATED: status -->

## **Consumers**

The packages that read what this repo produces:

- **R:** [wehoop](https://wehoop.sportsdataverse.org): docs at <https://wehoop.sportsdataverse.org>
- **Python:** [`sportsdataverse.wnba (wnba_stats + load_wnba_*)`](https://github.com/sportsdataverse/sportsdataverse-py): docs at <https://py.sportsdataverse.org>

Related repositories:

- [wehoop-wbb-raw repository (source: ESPN)](https://github.com/sportsdataverse/wehoop-wbb-raw)
- [wehoop-wbb-data repository (source: ESPN)](https://github.com/sportsdataverse/wehoop-wbb-data)
- [wehoop-wnba-raw repository (source: ESPN)](https://github.com/sportsdataverse/wehoop-wnba-raw)
- [wehoop-wnba-data repository (source: ESPN)](https://github.com/sportsdataverse/wehoop-wnba-data)
- [wehoop-wnba-stats-raw repository (source: WNBA Stats)](https://github.com/sportsdataverse/wehoop-wnba-stats-raw)
- [ncaa-wbb-hoops-raw repository (source: stats.ncaa.org)](https://github.com/sportsdataverse/ncaa-wbb-hoops-raw)
- [ncaa-wbb-hoops-data repository (source: stats.ncaa.org)](https://github.com/sportsdataverse/ncaa-wbb-hoops-data)

## **Stage inventory**

Every numbered pipeline stage in `python/` (auto-listed; run subsets with the `scripts/*.sh` drivers by number or name):

- `python/wnba_model_01_possessions.py`
- `python/wnba_model_02_rapm.py`
- `python/wnba_model_03_spm.py`
- `python/wnba_model_04_adj_rapm.py`
- `python/wnba_model_05_bpm.py`
- `python/wnba_model_06_war.py`
- `python/wnba_model_07_darko.py`
- `python/wnba_model_08_impact.py`
- `python/wnba_stats_01_standings_creation.py`
- `python/wnba_stats_02_player_season_stats_creation.py`
- `python/wnba_stats_03_team_season_stats_creation.py`
- `python/wnba_stats_04_lineups_creation.py`
- `python/wnba_stats_05_rosters_creation.py`
- `python/wnba_stats_06_coaches_creation.py`
- `python/wnba_stats_07_draft_creation.py`
- `python/wnba_stats_08_schedules_creation.py`
- `python/wnba_stats_09_player_game_logs_creation.py`
- `python/wnba_stats_10_pbp_creation.py`
- `python/wnba_stats_11_game_rosters_creation.py`
- `python/wnba_stats_12_officials_creation.py`
- `python/wnba_stats_13_player_boxscores_creation.py`
- `python/wnba_stats_14_team_boxscores_creation.py`
- `python/wnba_stats_15_shots_creation.py`
- `python/wnba_stats_99_schedule_master_creation.py`

Model release tags published from here: `wnba_player_impact`, `wnba_current_impact`, `wnba_shot_value`, `wnba_playtype_impact`

## **Maintainer setup**

- **Python 3 with [uv](https://docs.astral.sh/uv/).** These are the checks `tests.yml` runs:

  ```sh
  uv sync --frozen --dev
  uv run pytest -q -m "not archive"
  uv run ruff check python tests
  uv run python -m wnba_data_build.docs --check --no-live
  (for f in scripts/*.sh; do bash -n "$f" || exit 1; done)
  ```

- **Secrets (names only):** `SDV_GH_TOKEN` uploads to `sportsdataverse-data` and commits to this repository.
- **The dataset inventory above is generated** by `python -m wnba_data_build.docs`. Don't edit it by hand.
- Contributions are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) has the commit and pull request rules; run the checks above instead of its R package steps.

## **The SportsDataverse**

`wehoop-wnba-stats-data` is part of the [SportsDataverse](https://sportsdataverse.org/), a set of
open-source packages for sports data. It builds the stats.wnba.com tables that `wehoop` and the Python package load.

| Package | Sport / Scope |
|---|---|
| [**cfbfastR**](https://cfbfastR.sportsdataverse.org/) | College football |
| [**hoopR**](https://hoopR.sportsdataverse.org/) | Men's basketball (NBA and NCAA) |
| [**wehoop**](https://wehoop.sportsdataverse.org/) | Women's basketball (WNBA and NCAA) |
| [**fastRhockey**](https://fastRhockey.sportsdataverse.org/) | Hockey (NHL and PWHL) |
| [**baseballr**](https://billpetti.github.io/baseballr/) | Baseball (MLB, MiLB, NCAA) |
| [**softballR**](https://github.com/sportsdataverse/softballR) | College softball |
| [**oddsapiR**](https://oddsapiR.sportsdataverse.org/) | Sports betting odds |
| [**recruitR**](https://recruitR.sportsdataverse.org/) | College football recruiting |
| [**usfootballR**](https://usfootballR.sportsdataverse.org/) | US soccer |
| [**cfbseedR**](https://cfbseedR.sportsdataverse.org/) · [**cfb4th**](https://cfb4th.sportsdataverse.org/) | CFB playoff simulation · fourth-down decisions |
| [**cfbplotR**](https://cfbplotR.sportsdataverse.org/) · [**sdvplotR**](https://sdvplotR.sportsdataverse.org/) · [**sportyR**](https://sportyR.sportsdataverse.org/) | Logos, colors, tables · playing surfaces |
| [**sportsdataverse-R**](https://r.sportsdataverse.org/) | Umbrella R metapackage |
| [**sportsdataverse-py**](https://py.sportsdataverse.org/) · [**sportsdataverse.js**](https://js.sportsdataverse.org/) | Python and Node.js |

See the full ecosystem at [sportsdataverse.org](https://sportsdataverse.org/).

## **Follow [wehoop](https://x.com/wehoop) and the [SportsDataverse](https://x.com/SportsDataverse) on X and star this repo**

[![X Follow](https://img.shields.io/twitter/follow/wehoop?color=blue&label=%40wehoop&logo=x&style=for-the-badge)](https://x.com/wehoop)
[![X Follow](https://img.shields.io/twitter/follow/SportsDataverse?color=blue&label=%40SportsDataverse&logo=x&style=for-the-badge)](https://x.com/SportsDataverse)

[![GitHub stars](https://img.shields.io/github/stars/sportsdataverse/wehoop-wnba-stats-data.svg?color=eee&logo=github&style=for-the-badge&label=Star%20wehoop--wnba--stats--data&maxAge=2592000)](https://github.com/sportsdataverse/wehoop-wnba-stats-data)

## **Our Authors**

- [Saiem Gilani](https://x.com/saiemgilani)
  <a href="https://x.com/saiemgilani" target="blank"><img src="https://img.shields.io/twitter/follow/saiemgilani?color=blue&label=%40saiemgilani&logo=x&style=for-the-badge" alt="@saiemgilani" /></a>
  <a href="https://github.com/saiemgilani" target="blank"><img src="https://img.shields.io/github/followers/saiemgilani?color=eee&logo=Github&style=for-the-badge" alt="@saiemgilani" /></a>

- [Geoffery Hutchinson](https://x.com/hutchngo)
  <a href="https://x.com/hutchngo" target="blank"><img src="https://img.shields.io/twitter/follow/hutchngo?color=blue&label=%40hutchngo&logo=x&style=for-the-badge" alt="@hutchngo" /></a>
  <a href="https://github.com/hutchngo" target="blank"><img src="https://img.shields.io/github/followers/hutchngo?color=eee&logo=Github&style=for-the-badge" alt="@hutchngo" /></a>

## **Code of Conduct**

This project has a [Code of Conduct](CODE_OF_CONDUCT.md). By contributing, you agree to follow it.

## **Citations**

To cite this data in publications, please use:

```bibtex
@misc{wehoop_wnba_stats_data,
  author = {Gilani, Saiem and Hutchinson, Geoffery},
  title = {wehoop-wnba-stats-data: WNBA Stats data for the SportsDataverse},
  url = {https://github.com/sportsdataverse/wehoop-wnba-stats-data},
  year = {2023}
}
```

## **License**

The data in this repository and its releases is licensed under the [Creative Commons Attribution 4.0 International license (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/); see [LICENSE](LICENSE). You may share and adapt SportsDataverse's part of it for any purpose, including commercially, as long as you give credit. Suggested credit: "Data: SportsDataverse (sportsdataverse.org), CC BY 4.0."

The license covers SportsDataverse's rights in the data: how it was collected, cleaned, joined and modeled. It doesn't grant rights a source holds itself, such as league or team names and logos or a provider's own terms, and it doesn't cover betting lines or odds that appear in the data.

How this applies to private research, commercial use and upstream providers' terms: see [DATA-USE.md](https://github.com/sportsdataverse/sportsdataverse-data/blob/main/DATA-USE.md).
