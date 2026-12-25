"""Stage 12 — WNBA player stints, lineup units and on/off per game (from the published releases).

Thin numbered entry over ``wnba_model_publish game-stints``; args forward verbatim (injects the ``game-stints`` subcommand).
Never calls stats.wnba.com; publishes to ``wnba_game_stints`` / ``wnba_game_units`` / ``wnba_game_on_off`` only with ``--publish``.
Usage::

    python -m wnba_model_12_game_stints --seasons 2026 --out build_out/wnba_game_stints --dry-run
    WNBA_MODELS_ARGS="--seasons 2026 --out build_out/wnba_game_stints --dry-run" scripts/wnba_models.sh 12
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from wnba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    # the driver's --force means "recompute"; this stage always recomputes, and its parser has no such flag
    return _main(["game-stints", *(a for a in argv if a != "--force")])


if __name__ == "__main__":
    raise SystemExit(main())
