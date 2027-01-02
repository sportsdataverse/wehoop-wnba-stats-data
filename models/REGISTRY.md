# Model registry

One row per model dataset this repo publishes (Track C step 1). Compute-on-
demand model dataset — no fitted booster artifacts; the engines are the same
sdv-py RAPM/adj-RAPM/DARKO machinery behind `nba_player_impact`, fed WNBA
possessions. Each publish writes `wnba_player_impact_card.json`, the metadata
authority. `tests/test_model_registry.py` keeps this table in lockstep.

The release card is canonical: a publish MERGES onto it (`wnba_model_publish card-merge`) —
per-season entries for the seasons it publishes, full-history gates only from a build that
publishes every season (`publish_gates.full_history_gates_as_of`). The nightly's 2021–2026
window build refreshes 2026 only. The merge is read-modify-write on the card, so run one publish per release
tag at a time (stages 10-12 run by hand; nothing schedules them).

| model | artifact(s) | release tag | training data | fitting script | gates at publish | last publish | cadence |
|---|---|---|---|---|---|---|---|
| WNBA player impact (RAPM / adj-RAPM / DARKO-style engines, consolidated) | `wnba_player_impact_{season}.parquet`, 30 seasons + `wnba_player_impact_card.json` + `wnba_player_impact_spm_coefficients.json` (additive sidecar) — **91 assets published; 92 after the next publish** | `wnba_player_impact` | this repo's possessions trees (offline raw store; pre-2005 team logs repaired from player sums — see the 2026-07-28 publish notes) | `wnba_model_publish/builders.py::build_wnba_player_impact` | **five numeric floors, publish-blocking** (`wnba_model_publish/gates.py`; table below) — evaluated on every `impact` invocation, report written into the card sidecar under `publish_gates` | 2026-09-02 | Current season nightly on the droplet — `scripts/nightly_wnba_impact.sh` (parquet+rds+card also committed to `wnba_stats/player_impact/`), cron `30 10 * 5-10 *` ET, which is where the residential IP and the `PROXY_*` pool are. `wnba_models.yml` stays dispatch-only BY DESIGN for backfills (rate-budgeted; stats.wnba.com hangs on datacenter IPs; `dry_run` defaults true) |
| WNBA current impact (box prior v2 plus a Kalman-filtered deviation, the NBA's BB-D39 with WNBA-fitted SDs; NM-0407) | `wnba_current_impact_{season}.parquet` (+ `.rds`, `.csv`), 2007-2026: one row per player and weekly `as_of`; zero is league average (each date averages zero over the possessions of the 365 days before it) | `wnba_current_impact` | this repo's possessions + the committed raw store's `leaguegamelog` (box lines, dates), `playerindex` and `leaguedashplayerbiostats`; per-season box prior models in `models/box_prior_v2.json` (exported from sdv-py `tools/fit_box_prior_v2.py --league wnba` by `scripts/export_box_prior_models.py`) | `wnba_model_publish/current_impact.py::build_wnba_current_impact`; filter SDs fit in sdv-py (`tools/fit_current_impact.py --league wnba`, `sportsdataverse.wnba.wnba_current_impact`) | none at publish: the model's gate is sdv-py's (`tests/tools/test_fit_wnba_current_impact.py`: +7.77 bp over the season-to-date rating on 2014-2026); the build refuses a stale player log | 2026-12-13 | daily in season (after each successful daily compile, May-October): `.github/workflows/daily_wnba_current_impact.yml` publishes the current season and commits its parquet to `wnba_stats/current_impact/parquet`; a full rebuild by hand (`scripts/wnba_models.sh 09`) |
| WNBA shot value (zone model: each field goal's expected points from its zone's league make rate that season; sdv-py `wnba_shot_value`) | `wnba_shot_value_players_{season}` and `wnba_shot_value_teams_{season}` (parquet, `.rds`, `.csv`), 1997-2026, plus `wnba_shot_value_card.json` | `wnba_shot_value` | this repo's committed `wnba_stats/shots` (the `wnba_stats_shots` release), regular season; zones derived from `x_legacy` / `y_legacy` (`shot_value.py::zone_triple`, fitted to stats.wnba.com's `shotchartleaguewide` cell counts: 0.9-1.8% of a season's shots in another cell since 2001, 2.5-4.0% in 1997-2000, per `scripts/check_shot_zones.py`; 2008 and 2024 gated in the tests; through 2010 about a fifth of shots have no location and form their own `Unlocated` cell) | `wnba_model_publish/shot_value.py::build_wnba_shot_value` (sdv-py `score_shot_xpoints`, `shooter_talent`, `shot_selection_quality`; no WNBA booster: it failed the walk-forward gates; `talent_pct` uses sdv-py's unfitted k=60 placeholder shrinkage; point estimates only, no standard errors) | the build's guards: observed equals expected FG% to 1e-9, no null zone make rate, no null or non-finite float; a season under 80 shooters is not written (observed minimum 95, 1997) | never | by hand (`scripts/wnba_models.sh 10`) |
| WNBA playtype impact (matchup defensive RAPM; sdv-py `wnba_matchup_drapm`) | `wnba_playtype_impact_matchup_drapm_{season}` (parquet, `.rds`, `.csv`), 2023-2026, plus `wnba_playtype_impact_card.json` | `wnba_playtype_impact` | this repo's committed `wnba_stats/matchups` regular-season totals (the `wnba_stats_matchups` release; stats.wnba.com `leagueseasonmatchups` starts in 2023) | `wnba_model_publish/playtype_impact.py::build_wnba_playtype_impact` (sdv-py `wnba_matchup_drapm`, fed through its `matchups=` hook; point estimates only, no standard error). Foul drawing and expected turnovers are dropped for the WNBA (owner decision 2026-12-13): both need a Synergy play-type mix, and stats.wnba.com `synergyplaytypes` returns 0 rows, so there is no Synergy mix | the build's guards: a defender rated twice or a null or non-finite float raises; a season rating under 100 defenders is not written (observed 115-155) | never | by hand (`scripts/wnba_models.sh 11`) |
| WNBA stints, lineup units and on/off per game (stage 12: player stints, every group of two to five teammates, team numbers with each player on and off) | `wnba_game_stints_{season}`, `wnba_game_units_{season}` (no csv), `wnba_game_on_off_{season}`, parquet + rds + csv, 1997 on; one `{tag}_card.json` per tag; release-only | `wnba_game_stints`, `wnba_game_units`, `wnba_game_on_off` | the published play-by-play, lineups, possessions and schedule releases, no fitted model | `wnba_model_publish game-stints` (`python/wnba_model_12_game_stints.py`) | no null or duplicate key; every finished game with play-by-play in all three tables; a finished game other than preseason or All-Star without play-by-play after 3 days fails, except 1029800096 and 1020600130 (empty at the source); share of team-games off the official final score within `LIMITS` (2019 on: 0.3%, on/off 0.1% of games; larger for 1997-2018); no stint outside its period's clock; a game without a clock fails; a period nobody played is dropped and listed on the card (`periods_not_played`). All 30 seasons pass (measured 2026-12-26) | first publish approved 2026-12-26; `built_at` on each card has the last one | by hand: `.github/workflows/wnba_game_stints.yml` (`dry_run` defaults true) |

Box prior without height (`models/box_prior_v2_height_free.json`; read only when `SDV_BOX_PRIOR_HEIGHT_FREE=1`): the
same walk-forward models, 1997-2027, fitted without `height_rel` and `position_c` (age and the box rates stay). NOT
published: with the variable set, `impact` and `current-impact` build only and mark their folder, and the CLI refuses to
upload with the variable set or from a marked folder. `impact` and `upload` publish by default here, so with the variable
set they run only with `--dry-run`. Fitted 2027-01-02 on that day's possessions with sportsdataverse-py
`tools/fit_box_prior_v2.py --league wnba --height-free`, then
`scripts/export_box_prior_models.py OUT --next 2027 --dest` this file, run with a sportsdataverse that has
`train_box_prior(features=)`. Measured that day on 1998-2026, fixed penalty, height-free less a same-day fit with
height: held-out error -0.009 hundredths of a percent (SE 0.034) on the player folds and +0.005 (SE 0.086) on the
chronological split; `reml_rapm` of players with 1,000+ possessions, 2022-2026, correlates 0.9954 to 0.9983 and moves
0.12 to 0.17 on average, 0.86 at most. Against the published column, which is fitted on earlier possessions: 0.9953 to
0.9979, 0.13 to 0.17 on average, 0.72 at most. Publishing it needs an owner decision and a republish of every season;
the daily current rating's filter constants were not refit for it.

Known data caveats (inherited, recorded so nobody rediscovers them):
- `gamerotation` was captured for only 27/220 games in 2010 → pre-~2015
  lineups sparse by design (a `-raw` sweep decision).
- Pre-2005 WNBA team logs were garbage upstream and are repaired from player
  sums in the build.

## Publish floors (`wnba_model_publish/gates.py`)

Every floor sits strictly BELOW the value observed on the 2026-07-29 published
release across all 30 seasons (1997–2026), measured 2026-09-01 with

```sh
python -m wnba_model_publish gates --from-release --json-out gates.json
```

Floors were **re-measured on WNBA data, not inherited from the NBA twin**: a
~40-game season leaves far less signal in each RAPM fit, and the forward
floors land at roughly half the NBA's as a result. A floor is a regression
detector, not a target: **never lower one to make a publish pass** — debug the
build, and a re-derivation must record the new observation beside the constant.

| gate | floor | observed (min across seasons) | NBA twin's floor | what it catches |
|---|---:|---:|---:|---|
| `rs_rows_min` | 80 | 98 (1997, the 28-game inaugural season) | 400 | a season that silently lost its population |
| `r_rapm_adj_min` | 0.65 | 0.751 (2023) | 0.75 | the SPM prior overwriting RAPM instead of shrinking it |
| `r_spm_rapm_min` | 0.30 (possession-weighted Pearson, `off_poss + def_poss`, since 2026-11-25; 0.18 unweighted before) | 0.392 weighted (2004) on the release it replaced; 0.237 (2026) unweighted | 0.35 | SPM no longer fitting the target it was trained on |
| `r_rapm_yoy_min` | 0.10 | 0.146 (2004) | 0.24 | the panel losing player-level persistence |
| `r_darko_fwd_min` | 0.05 | 0.080 (2004) | 0.20 | the projection decoupling from next-season RAPM |

**No oracle gates here, deliberately.** The NBA twin also gates concurrent
validity against published Ryan Davis RAPM / Dunks & Threes EPM CSVs; no
comparable public WNBA player-impact metric is available to this repo, so
rather than ship an always-SKIPPED gate that could be mistaken for coverage,
the family is absent and the five internal floors carry the publish decision.
(The pre-2026-09-01 registry and writeup claimed these engines were
proxy-validated against oracle CSVs "beating the minutes baseline ~10%" — that
was inherited from the NBA twin and never held for the WNBA.)

## Operability (Track C steps 2–6)

- `models/manifest.yaml` — single home for the model/stage list (guarded by `tests/test_model_manifest.py`).
- One model = one numbered pipeline, flat in `python/` beside the data stages; run subsets with `scripts/wnba_models.sh`.
- Compute-on-demand / enrichment surfaces: no fitted artifacts to commit, no fingerprint skip (living upstream inputs), card sidecars carry per-publish metadata.
- Additive artifact (2026-09-01): `wnba_player_impact_spm_coefficients.json` — one record per season with the fitted offense/defense SPM coefficient vectors, feature names, the fit population's feature SDs, and the train-time fit metrics. Written by the build; rebuildable from published seasons + the committed raw store with `python -m wnba_model_publish spm-coefficients --seasons 1997:2026 --raw-store-dir <wehoop-wnba-stats-raw>/wnba_stats/json --out docs/models` (offline by contract — a store miss raises rather than falling through to stats.wnba.com). **The release asset is canonical: one record per PUBLISHED season**, each the fit behind that season's published `spm`. Every publish path overlays only the seasons it publishes onto the sidecar already on the release (`spm-merge`; the `impact` CLI does it before its json upload, the nightly runs `spm-merge --seasons <current>`). Until 2026-10-12 the nightly uploaded its build's sidecar as-is, replacing the 1997–2025 history with the 2021–2026 warm-up window; restored that day from the `spm-coefficients` refit (reproduces every published `spm` to ≤1.2e-14).
- Engine individualization (2026-09-01): stages `wnba_model_01_possessions` … `wnba_model_07_darko` run ONE engine each with parquet handoffs (`build_out/impact_engines/`); `wnba_model_08_impact` is the consolidated build+publish and remains the production path.
