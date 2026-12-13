"""Stage 11 — WNBA playtype impact (matchup defensive RAPM, 2023 on).

Thin numbered entry over ``wnba_model_publish playtype-impact``; args forward verbatim (injects the
``playtype-impact`` subcommand). Offline: reads this repo's committed ``wnba_stats/matchups``, never
stats.wnba.com. No schedule yet: run by hand.
Usage::

    python -m wnba_model_11_playtype_impact --seasons 2023:2026 --out out/pt --dry-run
    WNBA_MODELS_ARGS="--seasons 2023:2026 --out out/pt" scripts/wnba_models.sh 11

The driver's no-argument run skips this stage (it needs those arguments).
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from wnba_model_publish.cli import main as _main

    argv = list(argv) if argv is not None else sys.argv[1:]
    # the driver's --force means "recompute"; this stage always recomputes, and its parser has no such flag
    return _main(["playtype-impact", *(a for a in argv if a != "--force")])


if __name__ == "__main__":
    raise SystemExit(main())
