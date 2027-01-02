# CLAUDE.md — wehoop-wnba-stats-data

Parser + release uploader for the **WNBA Stats API** (`stats.wnba.com`, the
official NBA-Stats-style tracking/advanced endpoints — distinct upstream from
the ESPN-sourced `wehoop-wnba-data`). Compiles per-season artifacts and
uploads them to `sportsdataverse-data` release tags that `wehoop`'s
`load_wnba_stats_*()` loaders read.

> **Producer is Python (`python/wnba_data_build/`); this repo does not scrape.**
> Capture lives in the sibling **`wehoop-wnba-stats-raw`**, which holds a full
> 1997–2026 raw store (`wnba_stats/json/{endpoint}/{season}/`). Two claims that
> were true once and are now false: that this is "the R-side parser", and that
> the raw sibling "ships no scraper".
>
> **The R stage scripts and both R processors were deleted** when the Python
> producer took over — `R/wnba_stats_01_pbp.R` … `10_officials.R`,
> `scripts/daily_wnba_stats_R_processor.sh`,
> `scripts/annual_wnba_stats_draft_R_processor.sh`. `R/` retains three helpers
> (`utils.R`, `manifest_upload_helper.R`, `minify_json_folders.R`).

`DESCRIPTION`: package `wehoop.wnbastats` (≠ repo name; namespace string used in
logs — don't rename one without the other), CC BY 4.0. Vestigial: not a CRAN
package and no longer an R pipeline; treat it as a dependency manifest for the
remaining helpers.

## sportsdataverse SPM default (2026-11-26)

`train_spm`'s default is the published equal-weight fit (`SPM_ALPHA` 100, adjusted-RAPM prior scale 2). From
sportsdataverse-py #1331 (`eb8cf71`) on, a rebuild on any later lock reproduces the published `spm` / `adj_rapm`.
Rebuilding NBA and WNBA 2024-2025 from the raw store matched the release to 1e-13. The normal lock bumps can move
past `d192fe2` again. The minute-weighted SPM (#1309) is opt-in only:
`train_spm(..., weight="min", alpha=SPM_ALPHA_WEIGHTED)` with `ADJ_RAPM_PRIOR_SCALE_WEIGHTED`. It is not
published, because it fails the NBA `r_rapm_adj_min` publish floor. Do not switch the producers to it without an
owner decision and a full republish of every season. Record: ClaudeCowork `notes/2026-11-25-spm-retrain.md`
(ACC-2026-0001).

## Commands
```sh
bash scripts/daily_wnba_stats_python_processor.sh -s 2025 -e 2025   # daily entry
python -m wnba_data_build --root <wehoop-wnba-stats-raw> \
    --seasons 2025 --out wnba_stats --publish                       # direct
python -m wnba_data_build --root <...> --seasons 2025 --out wnba_stats
                                                     # omit --publish = dry run
bash scripts/leaguedash_backfill.sh                  # league-dash cube, BUILD-ONLY
bash scripts/leaguedash_backfill.sh -s 2026 -e 2026 -n   # ...plan uploads, upload nothing
python -m wnba_data_build.leaguedash_cli --seasons 2026 --publish   # publish (deliberate)
python -m wnba_data_build.matchups_cli --root <raw json>     # wnba_stats_matchups, BUILD-ONLY
bash scripts/backfill_historical_seasons.sh          # raw-backed families, all seasons
bash scripts/run_v3_backfill.sh -s 1997 -e 2026      # Program V v3 backfill (resumable)
bash scripts/run_v3_cutover.sh -s 1997 -e 2026       # D26d cutover -- DRY RUN by default
#   Rebuilding finished WNBA seasons: .github/workflows/wnba_v3_rebuild.yml (by hand, dry run by default). It uploads the play-by-play,
#   possessions and lineups only when every season built, passed the gate (known findings: ops/v3_cutover_allowlist.txt) and equals
#   ops/v3_rebuild_fingerprints.json, the reviewed test build. For a new rebuild: test-build with v3_backfill, compare with the published
#   files, then record it with `python -m wnba_data_build.v3_fingerprint -s 1997 -e 2026 --staging DIR --write ops/v3_rebuild_fingerprints.json`.
bash scripts/nightly_wnba_season_refresh.sh          # droplet cron: current-season v3 + leaguedash publish
bash scripts/nightly_wnba_season_refresh.sh 2026 -n  # ...build + gate + plan, upload nothing
python -m wnba_data_build.manifest check              # do the tags' manifests match their assets?
python -m wnba_data_build.manifest build --tags wnba_stats_shots --publish  # refresh one
Rscript ops/init/0000_create_wehoop_releases_init.R  # one-off: create release tags
Rscript ops/init/0001_push_existing_release_data.R   # one-off: re-push on-disk artifacts
```
Seasons are **calendar years** here (no October rollover — the NBA sibling's
end-year span convention does not apply).

**Backfill scripts build; they do not publish.** `leaguedash_backfill.sh` and
`backfill_historical_seasons.sh` both write under `build_out/` and have **no
upload path at all** -- `leaguedash_backfill.sh` rejects `-p` with exit 2, and
`-n` plans a publish without uploading. Publishing is a deliberate, separate
invocation of the builder module with `--publish`. `leaguedash_backfill.sh` previously passed `--publish`
unconditionally, leaving a live release one stray invocation away from a
rewrite — the same hazard as the R creation stages that overwrote three WNBA
2025 tags.

**Uploading season assets does NOT refresh the tag's manifest.** Each tag carries
a `<tag>_in_data_repo.csv` (`season`, `row_count`, `generated_at_utc`,
`source_endpoint`) that `wehoop::load_wnba_stats_*_manifest()` reads to discover
which seasons are published. It was written by the R chain
(`R/manifest_upload_helper.R`); `publish.upload_artifacts` — what every Python
build and backfill goes through — never carried that step over. On 2026-08-13
that gap was found holding seven tags' full history behind a **one-row** manifest
dated 2026-05-30, understating coverage by up to 29 seasons.

Publishing stays upload-only, so the manifest is a **separate deliberate
invocation** of `wnba_data_build.manifest build --publish`. What is automatic is
the *detection*: both CLIs run the read-only `check_tags()` after uploading and
**exit 1** when a tag's asset seasons and its manifest disagree. Rows are derived
from what is actually on the tag (asset list + each parquet's footer + GitHub's
`updatedAt`), never from a local build dir, and `source_endpoint` is inherited
verbatim from the published manifest so a rebuild never invents provenance.

**`rolling_windows` is stage 16, derived from the committed `shots` tree** (F3b-T3,
2026-10-01). sdv-py's `shot_events` + `rolling_windows`: every shooter's last 50 /
200 field-goal (`fga`) and three-point (`fg3a`) attempts against the window before,
the window entering the season and the career before it; regular season + playoffs
via `build.with_season_type_id` (the game id's type digit, `game_id[2]` -- shared
with `metric_curves`); ids as TEXT with `id_source = "wnba_stats"`; calendar-year
seasons in and out. Windows cross seasons, so a build reads the season's shots (this
run's frame, else `{--base}/shots/parquet/shots_{Y}.parquet`) PLUS every earlier
committed shots season since 1997, for that season's shooters only (cannot change a
row; `tests/test_rolling_windows.py` pins it against the full league). **Dates come
from the committed master PLUS this season's `schedules`** (this run's stage-08
frame, else the committed `wnba_stats_schedule_{Y}`): the master is unioned at the
END of a run from the leaguegamelog schedules, so it never holds the games a run
builds for the first time, and `shot_events` refuses an undated game. A backfill
season needs every earlier season's shots committed first. Publishes to
`wnba_stats_rolling_windows`; like `metric_curves`, its manifest must be built right
after the first publish (`manifest build --tags wnba_stats_rolling_windows --publish`).

**`metric_curves` is stage 17, derived from the committed `shots` tree** (F4-T4,
2026-10-01). sdv-py's
`sportsdataverse.analytics.metric_curves` over one season's shots: FG% by shot distance for
the league, every team and every shooter, 1-ft bins to 35 ft then 35-50 and 50-95,
regular season + playoffs (`season_type_id` 2/4). The WNBA shots carry NO
`season_type_id` column (the NBA twin stamps one), so the builder derives it from
the game id's type digit, exactly as the NBA builder does; every committed season
holds only 2 and 4. Ids are TEXT with `id_source = "wnba_stats"` (the cross-league
contract; `MetricCurves` is the one model exempt from the Int64-id test). In the
daily run it derives from the shots frame the SAME invocation just built; a
standalone run (`--datasets metric_curves`) reads `{--base}/shots/parquet/shots_{Y}.parquet`
(default `wnba_stats`, relative to the repo root) and needs no raw store. Publishes
to `wnba_stats_metric_curves` (`metric_curves_{Y}.parquet` + rds + csv; the tag body
is `datasets.RELEASE_NOTES`) and commits `wnba_stats/metric_curves/parquet/` through
the processor's generic sync loop -- no driver change. **The tag's manifest must be
built right after its first publish** (`python -m wnba_data_build.manifest build
--tags wnba_stats_metric_curves --publish`; `_NEW_TAG_ENDPOINTS` carries its
`source_endpoint`): until it exists, every `--publish` run that touches the tag
exits 4 on the manifest check and the daily processor skips that season's tree
commit. No wehoop/sdv-py loader yet (`PKG_FUNCTION` unlisted).

**`team_strength` is stage 20, derived from the committed v3 possessions + schedules.**
sdv-py's `nba_team_strength_from_frames` over `wnba_stats/possessions/parquet/wnba_possessions_{E}.parquet`
and `wnba_stats/schedules/parquet/wnba_schedule_{E}.parquet`: one row per (season, team), regular
season only, 77 columns (adjusted ratings, SOS, SOV, pace, four factors, each with
`_rank` / `_pct` / `_n`). It never reads the raw store. `nightly_wnba_season_refresh.sh` rebuilds and
publishes it right after the v3 files land; nothing else does. A run that names no dataset
(the daily compile) leaves it out (`datasets.NIGHTLY_ONLY`), because publishing follows every
build and one raise would upload nothing for that season. A season with no possessions from a
played regular-season game yet is skipped. Wins and losses match `wnba_stats/standings` for 2026, the one
season committed.
**Nightly team strength is enabled.** The first backfill is committed under
`wnba_stats/team_strength/parquet/`. The nightly refresh builds the current season from
the updated possessions and schedules. It skips this step if the directory has no committed Parquet files.

**Backfill from the release files, not this tree:** pass `--base <dir>` holding
`possessions/parquet/` and `schedules/parquet/` downloaded from the release, and an empty `--out`
(a publish uploads whatever it finds there). The tree's past
seasons predate the 2026-12-11 release rebuild and count missed free throws as made, up to 9%
too many points; sdv-py raises on 23 of the 30 (every season 1997-2016, 2018, 2019, 2021).
**First publish:** the tag has no manifest yet, so a complete upload exits 4 by design; 1
means a file failed, so rerun before going on. Publish the backfill by hand and run
`python -m wnba_data_build.manifest build --tags wnba_stats_team_strength --publish` in the
same sitting. Every new season trips the same check once: the nightly still uploads it and copies it
into the tree, but ends rc=1 until the manifest is rebuilt.
Tag `wnba_stats_team_strength`.

**The league office's files are stages 21-22** (`referee_assignments`, `injury_report`; tags
`wnba_stats_{referee_assignments,injury_report}`, floors 2018 and 2026). Each reads one raw file per date
from wehoop-wnba-stats-raw (`official_nba_referee_assignments/{Y}/`, `injury_report/{Y}/`) and joins it to
the schedule master plus the run's own `schedules` frame, because the master is refreshed after the build.
They are the twins of hoopR-nba-stats-data's stages 34 and 19: same columns and id matching, so change one
side only together with the other. `injury_report` takes player ids from the run's `player_boxscores` and
`rosters`. Both build in the daily run. A listed file that cannot be read raises, and a new season trips the
manifest check once (see stage 20).

**Inside the Game is stages 18-19** (`shot_quality`, `gravity`): stats.wnba.com
`shotqualityleaders` / `gravityleaders` (LeagueID 10), flat `{params, <rows>: [...]}`
payloads read from `{endpoint}/{year}/{regular-season,playoffs}.json` and built by
`wnba_data_build/inside_the_game.py`. It is the twin of hoopR-nba-stats-data's
`reshape/inside_the_game.py`: same snake_case columns, `season_type` slugs and Int64
ids, so sdv-db serves both leagues from one model -- change a name here only together
with the NBA side and sdv-db. `first_season=2025` (2024 answers HTTP 500). Publishes to
`wnba_stats_{shot_quality,gravity}` (`<key>_{Y}.parquet` + rds + csv); like
`metric_curves`, each tag's manifest must be built right after its first publish
(`python -m wnba_data_build.manifest build --tags wnba_stats_shot_quality
wnba_stats_gravity --publish`). No loader yet (`PKG_FUNCTION` unlisted).
A capture the builder cannot read (unparseable, an error envelope, an unknown variant, a
lost id column) raises and halts that season's run: a failed run is recoverable, a
release quietly missing a season type is not.

**`matchups_cli` compiles `wnba_stats_matchups`** (`leagueseasonmatchups`, the
player-vs-player season pair table; port of the NBA sibling's `matchups_cli`, same
endpoint-prefixed asset names). Standalone like `leaguedash_cli`: builds into
`build_out/matchups/` and uploads only with `--publish`; needs a LOCAL `--root`.
**Its `leagueseasonmatchups_playoffs_*` assets are DERIVED** from the season's playoff
`boxscorematchupsv3` games (`104…`): stats.wnba.com returns no playoff rows for that
endpoint, and summing the `102…` games reproduces the official regular-season pair
table (exact 2025-2026; 2024 one pair short; 2023 30 pairs short, where a few tracked
games are empty in the raw capture). A real non-empty playoffs payload always wins.
Rows exist 2023-2026 only. The raw store has no `matchupsrollup`.
**2026 is partial upstream, not a capture bug.** Every 2026 playoff game and 111 of 330
regular-season games (`1022600077`, `1022600154`, and every game from `1022600222` to
`1022600330`) are empty envelopes. A fresh fetch on 2026-11-20 was still empty, while
`1022600221` and 2025 games return players. So 2026 has no playoffs asset, and its
regular-season asset covers only about the first two-thirds of the season. The official
season table lacks the same games, which is why parity is still exact. Re-capturing
rewrites identical empties: probe first without persisting (the raw repo's stage-02
transport), and refill with `--game-ids` only once players come back.

**Era floors live in the registry, not in a runbook.** A dataset whose upstream
coverage starts late carries `first_season` in `datasets.py` (today: `officials`
= 2004), and the CLI refuses earlier seasons. This exists because those seasons
build a *valid* 3-6 row frame that looks like a season and is not one — the
failure mode a "just don't build it" note in a doc does not prevent.

`scripts/run_v3_cutover.sh` (`python -m wnba_data_build.v3_cutover`) is the
Program V (design §9, D26d) cutover publisher: it moves the staged `v3_staging/`
parquets onto the **production** release tags. **It is a dry run by default** —
it re-runs the §9.3 gate, writes a REPLACE MANIFEST into `logs/`, and uploads
nothing. Publishing needs an explicit `-x` (`--execute`), which is the least
reversible action in the program: overwriting a release asset destroys the
previous bytes and `wehoop::load_wnba_*()` reads them.

```sh
bash scripts/run_v3_cutover.sh -s 1997 -e 2026            # dry run; prints its own tail -f
bash scripts/run_v3_cutover.sh -s 1997 -e 2026 -- --allow-diff 1999:play_by_play
bash scripts/run_v3_cutover.sh -s 1997 -e 2026 -x         # PUBLISH (after reading the manifest)
bash scripts/run_v3_cutover.sh -R -x                      # SEPARATE step: retire the _v3 tags
bash scripts/run_v3_cutover.sh -L -x                      # SEPARATE step: retire the LEGACY assets
```

**Three formats, always.** Every artifact publishes as `parquet` + `rds` +
`csv.gz` (`wnba_data_build/v3_formats.py`). `wehoop::load_wnba_*()` reads the
`.rds`, so a parquet-only publish ships data wehoop cannot open; the rds comes
from `sportsdataverse._rds.write_rds` (byte-parity, no R / no `Rscript`) and is
**verified by reading it back** — shape, column names, and per-column R vector
type against the source parquet — before it can be uploaded. The csv is gzipped
per the `ncaa-wbb-hoops-data` convention (GitHub's 2 GiB per-asset limit).

**The publish is ADDITIVE (decision B).** The `wnba_`-prefixed assets land *next
to* the legacy ones rather than replacing them, so an all-`NEW` / 0-`REPLACE`
manifest is the intended outcome, not a defect. The manifest's **SEASON-LABEL
COLLISION** section enumerates, per tag, each new asset and the legacy asset
covering the same season (here both carry the same number — `legacy_offset=0` —
so the hazard is "which is authoritative", not "which year"; the NBA sibling's
legacy names are START-year and really do disagree). A generated per-tag
`README.md` is uploaded on `-x` to say so. `-L` (`--retire-legacy-assets`)
removes the legacy names once consumers have migrated; it refuses any season
whose replacement is not present and byte-verified on the tag **in every
format**, and is never bundled with an upload or with `-R`.

**The v3 per-game lineups publish to `wnba_stats_game_lineups`** (decision 3),
not `wnba_stats_lineups` — the latter carries the season-level
`leaguedashlineups` dataset from stage 04, a different dataset rather than an
older version, and is left untouched.

Read the manifest's **WOULD BE DESTROYED** and **SURVIVES UN-REPLACED** sections
before ever passing `-x`. The gate hard-aborts on any unexplained `DIFF`; each
explained case needs its own `--allow-diff SEASON:FAMILY` (families: `schedule`,
`play_by_play`, `build`, and `build_empty` for a season that built no game, kept
apart so explaining it never waives failed games or a stale engine), which is echoed into
the manifest — there is no blanket ignore switch. Uploads run one asset at a time
with a size re-check after each and stop on the first mismatch (`gh release
upload` with many files has silently dropped large assets). Verified uploads land
in `v3_staging/.cutover_receipts.json`, so a re-run skips them: resumable and
idempotent. Multi-season runs are operator-run, not workflow-wired.

**The CURRENT season is refreshed nightly** by `scripts/nightly_wnba_season_refresh.sh`
(droplet cron `0 10 * 5-10 *` ET): v3 backfill (fresh per-game cache) -> this cutover
for one season with `--no-readme --execute` -> `leaguedash_cli --publish --strict`
(no proxy pool = exit 1 before any stats.wnba.com call; a skipped table, or one that
came back empty after an earlier run wrote it, = exit 3 after publishing what landed,
so the cron alert fires; the nightly still copies the published files into the tree
on 3. A variant stats.wnba.com retires mid-season alerts nightly until its
`build_out/leaguedash/wnba_stats_leaguedash/<table>_<season>.*` files are deleted on
the droplet or the variant is dropped from `variants()`. A table that lost one
`(season_type, group_quantity)` slice keeps that slice's rows from the previous
`build_out/` file, publishes, and also exits 3, every night until the slice answers
again or that file is deleted (NM-0377); a `-n` dry run writes there
too, so it counts as an earlier run; a wiped `build_out/` turns both checks off
until each table is written again). Until
2026-09-30 nothing did, and the 2026 `wnba_*` v3 assets plus `wnba_stats_leaguedash`
sat frozen at Aug 12/13 while the season ran -- the v3 names are what sdv-py's
`load_wnba_stats_{pbp,schedules,possessions,game_lineups}` read. It runs at 10:00
because the gate diffs against the legacy tree the dispatched compile commits after
the 09:00 raw refresh; a gate failure refuses the v3 publish and exits 1 (alerted via
`bin/cron_alert.sh`). `--no-readme` keeps a one-season run from rewriting each tag's
README season range.

## Inputs / Outputs
- **Tree rule (owner, 2026-09-30): every compiled dataset's PARQUET is committed for
  every season** under `wnba_stats/{key}/parquet/` (key = release tag minus
  `wnba_stats_`). Releases carry all three formats (parquet + rds + csv); the tree
  carries parquet only — no rds, no csv. Writers: the daily processor, the nightly
  season refresh (v3 families + leaguedash) and the impact driver (+ `*_card.json`).
  A new dataset lands its committed parquet in the same change;
  `/mnt/sdv_repos/bin/stats_release_audit.py` flags a released parquet with no
  committed copy (NO-COMMIT).
- 25 release tags on `sportsdataverse/sportsdataverse-data` (created by
  `ops/init/0000_create_wehoop_releases_init.R`): `wnba_stats_{schedules,pbp,player_game_logs,rosters,player_season_stats,lineups,team_season_stats,standings,draft,shots,game_rosters,officials,coaches,team_boxscores,player_boxscores,possessions,game_lineups,rolling_windows,metric_curves,shot_quality,gravity,matchups,referee_assignments,injury_report}`.
  `possessions` and `game_lineups` are the Program V (D26d) cutover targets. **`run_v3_cutover.sh -x`
  uploads but never creates a tag** — `gh release upload` fails on a missing
  release, so run the init script first whenever the cutover gains a new target.

## Gotchas — stats.wnba.com handling (the non-obvious part)
- **Headers are load-bearing** and live in `wehoop` (`R/utils_wnba_stats.R`,
  `request_with_proxy`): `Host: stats.wnba.com`, a desktop-Chrome `User-Agent`,
  `x-nba-stats-origin: stats`, `x-nba-stats-token: true`, `Origin: https://stats.wnba.com`,
  `Referer: https://www.wnba.com/`. Un-proxied/header-less calls time out. `pad_id()`
  (zero-pad game IDs to 10) + `LeagueID="10"` are mandatory before any call.
- **Proxies** via `R/utils.R::load_proxies()`, precedence: (1) `PROXY_KEY`+`PROXY_PKG`
  env → fresh proxybonanza.com pull (CI default); (2) gitignored `../../proxylist.csv`;
  (3) `NULL` → un-proxied, rate-limited but functional. `select_proxy(proxies)` is called
  **per request** and returns a plain list keyed for `httr2::req_proxy()` (NOT an
  `httr::use_proxy()` object — wehoop 3.0.0 splats it as named args). Per-call `tryCatch`
  + 3-attempt rotation is mandatory.
- **Rate limiting** is a trailing-window token bucket in `R/utils.R::rate_limit()`,
  tuned by env (defaults): `STATS_RATE_MAX=250` reqs / `STATS_RATE_WINDOW=600` s, each
  PBP game budgeted as `STATS_RATE_HITS=3` hits (set in the workflow). The limiter state
  is single-process — **keep the PBP fetch loop sequential; never wrap it in furrr/future_map**
  (parallel workers blow the shared budget).
- `wnba_stats_01_pbp.R` relies on `wehoop::wnba_pbp(game_id, on_court=TRUE, version="v3")`
  already populating `home_player1..5`/`away_player1..5` via `wnba_gamerotation` — fix PBP
  bugs in `wehoop`, don't reintroduce old substitution-tracking here. WNBA time math:
  10-min quarters, 2400s regulation (do not copy NBA constants).
- Library loads are plain `library(pkg)` inside `suppressPackageStartupMessages(suppressMessages(...))`
  — do NOT pin `lib.loc = Sys.getenv("R_LIBS")` (CI never exports `R_LIBS`, so it halts every script).

## Model publish — `python/wnba_model_publish`

Builds + uploads the per-season **`wnba_player_impact`** tables (RAPM /
adj-RAPM / SPM / BPM / DARKO / WAR; one row per player-season-season_type,
Regular Season + Playoffs) from WNBA possessions compiled off the committed
`wehoop-wnba-stats-raw` store, via the league-agnostic `sportsdataverse.nba`
model zoo. Runs from the repo root (the root uv project installs
`wnba_model_publish` from `python/`):

```sh
# Plan only -- builds locally, uploads nothing:
uv run python -m wnba_model_publish impact \
  --seasons 2026 --out out/wnba_player_impact \
  --raw-store-dir "$SDV_PY_WNBA_RAW_JSON_DIR" --dry-run

# Re-upload an already-built directory (no recompute):
uv run python -m wnba_model_publish upload \
  --dir out/wnba_player_impact --tag wnba_player_impact --dry-run

# The SCHEDULED path (droplet cron `30 10 * 5-10 *` ET, after the 09:00 stats-raw
# refresh): builds a trailing window (WNBA_IMPACT_WINDOW, default 6 -> 2021:2026)
# so adj-RAPM gets its prior and DARKO its panel, but publishes + commits the
# CURRENT season only (parquet + card into wnba_stats/player_impact/). Local raw
# store, PROXY_* lifted from ~/.Renviron.
bash scripts/nightly_wnba_impact.sh            # defaults to the current season
bash scripts/nightly_wnba_impact.sh 2026 --dry-run   # builds only; no publish, no commit
```

**`wnba_player_impact_spm_coefficients.json` on the release is canonical** — one record per
PUBLISHED season. Never upload a build dir's sidecar as-is (a window build carries warm-up
fits): `python -m wnba_model_publish spm-merge --dir <out> --seasons <published>` overlays
just those seasons onto the release's copy first (the `impact` CLI and the nightly both do).
**`wnba_player_impact_card.json` on the release is canonical too** — every published season
(rows + per-season lineup_source / pipeline version / season_types / generated_at, its
`publish_gates.seasons` metrics and scale checks) plus the full-history gates (seasons_gated /
summary / checks: the cross-season yoy + DARKO floors only a full build can compute).
`python -m wnba_model_publish card-merge --dir <out> --seasons <published>` refreshes just those
seasons; the global gates move only when the publish covers every season on the card, and
`publish_gates.full_history_gates_as_of` names the build behind them. Same failure rules as
`spm-merge` (unreadable release copy fails; only a 404 starts fresh). The nightly runs both
merges before any upload (also on `--dry-run`, whose printed lines preview the merged files) and
commits the merged card.
Scale-gate exceptions are per (season, gate) in `gates.SCALE_BAND_EXCEPTIONS`, each with
its evidence (2004 `sd_rapm`: a RidgeCV alpha near-tie, not a data gap).

**`wnba_current_impact`** (NM-0407): the weekly current rating, the NBA's BB-D39 filter at SDs fit on
WNBA seasons (`sportsdataverse.wnba.wnba_current_impact`) over the per-season box prior models in
`models/box_prior_v2.json`. Offline: it reads the committed raw store and `wnba_stats/possessions`, and
refuses a stale player log or possessions file (a team-log game with no player lines or no possessions,
other than the listed forfeit). Only the newest season may lack possessions (not started: skipped); an
earlier gap raises. Ratings are weekly from opening night plus the day after the last game so far, and for the newest season the
last game day too (its own prior, so it moves no other date): the ratings before and after the last night, which
Game on Paper's daily page compares. In the
season in progress (the newest, its last game within 7 days of the run), up to two trailing game days
without possessions are left out with a warning (possessions run a day behind); any other gap raises. A
season whose last date lists under 100 players is not written, except in the first two weeks of the season in
progress. The season's closing run comes more than 7 days after its finale, so no final game day is left out. Unlike the other subcommands it uploads
only with `--publish` (opt-in).

```sh
uv run python -m wnba_model_publish current-impact --seasons 2007:2026 --out out/ci \
  --raw-store-dir "$SDV_PY_WNBA_RAW_JSON_DIR" [--publish]
# Re-export the box prior models after a refit in sdv-py (the run dir of tools/fit_box_prior_v2.py):
uv run python scripts/export_box_prior_models.py RUN_DIR --next 2027
```

Daily in season: `.github/workflows/daily_wnba_current_impact.yml` (after each successful daily compile, May-October,
owner OK 2026-12-13, NM-0432: "Update daily in season") builds the current season, publishes it and commits its parquet to
`wnba_stats/current_impact/parquet`. A dispatch defaults to a dry run. Each new season needs its record in
`models/box_prior_v2.json` (`export_box_prior_models.py ... --next YEAR`) before its first game; 2027 is in.

**`wnba_game_stints`, `wnba_game_units`, `wnba_game_on_off`** (stage 12, 1997 on): player stints, lineup units and
on/off per game, built from the published releases and checked against the final scores. By hand only
(`.github/workflows/wnba_game_stints.yml`, a dry run by default); the first publish was approved 2026-12-26.
The same command by hand:

```bash
uv run python -m wnba_model_publish game-stints --seasons 2026 --out out/gs [--dry-run | --publish]
```

**`wnba_shot_value`** (stage 10) and **`wnba_playtype_impact`** (stage 11) build offline from this repo's committed
tables and upload only with `--publish` (like `current-impact`; no schedule yet, run by hand):

```bash
uv run python -m wnba_model_publish shot-value --seasons 1997:2026 --out out/sv [--dry-run | --publish]
uv run python -m wnba_model_publish playtype-impact --seasons 2023:2026 --out out/pt [--dry-run | --publish]
```

Shot value scores each regular-season field goal in `wnba_stats/shots` with sdv-py's zone model against the season's
own league make rate per zone (observed FG% equals expected by construction), writing
`wnba_shot_value_{players,teams}_{season}`. The shots carry no zone columns: `shot_value.py::zone_triple` derives them
from `x_legacy`/`y_legacy` (tenths of a foot from the hoop), fitted to stats.wnba.com's `shotchartleaguewide` counts;
pre-2011 shots at `(0, 0)` (about a fifth) are an `Unlocated` cell (`scripts/check_shot_zones.py` prints the per-season
agreement). Playtype impact is `wnba_matchup_drapm` on `wnba_stats/matchups` regular-season totals (2023 on), written as
`wnba_playtype_impact_matchup_drapm_{season}`. Foul drawing and expected turnovers are dropped for the WNBA (owner
decision 2026-12-13): both need a Synergy play-type mix, and stats.wnba.com `synergyplaytypes` returns 0 rows.

Guards (`wnba_model_publish/stages.py`, twin of hoopR-nba-stats-data's `value_stages.py`): the newest requested season
with no input is skipped until July 1 of that season and raises after; an earlier gap raises; a season under its row
floor raises, except that `--allow-partial` (an in-season run) waives the newest season's floor until July 1 and then
scales it by games played; a null or non-finite float raises. Each build writes `{dataset}_card.json`, which
`--publish` merges onto the release's card and uploads only after every data file uploaded cleanly.

**Dry-run discipline** (every subcommand but `current-impact`, `shot-value` and `playtype-impact`): there is no `--publish` flag — publishing is the
*default*; `--dry-run` is the opt-out that plans the uploads without touching
the release. Always run `--dry-run` first and inspect the plan, then rerun
the identical command without it. Seasons build earliest-to-latest so
multi-season priors (adj-RAPM / DARKO) flow forward — for a single-season
refresh pass a few trailing seasons (e.g. `2021:2026`).

`wnba_player_impact`'s scheduled runs live on the DROPLET, not in CI: `scripts/nightly_wnba_impact.sh`
(cron `30 10 * 5-10 *` ET) builds the trailing window off the local raw store
(publishing only the current season; the trailing seasons cost no live calls),
lifting `PROXY_*` from `~/.Renviron` — which cron does not load and only R reads.
That placement is forced by the same caveat that keeps CI dispatch-only: the
player-variant leaguegamelog call still goes live, and stats.wnba.com HANGS
(never errors) on datacenter IPs. `.github/workflows/wnba_models.yml` stays
workflow_dispatch-only with `dry_run` defaulting **true**, for backfills run
from a residential IP. `current-impact` is the exception: it makes no live call (the raw store, the committed
possessions and `models/box_prior_v2.json` only), so it is scheduled in CI (`daily_wnba_current_impact.yml`).

| Model | Artifact | Release tag | Training data | Fitting script | Cadence |
|---|---|---|---|---|---|
| `wnba_player_impact` (RAPM/adj-RAPM/SPM/BPM/DARKO/WAR) | `wnba_player_impact_{season}.parquet` + `*_card.json` | `wnba_player_impact` on `sportsdataverse-data` | 1997–2026 possessions + box logs (stats.wnba.com via the raw store) | `python/wnba_model_publish/builders.py` (`build_wnba_player_impact`) | nightly (droplet cron, current season); `wnba_models.yml` dispatch for backfills |
| `wnba_current_impact` (box prior v2 + BB-D39 Kalman deviation, WNBA-fitted SDs; NM-0407) | `wnba_current_impact_{season}.parquet` (+ `.rds`, `.csv`) | `wnba_current_impact` on `sportsdataverse-data` | this repo's possessions + the raw store's leaguegamelog, playerindex, leaguedashplayerbiostats; box prior models `models/box_prior_v2.json` (sdv-py `tools/fit_box_prior_v2.py`) | `python/wnba_model_publish/current_impact.py` | daily in season, `daily_wnba_current_impact.yml` |
| `wnba_shot_value` (zone expected points; sdv-py `wnba_shot_value`) | `wnba_shot_value_{players,teams}_{season}` (parquet, `.rds`, `.csv`), 1997-2026 | `wnba_shot_value` on `sportsdataverse-data` | this repo's `wnba_stats/shots`, regular season | `python/wnba_model_publish/shot_value.py` | by hand |
| `wnba_playtype_impact` (matchup dRAPM; sdv-py `wnba_matchup_drapm`) | `wnba_playtype_impact_matchup_drapm_{season}` (parquet, `.rds`, `.csv`), 2023-2026 | `wnba_playtype_impact` on `sportsdataverse-data` | this repo's `wnba_stats/matchups` regular-season totals | `python/wnba_model_publish/playtype_impact.py` | by hand |

## Workflows & commits
- `.github/workflows/daily_wnba_stats.yml` — `repository_dispatch` (`daily_wnba_stats`)
  from `wehoop-wnba-stats-raw`'s `wehoop_wnba_stats_data_trigger.yml`, which fires when
  the droplet's 09:00 ET refresh pushes `wnba_stats/json/**` (no cron since 2026-09-30:
  GitHub started the old 14:00 UTC one 4-6 h late, and it stopped Oct 20). One season
  per run, shells to the daily processor. It has **no
  checkout of the raw store** and reads each JSON file over HTTP from
  `WEHOOP_WNBA_STATS_RAW_ROOT`. Draft is **excluded**
  (annual `0 8 15 4 *` / `16` in `annual_wnba_stats_draft.yml`; draft endpoint defaults to
  `most_recent_wnba_season() - 1` since `Season=current` returns 0 rows). Auth via `SDV_GH_TOKEN`.
- `.github/workflows/daily_wnba_current_impact.yml` — `workflow_run` after each successful `Update WNBA Stats Data`
  compile, May-October (NM-0432): builds the current season's `wnba_current_impact`, publishes it and commits its parquet
  to `wnba_stats/current_impact/parquet` as `WNBA Current Impact Update (Start: YYYY End: YYYY)`. A dispatch defaults
  to a dry run. Offline: no stats.wnba.com call.
- Each parser tees output to `logs/wehoop_wnba_stats_*_logfile_<year>.log`; the processor emits
  **two separate commits per season** (data update, then log update). The
  `(Start: YYYY End: YYYY)` subject substring is **load-bearing** for downstream year parsing — do not reword.
- Code-change commits use Conventional Commits (`feat(pbp):`, `fix(proxy):`, `ci:`).
- **Never add AI co-author / `Co-Authored-By` trailers to commits.**

Upstream SDK: <https://github.com/sportsdataverse/wehoop> · ESPN sister: `wehoop-wnba-data` · upload target: `sportsdataverse-data`.

## Datasets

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
