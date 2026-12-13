"""Stage 09 — WNBA current impact (box prior v2 plus a Kalman-filtered deviation; NM-0407).

Thin numbered entry over ``wnba_model_publish current-impact``; args forward verbatim (injects the
``current-impact`` subcommand). Offline: reads the committed wehoop-wnba-stats-raw store and this repo's
possessions, never stats.wnba.com. No schedule yet: run by hand.
Usage::

    python -m wnba_model_09_current_impact --seasons 2007:2026 --out out/ci --raw-store-dir RAW --dry-run
    WNBA_MODELS_ARGS="--seasons 2007:2026 --out out/ci --raw-store-dir RAW" scripts/wnba_models.sh 09

The driver's no-argument run skips this stage (it needs those arguments).
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from wnba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    # the driver's --force means "recompute"; this stage always recomputes, and its parser has no such flag
    return _main(["current-impact", *(a for a in argv if a != "--force")])


if __name__ == "__main__":
    raise SystemExit(main())
