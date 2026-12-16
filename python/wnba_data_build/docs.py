"""Generate the per-dataset documentation (spec D40/D43).

Answers, for every dataset: **what builds it, where it is published, what is in
it, and when it last ran.** Hand-written docs go stale the first time a column
is added, so these are generated and drift-gated -- adding a dataset or a
column without regenerating is a red build.

Sources, all of them existing:

* ``wnba_data_build.datasets.DATASETS``       -- dataset, output stem, tag
* ``wnba_data_build.models``                  -- column names and types
* ``column_descriptions.yaml`` (this package) -- authored for this league
* ``wnba_stats/wnba_stats_games_in_data_repo.parquet`` -- per-season counts
* ``gh release view``                         -- last published (opt-in)

Descriptions are authored for THIS league and live in this package, never read
from a sibling checkout (CI has none) and never borrowed from another sport's
schema store -- a borrowed description is an invented one (the WBB pilot's
borrowed store produced `assists` = "Assisted tackles"). A column with no
entry gets an empty cell, because an empty cell is an honest TODO and an
invented sentence is worse than nothing.

The D2 note: this repo's single build engine is the registry-driven builder
(``wnba_data_build.build`` behind ``python -m wnba_data_build``); the numbered
``python/wnba_stats_NN_*_creation.py`` entrypoints are thin per-dataset shims
over it, so BUILDER below maps each dataset to its shim.

WNBA divergences from the NBA twin: seasons are BARE CALENDAR YEARS ("2023",
never the NBA span form) and game ids carry the "10" league prefix.

Example:
    Regenerate everything::

        uv run python -m wnba_data_build.docs

    Fail if anything is stale (CI)::

        uv run python -m wnba_data_build.docs --check --no-live
"""

from __future__ import annotations

import argparse
import json
import subprocess
from functools import lru_cache
from pathlib import Path

import polars as pl

from wnba_data_build.datasets import BY_KEY, DATASETS, NIGHTLY_ONLY, RELEASE_NOTES
from wnba_data_build.models import MODELS, polars_schema

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs" / "datasets"
RELEASE_REPO = "sportsdataverse/sportsdataverse-data"
RELEASE_URL = f"https://github.com/{RELEASE_REPO}/releases/tag"

BEGIN = "<!-- BEGIN GENERATED: datasets -->"
END = "<!-- END GENERATED: datasets -->"

#: dataset key -> the numbered shim that builds it (intended build order).
BUILDER = {
    "standings": "python/wnba_stats_01_standings_creation.py",
    "player_season_stats": "python/wnba_stats_02_player_season_stats_creation.py",
    "team_season_stats": "python/wnba_stats_03_team_season_stats_creation.py",
    "lineups": "python/wnba_stats_04_lineups_creation.py",
    "rosters": "python/wnba_stats_05_rosters_creation.py",
    "coaches": "python/wnba_stats_06_coaches_creation.py",
    "draft": "python/wnba_stats_07_draft_creation.py",
    "schedules": "python/wnba_stats_08_schedules_creation.py",
    "player_game_logs": "python/wnba_stats_09_player_game_logs_creation.py",
    "pbp": "python/wnba_stats_10_pbp_creation.py",
    "game_rosters": "python/wnba_stats_11_game_rosters_creation.py",
    "officials": "python/wnba_stats_12_officials_creation.py",
    "player_boxscores": "python/wnba_stats_13_player_boxscores_creation.py",
    "team_boxscores": "python/wnba_stats_14_team_boxscores_creation.py",
    "shots": "python/wnba_stats_15_shots_creation.py",
    "rolling_windows": "python/wnba_stats_16_rolling_windows_creation.py",
    "metric_curves": "python/wnba_stats_17_metric_curves_creation.py",
    "shot_quality": "python/wnba_stats_18_shot_quality_creation.py",
    "gravity": "python/wnba_stats_19_gravity_creation.py",
    "team_strength": "python/wnba_stats_20_team_strength_creation.py",
    "schedule_master": "python/wnba_stats_99_schedule_master_creation.py",
    "games_in_data_repo": "python/wnba_stats_99_schedule_master_creation.py",
}

#: The stage-99 schedule-master artifacts (spec D34/D36): committed to this
#: repo and republished on the ``wnba_stats_schedules`` tag. Both come out of
#: one pass over the committed per-season schedule files, so they cannot
#: drift from each other.
MASTERS = {
    "schedule_master": "wnba_stats/wnba_stats_schedule_master.parquet",
    "games_in_data_repo": "wnba_stats/wnba_stats_games_in_data_repo.parquet",
}

#: Every documented page: the 15 registry datasets + the 2 master artifacts.
PAGES: tuple[str, ...] = tuple(d.key for d in DATASETS) + tuple(MASTERS)

AUTOMATION = (
    "`.github/workflows/daily_wnba_stats.yml` — nightly build + publish from the "
    "raw store (capture runs in `wehoop-wnba-stats-raw`; this repo makes no "
    "stats.wnba.com calls; draft additionally refreshes annually via "
    "`annual_wnba_stats_draft.yml`). Runs "
    "`scripts/daily_wnba_stats_python_processor.sh`; the stage-99 schedule "
    "master is restamped at the end of every run."
)

NIGHTLY_AUTOMATION = (
    "`scripts/nightly_wnba_season_refresh.sh` (droplet cron) — rebuilds and publishes the "
    "current season right after that night's possessions and schedules land. The daily "
    "workflow never builds it. Off until a past season is committed to this repo."
)


#: rosters and coaches both come from the team-partitioned commonteamroster
#: capture, so they inherit the same mislabelled column.
_TEAM_PARTITIONED_SEASON_TYPE = (
    "**Ignore the `season_type` column here — it is a mislabelled copy of "
    "`team_id`.** `commonteamroster` is captured one file per team, and the "
    "builder names a capture's variant fields positionally from the filename "
    "(`{season_type}_{measure_type}_{per_mode}`), which is right for the "
    "season-type-partitioned endpoints and wrong for this one: the team id "
    "lands in `season_type`. Upstream ships no season type on this endpoint at "
    "all. The column is present in the published assets, so it is documented "
    "rather than silently dropped; removing it changes the published shape and "
    "is tracked as its own change."
)

#: Dataset key -> what a consumer needs to know before trusting the frame.
#: Only for facts a reader cannot see from the column table or the coverage
#: counts -- an era boundary, or a row population that is not what the dataset
#: name implies.
CAVEATS: dict[str, str] = {
    "player_game_logs": (
        "**This frame carries team-level rows alongside player rows.** It is "
        "built from `leaguegamelog`, which stats.wnba.com publishes in both a "
        "player and a team flavour per season type, and the builder binds all "
        "of them. Team rows have a **null `player_id`** (roughly 9% of rows in "
        "every season) and a null `measure_type`; player rows carry "
        '`measure_type = "p"`. For a player-only view, filter:\n\n'
        "```python\n"
        'logs.filter(pl.col("player_id").is_not_null())\n'
        "```\n\n"
        "Both season types are present and tagged via `season_type` "
        "(`regular-season` / `playoffs`). This shape is long-standing rather "
        "than new; splitting the team rows into their own dataset would be a "
        "breaking change and is tracked as a follow-up, not done here."
    ),
    "pbp": (
        "**The daily build does not write this frame.** It is built in memory only "
        "to derive `shots`. The play-by-play on `wnba_stats_pbp` is the v3 "
        "pipeline's `wnba_play_by_play_{season}` (`v3_backfill` + `v3_cutover`, "
        "run by the nightly season refresh), and that file is also what the "
        "schedule master's `in_pbp` follows. The file stem above and the column "
        "table below describe the in-memory frame, not the v3 file."
    ),
    "rosters": _TEAM_PARTITIONED_SEASON_TYPE,
    "coaches": _TEAM_PARTITIONED_SEASON_TYPE,
    "officials": (
        "**Officials coverage begins in 2004.** stats.wnba.com publishes no "
        "officiating crew for 1997, 2000 or 2003 at all, and only a handful of "
        "stray games for 1998 (2 of 158), 1999 (1 of 203), 2001 (2 of 274) and "
        "2002 (1 of 273) — those build into a well-formed 3-6 row frame that "
        "looks like a season and is not one, so they are deliberately not "
        "published. From 2004 coverage is complete: every game carries its "
        "three officials (240 of 240 games in 2004). The floor is enforced by "
        "`first_season` on the dataset registry entry, so a build for an "
        "earlier season is refused rather than silently shipped."
    ),
}


@lru_cache(maxsize=1)
def _descriptions() -> dict[str, str]:
    """Column name -> description, flattened across the store.

    A column named ``game_id`` means the same thing in every dataset that
    carries it, so the store is keyed by column NAME.
    """
    path = Path(__file__).with_name("column_descriptions.yaml")
    if not path.exists():
        return {}
    import yaml

    store = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {
        name: text.strip() for name, text in store.items() if isinstance(text, str) and text.strip()
    }


@lru_cache(maxsize=1)
def _games_in_repo() -> pl.DataFrame | None:
    path = REPO_ROOT / MASTERS["games_in_data_repo"]
    if not path.exists():
        return None
    try:
        return pl.read_parquet(path)
    except Exception:
        return None


def release_status(tag: str | None, *, live: bool) -> dict[str, str]:
    """Last-published info for a release tag. Empty when offline or missing."""
    if not live or tag is None:
        return {}
    try:
        out = subprocess.run(
            ["gh", "release", "view", tag, "--repo", RELEASE_REPO, "--json", "publishedAt,assets"],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        if out.returncode != 0:
            return {}
        data = json.loads(out.stdout)
        assets = data.get("assets") or []
        # `publishedAt` is when the TAG was created, which for a rolling
        # release is stale; the newest asset timestamp is the honest value.
        updated = max((a.get("updatedAt") or "" for a in assets), default="")
        return {
            "published": updated[:10],
            "created": (data.get("publishedAt") or "")[:10],
            "assets": str(len(assets)),
        }
    except Exception:
        return {}


def column_table(dataset: str) -> str:
    """The ``col_name | type | description`` table for one dataset."""
    if dataset not in MODELS:
        return "_No published asset to derive a schema from yet; no model._\n"
    descriptions = _descriptions()
    lines = ["| col_name | type | description |", "|---|---|---|"]
    for name, dtype in polars_schema(dataset).items():
        lines.append(f"| `{name}` | {dtype} | {descriptions.get(name, '')} |")
    return "\n".join(lines) + "\n"


def coverage_table(dataset: str) -> str:
    """Per-season game counts for game-level datasets, from the manifest."""
    games = _games_in_repo()
    if dataset in MASTERS:
        if games is None:
            return "_No committed manifest in this checkout._\n"
        seasons = games["season"].n_unique()
        return f"_{games.height:,} games across {seasons} seasons (committed)._\n"
    spec = BY_KEY[dataset]
    flag = f"in_{dataset}"
    # The floor belongs on the page regardless of which coverage rendering runs.
    # CI has no committed manifest, so the early return below is the branch that
    # actually renders there -- omitting the note from it published a page whose
    # only statement about coverage was the release link.
    floor_note = (
        f"\n_Seasons before {spec.first_season} are not built or published; see Caveats._\n"
        if spec.first_season is not None
        else ""
    )
    if spec.level != "game" or games is None or flag not in games.columns:
        return (
            f"_Coverage is tracked per release asset on "
            f"[`{spec.release_tag}`]({RELEASE_URL}/{spec.release_tag})._\n" + floor_note
        )
    counts = (
        games.group_by("season")
        .agg(pl.col(flag).sum().alias("games"), pl.len().alias("of"))
        .sort("season")
    )
    keep = set(_available(dataset, counts["season"]).to_list())
    counts = counts.filter(pl.col("season").is_in(list(keep)))
    lines = ["| season | games built | games known |", "|---:|---:|---:|"]
    for row in counts.to_dicts():
        lines.append(f"| {row['season']} | {row['games']:,} | {row['of']:,} |")
    return "\n".join(lines) + "\n" + floor_note


def _available(dataset: str, seasons: pl.Series) -> pl.Series:
    """Drop seasons the registry refuses to build (``first_season``).

    The manifest records raw-capture presence, which for ``officials`` runs back
    to 1997 even though nothing before 2004 is buildable or published. Without
    this filter the page reports a coverage the release does not have -- and
    ``Seasons built`` is one of the volatile fields the drift gate skips, so
    nothing else would catch it.
    """
    floor = BY_KEY[dataset].first_season if dataset in BY_KEY else None
    if floor is None:
        return seasons
    return seasons.filter(seasons.cast(pl.Utf8).str.slice(0, 4).cast(pl.Int32) >= floor)


def _seasons_built(dataset: str) -> str:
    games = _games_in_repo()
    flag = f"in_{dataset}"
    if games is None or flag not in games.columns:
        return ""
    seasons = games.filter(pl.col(flag) == True)["season"].unique().sort()  # noqa: E712
    seasons = _available(dataset, seasons)
    if seasons.is_empty():
        return ""
    count = len(seasons)
    if count == 1:
        return f"{seasons[0]} (1 season)"
    # Seasons are bare-year strings ("2023"); contiguity is judged on the
    # year so a sparse range is labelled as such rather than implying a
    # completeness that isn't there.
    years = sorted(int(str(s)[:4]) for s in seasons)
    contiguous = count == years[-1] - years[0] + 1
    span = f"{seasons[0]}–{seasons[-1]} ({count} seasons"
    return span + (")" if contiguous else ", non-contiguous)")


def _caveats_section(dataset: str) -> str:
    """The ``## Caveats`` block, or "" for a dataset that needs no warning."""
    text = CAVEATS.get(dataset)
    return f"## Caveats\n\n{text}\n\n" if text else ""


def dataset_page(dataset: str, *, live: bool) -> str:
    if dataset in MASTERS:
        return _master_page(dataset)
    spec = BY_KEY[dataset]
    status = release_status(spec.release_tag, live=live)
    seasons = _seasons_built(dataset)
    # The tag's reader-facing description, where there is one (same text the
    # release body carries).
    notes = RELEASE_NOTES.get(spec.release_tag)
    blurb = f"\n{notes}\n" if notes else ""

    return f"""# `{dataset}`

{spec.wehoop_type} — `{spec.endpoint or "derived"}` ({spec.level}-level).
{blurb}
| | |
|---|---|
| **Builder** | [`{BUILDER[dataset]}`]({"../../" + BUILDER[dataset]}) |
| **Release tag** | [`{spec.release_tag}`]({RELEASE_URL}/{spec.release_tag}) |
| **File stem** | `{spec.stem}_{{season}}.{{parquet,csv,rds}}` |
| **Seasons built** | {seasons or "—"} |
| **Last published** | {status.get("published") or "—"} (newest release asset) |
| **Tag created** | {status.get("created") or "—"} |
| **Release assets** | {status.get("assets") or "—"} |

## Automation

{NIGHTLY_AUTOMATION if dataset in NIGHTLY_ONLY else AUTOMATION}

{_caveats_section(dataset)}## Columns

{column_table(dataset)}
## Coverage

{coverage_table(dataset)}"""


def _master_page(dataset: str) -> str:
    return f"""# `{dataset}`

Stage-99 schedule-master artifact (spec D34/D36): {"every game the schedule knows about — the denominator" if dataset == "schedule_master" else "only games present in at least one compilation — the numerator, what consumers join against"}. The ``in_*`` flag set is derived from the dataset registry, never hand-listed. Republished on [`wnba_stats_schedules`]({RELEASE_URL}/wnba_stats_schedules) alongside the yearly schedule files.

| | |
|---|---|
| **Builder** | [`{BUILDER[dataset]}`]({"../../" + BUILDER[dataset]}) |
| **Committed at** | `{MASTERS[dataset]}` |

## Automation

{AUTOMATION}

## Columns

{column_table(dataset)}
## Coverage

{coverage_table(dataset)}"""


def summary_table(*, live: bool) -> str:
    """The block embedded in README.md and CLAUDE.md."""
    lines = [
        "| Script | Dataset | Release tag | Last published |",
        "|---|---|---|---|",
    ]
    for dataset in sorted(PAGES, key=lambda k: BUILDER[k]):
        builder = BUILDER[dataset]
        if dataset in MASTERS:
            where = f"`{MASTERS[dataset]}` (committed)"
            published = "—"
        else:
            spec = BY_KEY[dataset]
            status = release_status(spec.release_tag, live=live)
            where = f"[`{spec.release_tag}`]({RELEASE_URL}/{spec.release_tag})"
            published = status.get("published", "—")
        lines.append(
            f"| [`{builder}`]({builder}) "
            f"| [`{dataset}`](docs/datasets/{dataset}.md) "
            f"| {where} "
            f"| {published} |"
        )
    return "\n".join(lines)


#: Lines whose values move on every publish/data commit; the drift gate
#: ignores them so a daily run cannot red an unrelated PR.
_VOLATILE = ("**Last published**", "**Tag created**", "**Release assets**", "**Seasons built**")


def _without_status(text: str) -> str:
    """Strip publish-status and coverage values; compare structure only.

    Coverage derives from the committed master parquet, which the daily build
    restamps -- and which CI's sparse checkout may not even have. Structure
    and columns are what the gate is for.
    """
    kept: list[str] = []
    in_coverage = False
    for line in text.splitlines():
        if line.startswith("## "):
            in_coverage = line.startswith("## Coverage")
        if in_coverage and (line.startswith("|") or line.startswith("_")):
            continue
        if any(marker in line for marker in _VOLATILE):
            continue
        # The summary table's trailing "| <date> |" column moves too; drop it.
        if line.startswith("| [`") and line.count("|") >= 5:
            line = "|".join(line.split("|")[:-2]) + "|"
        kept.append(line)
    return "\n".join(kept)


def _replace_block(text: str, block: str) -> str:
    if BEGIN not in text or END not in text:
        return text.rstrip() + f"\n\n## Datasets\n\n{BEGIN}\n{block}\n{END}\n"
    head, _, rest = text.partition(BEGIN)
    _, _, tail = rest.partition(END)
    return f"{head}{BEGIN}\n{block}\n{END}{tail}"


def generate(*, check: bool = False, live: bool = True) -> int:
    """Write (or verify) every generated doc. Returns 0 when in sync."""
    stale: list[str] = []
    DOCS_DIR.mkdir(parents=True, exist_ok=True)

    wanted: dict[Path, str] = {DOCS_DIR / f"{d}.md": dataset_page(d, live=live) for d in PAGES}
    block = summary_table(live=live)
    for name in ("README.md", "CLAUDE.md"):
        path = REPO_ROOT / name
        if path.exists():
            wanted[path] = _replace_block(path.read_text(encoding="utf-8"), block)

    for path, content in wanted.items():
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == content:
            continue
        if check:
            if current is not None and _without_status(current) == _without_status(content):
                continue
            stale.append(str(path.relative_to(REPO_ROOT)))
        else:
            path.write_text(content, encoding="utf-8", newline="")

    if check and stale:
        print("::error ::generated docs are stale; run `uv run python -m wnba_data_build.docs`")
        for item in stale:
            print(f"  {item}")
        return 1
    if not check:
        print(f"wrote {len(wanted)} generated file(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate per-dataset documentation.")
    parser.add_argument("--check", action="store_true", help="Fail if anything is stale")
    parser.add_argument(
        "--no-live",
        action="store_true",
        help="Skip `gh release view` (offline; status columns render as em dashes)",
    )
    args = parser.parse_args(argv)
    return generate(check=args.check, live=not args.no_live)


if __name__ == "__main__":
    raise SystemExit(main())
