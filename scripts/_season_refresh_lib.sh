#!/usr/bin/env bash
# Shared helpers for the season-refresh nightly. Source it; do not run it.

# One run at a time: two nightlies, or a nightly and a manual run through the nightly
# script, would race on v3_staging (parquets, build stamp), the cutover receipts and the
# release assets. The lock lives under the repo dir, not ${TMPDIR:-/tmp}, so cron,
# systemd PrivateTmp and an interactive shell all agree on it.
#
# Non-blocking. When the lock is held this logs a WARN with the holder's age and exits 1
# (EXIT=1), so a hung run that starves every later night is noticed instead of reading
# as a clean skip. A run that finds a parent already holding the lock
# (SEASON_REFRESH_LOCK_HELD=1) does not wait on it.
#   sdv_season_lock REPO_DIR
sdv_season_lock() {
  [ -n "${SEASON_REFRESH_LOCK_HELD:-}" ] && return 0
  if ! command -v flock >/dev/null 2>&1; then
    echo "WARN: flock not found -- running WITHOUT the season-refresh lock (overlapping runs can race)" >&2
    return 0
  fi
  local lock="$1/.season_refresh.lock" since age
  exec 9>>"${lock}" || { echo "FATAL: cannot open ${lock}" >&2; echo "EXIT=1"; exit 1; }
  if ! flock -n 9; then
    since="$(cat "${lock}.since" 2>/dev/null || true)"
    case "${since}" in
      ''|*[!0-9]*) age="unknown" ;;
      *) age="$(( $(date +%s) - since ))s" ;;
    esac
    echo "WARN: another season-refresh run holds ${lock} (held for ${age}); this run did not start" >&2
    echo "EXIT=1"
    exit 1
  fi
  date +%s > "${lock}.since"
  export SEASON_REFRESH_LOCK_HELD=1
}

# True once a parquet under DIR is committed. Asks the commit, not the disk or the index: a
# leftover or merely staged file must not count, and a sparse checkout must not hide one.
#   tree_committed DIR
tree_committed() {
  git ls-tree -r --name-only HEAD -- "$1" | grep '\.parquet$' >/dev/null
}

# Copy one built parquet into the tree dir -- never in a dry run, which publishes
# nothing and so must not move the tracked tree either. The cutover skips a family
# whose staged parquet has no rows, so copy only one with rows.
# Exit codes of the probe: 0 = has rows, 3 = empty (skip, not an error), anything
# else = the read itself failed (corrupt parquet, broken polars): log it and set rc=1
# so the tree never silently lags a release that was already uploaded.
# Reads: EXECUTE, PY; writes: TREE_PATHS, rc.
tree_copy() {
  [ -n "${EXECUTE}" ] && [ -s "$1" ] || return 0
  "$PY" -c 'import sys, polars as pl; n = pl.scan_parquet(sys.argv[1]).select(pl.len()).collect().item(); sys.exit(3 if n == 0 else 0)' "$1"
  case $? in
    0) ;;
    3) echo "tree: $1 has no rows -- not copied"; return 0 ;;
    *) echo "ERROR tree: could not read $1 -- not copied"; rc=1; return 0 ;;
  esac
  if mkdir -p "$2" && cp -f "$1" "$2/"; then
    TREE_PATHS+=("$2")
  else
    echo "ERROR tree: could not copy $1 to $2"; rc=1
  fi
}

# Did the cutover (or a single-dataset `python -m wnba_data_build --publish`) publish?
# Argument: its exit code. Returns 0 when the tree copy should
# run, 1 when it should not. Exit 4 (wnba_data_build.v3_cutover.EXIT_MANIFEST_DRIFT) =
# every asset uploaded and verified but a season manifest is stale: the tree copy still
# runs (a stale manifest must not keep the tree, and so in_pbp, behind the release) and
# rc=1 is set until `manifest build --publish` is run. Any other non-zero = no publish.
# Writes: rc.
cutover_published() {
  case "$1" in
    0) return 0 ;;
    4)
      # the log names every stale tag it checked; one hardcoded tag here would leave the rest stale
      echo "WARN v3: assets uploaded but a season manifest is stale -- run the command on the 'Refresh it with:' line above (it lists every checked tag)"
      rc=1
      return 0
      ;;
    *) rc=1; return 1 ;;
  esac
}
