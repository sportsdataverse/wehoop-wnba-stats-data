"""Stage 21 -- referee_assignments.

Thin shim over the tested build package: the pipeline logic lives in
``wnba_data_build``; this file exists so the stage sequence is readable from a
directory listing.

The league office's daily crew lists (official.nba.com), one raw file per date in
``official_nba_referee_assignments/{season}/``, built by ``wnba_data_build.referee_assignments``.

Equivalent to::

    python -m wnba_data_build --datasets referee_assignments --seasons <year>
"""

from __future__ import annotations

import sys

from wnba_data_build.cli import main

DATASET = "referee_assignments"

if __name__ == "__main__":
    # DATASET is appended, not prepended: argparse keeps the LAST occurrence of
    # an option, so a stray --datasets on the command line cannot make stage 21
    # build something other than referee_assignments.
    sys.exit(main([*sys.argv[1:], "--datasets", DATASET]))
