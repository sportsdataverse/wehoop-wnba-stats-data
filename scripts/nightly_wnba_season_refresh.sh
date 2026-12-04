#!/usr/bin/env bash
# Nightly current-season refresh of the release assets the daily compile
# (daily_wnba_stats.yml) does NOT build:
#
#   1. Program V v3 families -> wnba_stats_{schedules,pbp,possessions,game_lineups}
#      (the wnba_*_{season}.* assets -- the ones sdv-py's load_wnba_stats_* read
#      and each tag's README calls AUTHORITATIVE)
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
# Ordering matters: the cutover's section-9.3 gate diffs the staged v3 season
# against the LEGACY tree the daily compile commits here (the schedule; there is
# no legacy pbp file after 2026, so pbp is checked against the raw store), and
# the in_pbp restamp below must see the daily's season file, so this must run after
# the 09:00 stats-raw refresh AND the compile that refresh dispatches -- hence
# the pull first. A gate failure refuses the v3 publish and exits 1 (alerted);
# leaguedash still runs.
#
#   bash scripts/nightly_wnba_season_refresh.sh            # current season
#   bash scripts/nightly_wnba_season_refresh.sh 2026 -n    # build + gate + plan, upload nothing
set -uo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR" || exit 1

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
# Copy one built parquet into the tree dir -- never in a dry run, which publishes
# nothing and so must not move the tracked tree either.
tree_copy() {
  [ -n "${EXECUTE}" ] && [ -s "$1" ] || return 0
  mkdir -p "$2" && cp -f "$1" "$2/" && TREE_PATHS+=("$2")
}

rc=0
# Before the opener (the cron starts May 1) there is nothing to build; say so and
# move on rather than tripping the cutover's nothing-to-publish exit 1 daily.
captured=$(find "${RAW_ROOT}/playbyplayv3/${SEASON}" -name '*.json' 2>/dev/null | wc -l)
if [ "${captured}" -eq 0 ]; then
  echo "v3: no playbyplayv3 captured for ${SEASON} under ${RAW_ROOT} -- nothing to publish (not an error)"
elif "$PY" -m wnba_data_build.v3_backfill -s "$SEASON" -e "$SEASON" \
     --raw-root "$RAW_ROOT" --cache-dir "$CACHE_DIR" --rebuild; then
  # --no-readme: each tag's README states the full published season range; a
  # one-season run would rewrite it as "${SEASON}-${SEASON}".
  if "$PY" -m wnba_data_build.v3_cutover -s "$SEASON" -e "$SEASON" \
       --raw-root "$RAW_ROOT" --no-readme \
       --manifest "${REPO_DIR}/build_out/v3_cutover_manifest_nightly.md" \
       ${EXECUTE}; then
    # Owner rule: the tree carries every compiled dataset's parquet (release
    # carries all three formats). Only after a publish, so the tree never shows
    # a season the release does not.
    for fam in "${!V3_KEY[@]}"; do
      tree_copy "v3_staging/wnba_${fam}_${SEASON}.parquet" "wnba_stats/${V3_KEY[$fam]}/parquet"
    done
    # Stage 99 takes in_pbp from the v3 pbp file just copied, which lands after the
    # daily compile already stamped this season. Restamp it here; an empty
    # --built-dir leaves every other in_* flag as the daily set it. Non-fatal, as
    # in the daily: the publish already happened.
    if [ -n "${EXECUTE}" ]; then
      STAMP_DIR="$(mktemp -d "/tmp/wnba_stamp_${SEASON}.XXXXXX")"
      if "$PY" python/wnba_stats_99_schedule_master_creation.py \
           --built-dir "${STAMP_DIR}" --season "${SEASON}" --stamp-only; then
        TREE_PATHS+=("wnba_stats/schedules/parquet")
      else
        echo "::warning ::in_pbp restamp failed for ${SEASON}"
      fi
      rm -rf "${STAMP_DIR}"
    fi
  else
    rc=1
  fi
else
  rc=1
fi

# Persistent out dir, not scratch: the megas assemble from on-disk tables, so a
# variant that fails today keeps yesterday's file instead of narrowing the mega.
if "$PY" -m wnba_data_build.leaguedash_cli --seasons "$SEASON" \
     --out build_out/leaguedash "${LD_MODE}"; then
  for src in build_out/leaguedash/wnba_stats_leaguedash/*_"${SEASON}".parquet; do
    tree_copy "$src" wnba_stats/leaguedash/parquet
  done
else
  rc=1
fi

if [ "${#TREE_PATHS[@]}" -gt 0 ]; then
  sdv_commit_push "WNBA Stats Data Update (Start: ${SEASON} End: ${SEASON})" \
    $(printf '%s\n' "${TREE_PATHS[@]}" | sort -u) || rc=1
fi

echo "=== nightly season refresh ${SEASON} finished $(date -u +'%F %T')Z ==="
echo "EXIT=${rc}"
exit "${rc}"
