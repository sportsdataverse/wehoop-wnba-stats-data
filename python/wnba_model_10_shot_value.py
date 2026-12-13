"""Stage 10 — WNBA shot value (expected points per shooter and team from the zone model).

Thin numbered entry over ``wnba_model_publish shot-value``; args forward verbatim (injects the
``shot-value`` subcommand). Offline: reads this repo's committed ``wnba_stats/shots``, never stats.wnba.com.
No schedule yet: run by hand.
Usage::

    python -m wnba_model_10_shot_value --seasons 1997:2026 --out out/sv --dry-run
    WNBA_MODELS_ARGS="--seasons 1997:2026 --out out/sv" scripts/wnba_models.sh 10

The driver's no-argument run skips this stage (it needs those arguments).
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from wnba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    # the driver's --force means "recompute"; this stage always recomputes, and its parser has no such flag
    return _main(["shot-value", *(a for a in argv if a != "--force")])


if __name__ == "__main__":
    raise SystemExit(main())
