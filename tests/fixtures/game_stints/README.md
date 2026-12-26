# game_stints fixture

Three WNBA regular-season games of 2026 (`1022600001`, `1022600121`, `1022600281`), every row, cut from the
release files on 2026-12-25. Real rows, no edits.

| file | release |
|---|---|
| `play_by_play`, `lineups`, `possessions`, `schedule` | what `wnba_model_publish.game_stints.load_inputs(2026)` reads |
| `player_box` | `wnba_stats_player_boxscores`: the official box score, 15 stat columns |

`blank_period_play_by_play` and `blank_period_schedule` (cut 2026-12-26 from the same two releases, every row, no edits) are
`1020300120` (2003), whose feed opens with a blank row in a period 0.
