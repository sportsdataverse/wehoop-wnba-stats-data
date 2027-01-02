# `lineups`

WNBA Stats Lineups from wehoop data repository — `leaguedashlineups` (season-level).

| | |
|---|---|
| **Builder** | [`python/wnba_stats_04_lineups_creation.py`](../../python/wnba_stats_04_lineups_creation.py) |
| **Release tag** | [`wnba_stats_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_lineups) |
| **File stem** | `lineups_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | 2026-12-23 (newest release asset) |
| **Tag created** | 2026-05-11 |
| **Release assets** | 8 |

## Automation

`.github/workflows/daily_wnba_stats.yml` — nightly build + publish from the raw store (capture runs in `wehoop-wnba-stats-raw`; this repo makes no stats.wnba.com calls; draft additionally refreshes annually via `annual_wnba_stats_draft.yml`). Runs `scripts/daily_wnba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `group_set` | String |  |
| `group_id` | String |  |
| `group_name` | String |  |
| `team_id` | Int64 | stats.wnba.com team id (e.g. 1611661313 = New York Liberty). |
| `team_abbreviation` | String | Three-letter team code ("NYL"). |
| `gp` | Int64 |  |
| `w` | Int64 |  |
| `l` | Int64 |  |
| `w_pct` | Float64 |  |
| `min` | Float64 | Team (or player) minutes in the log row. |
| `e_off_rating` | Float64 |  |
| `off_rating` | Float64 |  |
| `e_def_rating` | Float64 |  |
| `def_rating` | Float64 |  |
| `e_net_rating` | Float64 |  |
| `net_rating` | Float64 |  |
| `ast_pct` | Float64 |  |
| `ast_to` | Float64 |  |
| `ast_ratio` | Float64 |  |
| `oreb_pct` | Float64 |  |
| `dreb_pct` | Float64 |  |
| `reb_pct` | Float64 |  |
| `tm_tov_pct` | Float64 |  |
| `efg_pct` | Float64 | Effective field-goal percentage, (FGM + 0.5 * 3PM) / FGA, as a fraction. |
| `ts_pct` | Float64 |  |
| `e_pace` | Float64 |  |
| `pace` | Float64 | On team_strength, possessions per 40 minutes, computed from the v3 possessions and their game clock. Elsewhere stats.wnba.com's own PACE, which is per 48 minutes (pace_per40 is its 40-minute rate). |
| `pace_per40` | Float64 |  |
| `poss` | Int64 | Possessions. On team_strength, the team's offensive possessions counted from the v3 possession rows; elsewhere stats.wnba.com's own count. |
| `pie` | Float64 |  |
| `gp_rank` | Int64 |  |
| `w_rank` | Int64 |  |
| `l_rank` | Int64 |  |
| `w_pct_rank` | Int64 |  |
| `min_rank` | Int64 |  |
| `off_rating_rank` | Int64 |  |
| `def_rating_rank` | Int64 |  |
| `net_rating_rank` | Int64 |  |
| `ast_pct_rank` | Int64 |  |
| `ast_to_rank` | Int64 |  |
| `ast_ratio_rank` | Int64 |  |
| `oreb_pct_rank` | Int64 |  |
| `dreb_pct_rank` | Int64 |  |
| `reb_pct_rank` | Int64 |  |
| `tm_tov_pct_rank` | Int64 |  |
| `efg_pct_rank` | Int64 | Rank of efg_pct within the season, 1 = best. On team_strength, among teams with at least half the most games played and efg_pct_n of at least 750; elsewhere stats.wnba.com's own rank. |
| `ts_pct_rank` | Int64 |  |
| `pace_rank` | Int64 | Rank of pace within the season, 1 = fastest. On team_strength, among teams with at least half the most games played and pace_n of at least 7; elsewhere stats.wnba.com's own rank. |
| `pie_rank` | Int64 |  |
| `sum_time_played` | Int64 |  |
| `season` | Int64 | Season the row belongs to, as a BARE calendar year ("2023") — the WNBA season fits one calendar year, unlike the NBA span form. |
| `season_type` | String | First underscore-separated field of the raw capture's filename, which for a season-type-partitioned endpoint IS the season type: "regular-season" or "playoffs" (lower-case and hyphenated, not "Regular Season"). Empty on rosters and coaches, which are captured per TEAM and have no season type; copies downloaded before December 28, 2026 repeat team_id here, see those pages. |
| `measure_type` | String | Grain marker of the mixed leaguegamelog capture: "p" marks player game-log rows; the per-team rows come from a capture with no measure suffix and so carry NULL here, not "t". Filter on player_id.is_not_null() rather than on this column if you want player rows only. |
| `per_mode` | String |  |
| `fgm` | Float64 | Field goals made. |
| `fga` | Float64 | Field goals attempted. |
| `fg_pct` | Float64 | Field-goal percentage (0-1). |
| `fg3m` | Float64 | Three-point field goals made. |
| `fg3a` | Float64 | Three-point field goals attempted. |
| `fg3_pct` | Float64 | Three-point percentage (0-1). |
| `ftm` | Float64 | Free throws made. |
| `fta` | Float64 | Free throws attempted. |
| `ft_pct` | Float64 | Free-throw percentage (0-1). |
| `oreb` | Float64 | Offensive rebounds. |
| `dreb` | Float64 | Defensive rebounds. |
| `reb` | Float64 | Total rebounds. |
| `ast` | Float64 | Assists. |
| `tov` | Float64 | Turnovers. |
| `stl` | Float64 | Steals. |
| `blk` | Float64 | Blocks. |
| `blka` | Float64 |  |
| `pf` | Float64 | Personal fouls. |
| `pfd` | Float64 |  |
| `pts` | Float64 | Points. |
| `plus_minus` | Float64 | Point differential while on the floor (player rows) or final margin (team rows). |
| `fgm_rank` | Int64 |  |
| `fga_rank` | Int64 |  |
| `fg_pct_rank` | Int64 |  |
| `fg3m_rank` | Int64 |  |
| `fg3a_rank` | Int64 |  |
| `fg3_pct_rank` | Int64 |  |
| `ftm_rank` | Int64 |  |
| `fta_rank` | Int64 |  |
| `ft_pct_rank` | Int64 |  |
| `oreb_rank` | Int64 |  |
| `dreb_rank` | Int64 |  |
| `reb_rank` | Int64 |  |
| `ast_rank` | Int64 |  |
| `tov_rank` | Int64 |  |
| `stl_rank` | Int64 |  |
| `blk_rank` | Int64 |  |
| `blka_rank` | Int64 |  |
| `pf_rank` | Int64 |  |
| `pfd_rank` | Int64 |  |
| `pts_rank` | Int64 |  |
| `plus_minus_rank` | Int64 |  |
| `pts_off_tov` | Float64 |  |
| `pts_2nd_chance` | Float64 |  |
| `pts_fb` | Float64 |  |
| `pts_paint` | Float64 |  |
| `opp_pts_off_tov` | Float64 |  |
| `opp_pts_2nd_chance` | Float64 |  |
| `opp_pts_fb` | Float64 |  |
| `opp_pts_paint` | Float64 |  |
| `pts_off_tov_rank` | Int64 |  |
| `pts_2nd_chance_rank` | Int64 |  |
| `pts_fb_rank` | Int64 |  |
| `pts_paint_rank` | Int64 |  |
| `opp_pts_off_tov_rank` | Int64 |  |
| `opp_pts_2nd_chance_rank` | Int64 |  |
| `opp_pts_fb_rank` | Int64 |  |
| `opp_pts_paint_rank` | Int64 |  |
| `opp_fgm` | Float64 |  |
| `opp_fga` | Float64 |  |
| `opp_fg_pct` | Float64 |  |
| `opp_fg3m` | Float64 |  |
| `opp_fg3a` | Float64 |  |
| `opp_fg3_pct` | Float64 |  |
| `opp_ftm` | Float64 |  |
| `opp_fta` | Float64 |  |
| `opp_ft_pct` | Float64 |  |
| `opp_oreb` | Float64 |  |
| `opp_dreb` | Float64 |  |
| `opp_reb` | Float64 |  |
| `opp_ast` | Float64 |  |
| `opp_tov` | Float64 |  |
| `opp_stl` | Float64 |  |
| `opp_blk` | Float64 |  |
| `opp_blka` | Float64 |  |
| `opp_pf` | Float64 |  |
| `opp_pfd` | Float64 |  |
| `opp_pts` | Float64 | Points scored by the opponent. On team_strength, over the team's defensive possessions. |
| `opp_fgm_rank` | Int64 |  |
| `opp_fga_rank` | Int64 |  |
| `opp_fg_pct_rank` | Int64 |  |
| `opp_fg3m_rank` | Int64 |  |
| `opp_fg3a_rank` | Int64 |  |
| `opp_fg3_pct_rank` | Int64 |  |
| `opp_ftm_rank` | Int64 |  |
| `opp_fta_rank` | Int64 |  |
| `opp_ft_pct_rank` | Int64 |  |
| `opp_oreb_rank` | Int64 |  |
| `opp_dreb_rank` | Int64 |  |
| `opp_reb_rank` | Int64 |  |
| `opp_ast_rank` | Int64 |  |
| `opp_tov_rank` | Int64 |  |
| `opp_stl_rank` | Int64 |  |
| `opp_blk_rank` | Int64 |  |
| `opp_blka_rank` | Int64 |  |
| `opp_pf_rank` | Int64 |  |
| `opp_pfd_rank` | Int64 |  |
| `opp_pts_rank` | Int64 |  |
| `pct_fga_2pt` | Float64 |  |
| `pct_fga_3pt` | Float64 |  |
| `pct_pts_2pt` | Float64 |  |
| `pct_pts_2pt_mr` | Float64 |  |
| `pct_pts_3pt` | Float64 |  |
| `pct_pts_fb` | Float64 |  |
| `pct_pts_ft` | Float64 |  |
| `pct_pts_off_tov` | Float64 |  |
| `pct_pts_paint` | Float64 |  |
| `pct_ast_2pm` | Float64 |  |
| `pct_uast_2pm` | Float64 |  |
| `pct_ast_3pm` | Float64 |  |
| `pct_uast_3pm` | Float64 |  |
| `pct_ast_fgm` | Float64 |  |
| `pct_uast_fgm` | Float64 |  |
| `pct_fga_2pt_rank` | Int64 |  |
| `pct_fga_3pt_rank` | Int64 |  |
| `pct_pts_2pt_rank` | Int64 |  |
| `pct_pts_2pt_mr_rank` | Int64 |  |
| `pct_pts_3pt_rank` | Int64 |  |
| `pct_pts_fb_rank` | Int64 |  |
| `pct_pts_ft_rank` | Int64 |  |
| `pct_pts_off_tov_rank` | Int64 |  |
| `pct_pts_paint_rank` | Int64 |  |
| `pct_ast_2pm_rank` | Int64 |  |
| `pct_uast_2pm_rank` | Int64 |  |
| `pct_ast_3pm_rank` | Int64 |  |
| `pct_uast_3pm_rank` | Int64 |  |
| `pct_ast_fgm_rank` | Int64 |  |
| `pct_uast_fgm_rank` | Int64 |  |

## Coverage

_Coverage is tracked per release asset on [`wnba_stats_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_lineups)._
