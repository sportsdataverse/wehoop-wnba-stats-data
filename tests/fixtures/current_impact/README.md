# WNBA current-impact build fixture (NM-0407)

Real WNBA data for `tests/test_current_impact.py`. Nothing is synthetic or edited: rows are only filtered
(the raw JSON keeps its own format and headers) and possession columns only dropped. Rebuild with
`make_fixture.py` (its docstring) from wehoop-wnba-stats-raw at `2f3e73fbff` and this repo's
`wnba_stats/possessions/parquet` at `8ec9d5f1a3`.

| Path | What |
|---|---|
| `raw/leaguegamelog/{2013,2014,2015}/regular-season{,_p}.json` | Team and player game logs of 2013-09-08..15 (the end of 2013, the filter's lead-in season), 2014-08-10..17 (the end of 2014) and 2015-06-05..18 (the first two weeks of 2015; the last game day in it is June 16). |
| `raw/playerindex/{2014,2015}.json`, `raw/leaguedashplayerbiostats/{2014,2015}/regular-season_totals.json` | Those seasons' rows for the players in the logs above. |
| `possessions/wnba_possessions_{2013,2014,2015}.parquet` | The possessions of those games (zstd 19). Cols: `game_id, offense_team_id, defense_team_id, points, off_player_1..5, def_player_1..5`. |
| `d38_fit_features_priors.parquet` | 560 rows: the box-prior features and the priors sdv-py `tools/fit_box_prior_v2.py --league wnba` wrote for 2004 (a leave-season-out model), 2015 and 2026 (`feat_{yr}` joined to `prior_{yr}` on `player_id`), which `models/box_prior_v2.json` must reproduce. Copied from that run's directory (sdv-py's committed fixture `tests/fixtures/wnba_box_prior_v2` is its gate); `make_fixture.py` does not build it. |
