#!/usr/bin/env bash
# Numbered WNBA model stages driver — run all stages in order, or a subset.
#
# Usage:
#   scripts/wnba_models.sh                  # all stages in numbered order, except 09-12 (need args)
#   scripts/wnba_models.sh 01 05            # by stage number
#   scripts/wnba_models.sh ep xyac          # by model name
#   scripts/wnba_models.sh --force 06       # pass --force through to the stages
#   WNBA_MODELS_ARGS="--nrounds 5" scripts/wnba_models.sh 06   # extra stage args
#   WNBA_MODELS_ARGS="--seasons 2007:2026 --out out/ci --raw-store-dir RAW" scripts/wnba_models.sh 09
#   WNBA_MODELS_ARGS="--seasons 1997:2026 --out out/sv" scripts/wnba_models.sh 10
#   WNBA_MODELS_ARGS="--seasons 2023:2026 --out out/pt" scripts/wnba_models.sh 11
#   WNBA_MODELS_ARGS="--seasons 2026 --out out/gs --dry-run" scripts/wnba_models.sh 12
#
# Stage list = python/wnba_model_NN_<family>.py (single home:
# models/manifest.yaml; tests/test_model_manifest.py keeps them in lockstep).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

PY="${WNBA_MODELS_PYTHON:-}"
if [ -z "${PY}" ]; then
  for cand in .venv/Scripts/python.exe .venv/bin/python; do
    if [ -x "${cand}" ]; then PY="${cand}"; break; fi
  done
fi
if [ -z "${PY}" ]; then
  echo "FATAL: no venv python found (uv sync first, or set WNBA_MODELS_PYTHON)" >&2
  exit 1
fi

FORCE=""
if [ "${1:-}" = "--force" ]; then FORCE="--force"; shift; fi

mapfile -t ALL < <(ls python/wnba_model_[0-9][0-9]_*.py | sort)

SELECTED=()
if [ "$#" -eq 0 ]; then
  # 09-12 (current impact, shot value, playtype impact, game stints) need --seasons/--out: run them by number with
  # WNBA_MODELS_ARGS
  for f in "${ALL[@]}"; do
    case "$(basename "${f}")" in
      wnba_model_09_*|wnba_model_10_*|wnba_model_11_*|wnba_model_12_*) ;;
      *) SELECTED+=("${f}") ;;
    esac
  done
else
  for want in "$@"; do
    hit=""
    for f in "${ALL[@]}"; do
      base="$(basename "${f}" .py)"
      num="${base:11:2}"
      model="${base:14}"
      if [ "${want}" = "${num}" ] || [ "${want}" = "${model}" ] || [ "${want}" = "${base}" ]; then
        SELECTED+=("${f}")
        hit=1
        break
      fi
    done
    if [ -z "${hit}" ]; then
      echo "FATAL: unknown stage '${want}' (numbers 01-12 or model names)" >&2
      exit 1
    fi
  done
fi

rc=0
for f in "${SELECTED[@]}"; do
  mod="$(basename "${f}" .py)"
  echo "== ${mod}"
  # shellcheck disable=SC2086
  PYTHONPATH=python "${PY}" -m "${mod}" ${FORCE} ${WNBA_MODELS_ARGS:-} || {
    rc=$?
    echo "== ${mod} FAILED (rc=${rc})"
    break
  }
done
exit "${rc}"
