#!/usr/bin/env bash
# Nightly current-season refresh of the release assets the daily compile
# (daily_wnba_stats.yml) does NOT build:
#
#   1. Program V v3 families -> wnba_stats_{schedules,pbp,possessions,game_lineups}
#      (the wnba_*_{season}.* assets -- the ones sdv-py's load_wnba_stats_* read
#      and each tag's README calls AUTHORITATIVE)
#      then wnba_stats_team_strength from them, once its backfill is committed
#   2. the league-dash cube  -> wnba_stats_leaguedash
#
# Both were operator-only runs, so the 2026 assets sat frozen at 2026-08-12/13
# while the season and the playoffs went on. Nothing failed; nothing ran.
#
# Droplet cron, not CI: leaguedash scrapes stats.wnba.com live (hangs on
# datacenter IPs without the PROXY_* pool), and the v3 build reads the sibling
# raw checkout.
#
# Cron (droplet, ET): 0 10 * 5-10 *
# Ordering matters: the cutover's section-9.3 gate diffs the staged schedule
# against the season schedule file the daily compile commits here (pbp is checked
# against the raw store: the daily no longer writes a play_by_play_{Y} file), so
# this must run after the 09:00 stats-raw refresh AND the compile that refresh
# dispatches -- hence the pull first. A failed game stops the run before the
# cutover (the backfill exits 1), and a gate failure refuses the v3 publish; both
# exit 1 (alerted), and leaguedash still runs. leaguedash --strict fails the run too:
# no proxy pool = exit 1 before any call; a table skipped on a stats.wnba.com error,
# empty after an earlier run wrote it, or short a slice an earlier run had (its rows
# stay, NM-0377) = exit 3, after the rest publish. The daily's stage 99 then sets
# in_pbp from the v3 file this run commits, on its next run.
#
#   bash scripts/nightly_wnba_season_refresh.sh            # current season
#   bash scripts/nightly_wnba_season_refresh.sh 2026 -n    # build + gate + plan, upload nothing
set -uo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR" || exit 1

# One run at a time (scripts/_season_refresh_lib.sh). A held lock = WARN with its age +
# EXIT=1, so a hung run is noticed, not skipped silently.
# shellcheck source=scripts/_season_refresh_lib.sh
source "${REPO_DIR}/scripts/_season_refresh_lib.sh"
sdv_season_lock "${REPO_DIR}"

# Pull before the venv sync below, so a merged pin bump is installed before its code runs.
git pull -q --ff-only || echo "WARN: git pull failed -- gating against the checked-out legacy tree"

# Sync the venv to uv.lock first: this droplet job runs .venv's python directly, so a merged
# sportsdataverse pin bump never reached it otherwise (hoopR-nba-stats-data#51). --inexact keeps
# anything else installed; skipped when an explicit interpreter is given.
if [ -z "${WEHOOP_WNBA_STATS_PYBIN:-}" ] && command -v uv >/dev/null; then
  uv sync -q --frozen --inexact || { echo "FATAL: uv sync --frozen failed" >&2; echo "EXIT=1"; exit 1; }
fi

PY="${WEHOOP_WNBA_STATS_PYBIN:-}"
if [ -z "${PY}" ]; then
  for cand in .venv/bin/python .venv/Scripts/python.exe; do
    if [ -x "${cand}" ]; then PY="${cand}"; break; fi
  done
fi
[ -n "${PY}" ] || { echo "FATAL: no venv python (uv sync first, or set WEHOOP_WNBA_STATS_PYBIN)" >&2; echo "EXIT=1"; exit 1; }

# Proxy credentials live in ~/.Renviron, which only R loads -- lift them here
# (same block as scripts/nightly_wnba_impact.sh). Never echoed.
for f in "${HOME}/.Renviron" "${HOME}/Documents/.Renviron"; do
  [ -f "${f}" ] || continue
  for v in PROXY_ENDPOINT PROXY_KEY PROXY_PKG; do
    if [ -z "${!v:-}" ]; then
      val="$(sed -nE "s/^[[:space:]]*${v}[[:space:]]*=[[:space:]]*//p" "${f}" \
             | head -1 | tr -d "\"'" | tr -d '\r')"
      [ -n "${val}" ] && export "${v}=${val}"
    fi
  done
done

export PYTHONUNBUFFERED=1
export PYTHONIOENCODING=utf-8
export PYTHONPATH="${REPO_DIR}/python${PYTHONPATH:+:${PYTHONPATH}}"

SEASON="${1:-$(date -u +%Y)}"
EXECUTE="--execute"; LD_MODE="--publish"
if [ "${2:-}" = "-n" ]; then EXECUTE=""; LD_MODE="--dry-run"; fi
RAW_ROOT="${WNBA_RAW_STORE:-/mnt/sdv_repos/wehoop-wnba-stats-raw/wnba_stats/json}"
# A fresh per-game cache every run. The cache is keyed on the installed sdv-py
# (version + commit + PIPELINE_VERSION) and --rebuild does not read it, so this is
# belt and braces against the daily lock commits. A cold season rebuild measured
# 65 s (334 games, 2026-09-30).
CACHE_DIR="$(mktemp -d "/tmp/wnba_v3_cache_${SEASON}.XXXXXX")"
trap 'rm -rf "${CACHE_DIR}"' EXIT

echo "=== nightly season refresh ${SEASON} started $(date -u +'%F %T')Z ==="

# Commit + push helper, shared with the processor and the impact driver.
# shellcheck source=scripts/_commit.sh
source "$(dirname "${BASH_SOURCE[0]}")/_commit.sh"
git config --local user.email "action@github.com" >/dev/null 2>&1 || true
git config --local user.name "Github Action" >/dev/null 2>&1 || true
# Tree dir (release tag minus wnba_stats_) per staged v3 family; staged names
# already equal the release asset names (wnba_{family}_{season}.parquet).
declare -A V3_KEY=([schedule]=schedules [play_by_play]=pbp [possessions]=possessions [lineups]=game_lineups)
TREE_PATHS=()
# tree_copy (scripts/_season_refresh_lib.sh): copies only a parquet with rows; a 0-row
# file would put a season in the tree that the release does not carry, and an
# unreadable one sets rc=1 rather than reading as "no rows".
rc=0
# Before the opener (the cron starts May 1) there is nothing to build; say so and
# move on rather than tripping the cutover's nothing-to-publish exit 1 daily.
# Counted in the v3 scope only (game types 2 and 4, as the gate counts): a
# preseason capture alone is still nothing to publish.
PBP_ROOT="${RAW_ROOT}/playbyplayv3"
captured=$(find "${PBP_ROOT}/${SEASON}" -name '10[24]*.json' 2>/dev/null | wc -l)
if [ ! -d "${PBP_ROOT}" ]; then
  # A missing or unmounted raw checkout is not "nothing captured yet".
  echo "FATAL v3: ${PBP_ROOT} does not exist -- is the raw store at ${RAW_ROOT}?"
  rc=1
elif [ "${captured}" -eq 0 ]; then
  echo "v3: no playbyplayv3 captured for ${SEASON} under ${RAW_ROOT} -- nothing to publish (not an error)"
elif "$PY" -m wnba_data_build.v3_backfill -s "$SEASON" -e "$SEASON" \
     --raw-root "$RAW_ROOT" --cache-dir "$CACHE_DIR" --rebuild; then
  # --no-readme: each tag's README states the full published season range; a
  # one-season run would rewrite it as "${SEASON}-${SEASON}".
  "$PY" -m wnba_data_build.v3_cutover -s "$SEASON" -e "$SEASON" \
       --raw-root "$RAW_ROOT" --no-readme \
       --manifest "${REPO_DIR}/build_out/v3_cutover_manifest_nightly.md" \
       ${EXECUTE}
  crc=$?
  # Owner rule: the tree carries every compiled dataset's parquet (release carries
  # all three formats). Only after a publish, so the tree never shows a season the
  # release does not. cutover_published: exit 4 (manifest drift) still published, so
  # the tree copy runs, and the run still ends rc=1.
  if cutover_published "${crc}"; then
    rc_before=${rc}; rc=0
    for fam in "${!V3_KEY[@]}"; do
      tree_copy "v3_staging/wnba_${fam}_${SEASON}.parquet" "wnba_stats/${V3_KEY[$fam]}/parquet"
    done
    copy_rc=${rc}; rc=$(( rc_before || copy_rc ))
    # team_strength derives from the possessions + schedules just copied in (with -n nothing
    # is copied, so it plans from the tree as it is). A season with no regular-season game
    # played writes no file: nothing to copy, not an error, and never last time's file.
    # Off until the first backfill: publishing that release is an owner decision, and its past
    # seasons are committed here in the same sitting. Until then this step neither builds nor uploads.
    if ! tree_committed wnba_stats/team_strength/parquet; then
      echo "team_strength: no season committed yet, so the first backfill has not been published -- skipped"
    elif [ "${copy_rc}" -ne 0 ]; then
      echo "ERROR team_strength: a v3 file did not reach the tree -- not built from older files"
    else
      src="build_out/team_strength/wnba_stats_team_strength/team_strength_${SEASON}.parquet"
      rm -f "$src"
      "$PY" -m wnba_data_build --datasets team_strength --seasons "$SEASON" \
           --out build_out/team_strength "${LD_MODE}"
      # A season's first night exits 4 (uploaded, not in the manifest yet): copied, and rc=1.
      if cutover_published "$?" && [ -e "$src" ]; then
        tree_copy "$src" wnba_stats/team_strength/parquet
      fi
    fi
  fi
else
  rc=1
fi

# --lineups-max-age-days 6.5: a full lineup table takes about 1,000 requests, so lineups are
# refetched weekly and keep their last file on the other nights.
# Persistent out dir, not scratch: the megas assemble from on-disk tables, so a
# variant that fails today keeps yesterday's file instead of narrowing the mega.
# --strict: no proxy pool = exit 1 before any stats.wnba.com call (a droplet never
# goes direct); a skipped table = exit 3 AFTER the publish of what landed, so the
# tree still takes those and the run fails loudly (it used to exit 0; NBA twin NM-0288).
"$PY" -m wnba_data_build.leaguedash_cli --seasons "$SEASON" \
  --out build_out/leaguedash "${LD_MODE}" --strict --lineups-max-age-days 6.5
ld_rc=$?
if [ "${ld_rc}" -eq 0 ] || [ "${ld_rc}" -eq 3 ]; then
  for src in build_out/leaguedash/wnba_stats_leaguedash/*_"${SEASON}".parquet; do
    tree_copy "$src" wnba_stats/leaguedash/parquet
  done
fi
[ "${ld_rc}" -eq 0 ] || rc=1

if [ "${#TREE_PATHS[@]}" -gt 0 ]; then
  sdv_commit_push "WNBA Stats Data Update (Start: ${SEASON} End: ${SEASON})" \
    $(printf '%s\n' "${TREE_PATHS[@]}" | sort -u) || rc=1
fi

echo "=== nightly season refresh ${SEASON} finished $(date -u +'%F %T')Z ==="
echo "EXIT=${rc}"
exit "${rc}"
