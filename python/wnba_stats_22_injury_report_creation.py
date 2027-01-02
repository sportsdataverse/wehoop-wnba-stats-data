"""Stage 22 -- injury_report.

Thin shim over the tested build package: the pipeline logic lives in
``wnba_data_build``; this file exists so the stage sequence is readable from a
directory listing.

The league's official injury report, one raw file per date in ``injury_report/{season}/``,
built by ``wnba_data_build.injury_report``. The archive starts in 2026.

Equivalent to::

    python -m wnba_data_build --datasets injury_report --seasons <year>
"""

from __future__ import annotations

import sys

from wnba_data_build.cli import main

DATASET = "injury_report"

if __name__ == "__main__":
    # DATASET is appended, not prepended: argparse keeps the LAST occurrence of
    # an option, so a stray --datasets on the command line cannot make stage 22
    # build something other than injury_report.
    sys.exit(main([*sys.argv[1:], "--datasets", DATASET]))
