"""CLI entrypoint for wnba_model_publish.

Usage::

    python -m wnba_model_publish impact \\
        --seasons 1997:2026 \\
        --out out/impact \\
        [--lineup-source auto] \\
        [--cache-dir /data/wnba_possessions] \\
        [--tag wnba_player_impact] \\
        [--repo sportsdataverse/sportsdataverse-data] \\
        [--dry-run]

    python -m wnba_model_publish upload \\
        --dir out/impact \\
        --tag wnba_player_impact \\
        [--pattern "*.parquet"] \\
        [--repo sportsdataverse/sportsdataverse-data] \\
        [--dry-run]

``impact`` compiles each season's possessions (cached + resumable via the
per-game parquet cache), runs the impact model suite, writes one
``wnba_player_impact_{season}.parquet`` per season plus a model-card sidecar,
and uploads the built seasons to the release tag. With ``--raw-store-dir``
pointing at a committed ``wehoop-wnba-stats-raw/wnba_stats/json`` tree the
build is offline except for the player-variant leaguegamelog call.

``current-impact`` builds the weekly WNBA current rating (``wnba_current_impact_{season}``) offline
from the committed possessions and raw store, and uploads it with ``--publish``::

    python -m wnba_model_publish current-impact --seasons 2007:2026 --out out/ci \\
        --raw-store-dir ../wehoop-wnba-stats-raw/wnba_stats/json [--publish | --dry-run]

``shot-value`` (``wnba_shot_value``: expected points per shooter and team from the committed shots) and
``playtype-impact`` (``wnba_playtype_impact``: matchup defensive RAPM from the committed matchups) build
offline the same way and upload only with ``--publish``::

    python -m wnba_model_publish shot-value --seasons 1997:2026 --out out/sv [--publish | --dry-run]
    python -m wnba_model_publish playtype-impact --seasons 2023:2026 --out out/pt [--publish | --dry-run]

``upload`` publishes an already-built directory without recomputing
anything; with ``--dry-run`` it is fully network-free (hermetic).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from wnba_data_build.publish import plan_uploads, upload_artifacts

from . import gates
from .gates import check_publish_floors

_REPO_DEFAULT = "sportsdataverse/sportsdataverse-data"

_IMPACT_RELEASE_NOTES = (
    "WNBA player-impact model outputs (RAPM / adj-RAPM / SPM / BPM / DARKO / WAR; "
    "one parquet per season, one row per player-season-season_type (Regular "
    "Season + Playoffs); stats.wnba.com-sourced; Python-built "
    "by wehoop-wnba-stats-data/python/wnba_model_publish)."
)

_CURRENT_RELEASE_NOTES = (
    "WNBA current impact (NM-0407): each player's expected offense / defense impact per 100 "
    "possessions at opening night and every 7 days after it, from the games before the date "
    "only (box prior v2 plus a Kalman-filtered deviation; sportsdataverse wnba_current_impact). "
    "Zero is league average: on each date the ratings average zero over the possessions of the 365 "
    "days before it. "
    "One parquet per season, one row per player per as-of date; Python-built by "
    "wehoop-wnba-stats-data/python/wnba_model_publish current-impact)."
)

_SHOT_VALUE_RELEASE_NOTES = (
    "WNBA shot value: each regular-season field goal's expected points from its zone's league make rate "
    "that season (sportsdataverse wnba_shot_value zone model; zones derived from the shot location), summed "
    "per shooter (wnba_shot_value_players_{season}: points above expected, regressed talent, shot-selection "
    "quality) and per team (wnba_shot_value_teams_{season}), plus wnba_shot_value_card.json. talent_pct uses "
    "sdv-py's unfitted k=60 placeholder shrinkage for the WNBA; point estimates only, no standard errors. "
    "Python-built by wehoop-wnba-stats-data/python/wnba_model_publish shot-value."
)

_PLAYTYPE_RELEASE_NOTES = (
    "WNBA playtype impact: matchup defensive RAPM per defender (wnba_playtype_impact_matchup_drapm_{season}, "
    "sportsdataverse wnba_matchup_drapm on stats.wnba.com leagueseasonmatchups regular-season totals, "
    "2023 on; points allowed per 100 matchup possessions vs the average defender, higher = better; no "
    "standard error), plus wnba_playtype_impact_card.json. Foul drawing and expected turnovers are not built "
    "for the WNBA: both need a Synergy play-type mix, and stats.wnba.com synergyplaytypes returns 0 rows. "
    "Python-built by wehoop-wnba-stats-data/python/wnba_model_publish playtype-impact."
)



def _parse_seasons(spec: str) -> list[int]:
    """Parse a ``"start:end"`` (inclusive) or single ``"year"`` season spec.

    Args:
        spec: Either ``"2022:2024"`` (inclusive range) or a single ``"2023"``.

    Returns:
        Ascending list of seasons.

    Raises:
        argparse.ArgumentTypeError: On malformed input or an inverted range.
    """
    try:
        if ":" in spec:
            lo_s, hi_s = spec.split(":", 1)
            lo, hi = int(lo_s), int(hi_s)
        else:
            lo = hi = int(spec)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid --seasons {spec!r}: expected 'YYYY' or 'YYYY:YYYY'") from exc
    if hi < lo:
        raise argparse.ArgumentTypeError(f"invalid --seasons {spec!r}: end {hi} precedes start {lo}")
    return list(range(lo, hi + 1))


SEASON_TYPES: tuple[str, ...] = ("Regular Season", "Playoffs")


def _parse_season_types(spec: str) -> list[str]:
    """Comma-separated stats.wnba.com SeasonType strings -> validated list.

    Only "Regular Season" and "Playoffs" are supported.

    Args:
        spec: e.g. ``"Regular Season,Playoffs"``.

    Returns:
        Season types in canonical build order (RS before PO).

    Raises:
        argparse.ArgumentTypeError: On an unknown or empty season type, or on
            "Playoffs" without "Regular Season" (see below).
    """
    parts = [p.strip() for p in spec.split(",") if p.strip()]
    if not parts:
        raise argparse.ArgumentTypeError("--season-types must not be empty")
    unknown = [p for p in parts if p not in SEASON_TYPES]
    if unknown:
        raise argparse.ArgumentTypeError(f"invalid --season-types {unknown!r}: expected any of {list(SEASON_TYPES)}")
    # canonical order: the PO pass reuses fitted values from the RS pass
    canonical = [t for t in SEASON_TYPES if t in parts]
    if "Playoffs" in canonical and "Regular Season" not in canonical:
        # A Playoffs pass structurally cannot run alone: it reuses the SPM
        # `coef` and `pts_per_win` fitted by the Regular Season pass in the
        # same invocation. Without RS, the builder hits a bare
        # `assert coef is not None` deep in the build -- and asserts vanish
        # under `python -O`. Reject this here, at parse time.
        raise argparse.ArgumentTypeError(
            "--season-types 'Playoffs' requires 'Regular Season' in the same "
            "run: the Playoffs pass reuses the SPM coef and pts_per_win fitted "
            "by the Regular Season pass, so it cannot run alone. Pass "
            "'Regular Season,Playoffs' (or 'Regular Season' alone)."
        )
    return canonical


def _add_repo_dry(p: argparse.ArgumentParser) -> None:
    """Attach the shared ``--repo`` + ``--dry-run`` options to a subparser."""
    p.add_argument(
        "--repo",
        default=_REPO_DEFAULT,
        help="Target GitHub repository (owner/name).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Build/plan but do not upload.",
    )


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="wnba_model_publish")
    sub = ap.add_subparsers(dest="cmd", required=True)

    imp = sub.add_parser(
        "impact",
        help="Build + upload per-season WNBA player-impact tables (RAPM/adj-RAPM/SPM/BPM/DARKO/WAR).",
    )
    imp.add_argument(
        "--seasons",
        required=True,
        type=_parse_seasons,
        help="WNBA season calendar years (2024 = the 2024 summer season). "
        "Range 'YYYY:YYYY' (inclusive, e.g. '1997:2026') or a single 'YYYY'; "
        "seasons are built earliest-to-latest so multi-season priors flow "
        "forward.",
    )
    imp.add_argument(
        "--out",
        required=True,
        help="Output directory for wnba_player_impact_{season}.parquet files.",
    )
    imp.add_argument(
        "--lineup-source",
        default="auto",
        help="Passed through to the possession compile (default 'auto').",
    )
    imp.add_argument(
        "--cache-dir",
        default=None,
        help="Possession per-game parquet cache directory "
        "(default: $SDV_PY_WNBA_CACHE_DIR or ~/.sdv_py_wnba_cache/possessions).",
    )
    imp.add_argument(
        "--delay-s",
        type=float,
        default=float(os.environ.get("SDV_WNBA_DELAY_S", "0.6")),
        help="Sleep between live per-game fetches, seconds "
        "(default: $SDV_WNBA_DELAY_S or 0.6). The stats.wnba.com request "
        "budget (~250 req/10min) is SHARED with the R daily scraper -- use ~7 "
        "for an unattended multi-season backfill.",
    )
    imp.add_argument(
        "--season-types",
        type=_parse_season_types,
        default=list(SEASON_TYPES),
        help="Comma-separated season types to build "
        '(default: "Regular Season,Playoffs"). Rows are tagged with a '
        "season_type column. Pass 'Regular Season' alone to reproduce a "
        "regular-season-only build for diffing.",
    )
    imp.add_argument(
        "--replacement-level",
        type=float,
        default=-2.0,
        help="WAR replacement level, points per 100 possessions "
        "(default -2.0, the basketball-reference VORP convention).",
    )
    imp.add_argument(
        "--no-proxy",
        action="store_true",
        help="Fetch stats.wnba.com DIRECTLY instead of through the ProxyBonanza pool. "
        "Only correct from a residential IP -- stats.wnba.com HANGS (does not error) on "
        "datacenter/cloud IPs, so an unattended/droplet run without a proxy will stall, "
        "not fail loudly. Default: rotate through the pool (PROXY_ENDPOINT/_KEY/_PKG).",
    )
    imp.add_argument(
        "--raw-store-dir",
        default=os.environ.get("SDV_PY_WNBA_RAW_JSON_DIR"),
        metavar="DIR_OR_URL",
        help="Read committed wehoop-wnba-stats-raw JSON instead of the live API: a local "
        "wnba_stats/json checkout OR an http(s):// base such as "
        "https://raw.githubusercontent.com/sportsdataverse/wehoop-wnba-stats-raw/main/wnba_stats/json "
        "(or a CDN mirror). Serves per-game payloads, game discovery, "
        "playerindex, biostats, and the team leaguegamelog captures from the "
        "committed tree; the player-variant leaguegamelog call still goes live. "
        "Defaults to $SDV_PY_WNBA_RAW_JSON_DIR.",
    )
    imp.add_argument("--tag", default="wnba_player_impact", help="GitHub release tag.")
    _add_repo_dry(imp)

    g = sub.add_parser(
        "gates",
        help="Evaluate the publish floors against a built directory or the published release.",
    )
    g.add_argument("--seasons", default="1997:2026", help="Calendar seasons, e.g. 2025 or 2024:2026.")
    g.add_argument("--dir", default=None, help="Built artifact directory (default: read the release).")
    g.add_argument("--from-release", action="store_true", help="Read the published release assets.")
    g.add_argument("--json-out", default=None, help="Write the full report JSON here.")

    sc = sub.add_parser(
        "spm-coefficients",
        help="Rebuild the SPM coefficient sidecar from published seasons + the committed raw store.",
    )
    sc.add_argument("--seasons", default="1997:2026", help="Calendar seasons, e.g. 2025 or 2024:2026.")
    sc.add_argument("--raw-store-dir", required=True, help="Local wehoop-wnba-stats-raw checkout (offline).")
    sc.add_argument("--out", required=True, help="Directory to write the sidecar into.")

    sm = sub.add_parser(
        "spm-merge",
        help="Make a built dir's SPM sidecar the canonical one: the release's records + --seasons from the build.",
    )
    sm.add_argument("--dir", required=True, help="Built artifact directory (holds the build's sidecar).")
    sm.add_argument("--seasons", required=True, help="The seasons being PUBLISHED, e.g. 2026 or 2024:2026.")
    sm.add_argument("--tag", default="wnba_player_impact", help="GitHub release tag.")
    sm.add_argument("--repo", default=_REPO_DEFAULT, help="GitHub repo owning the release.")

    cm = sub.add_parser(
        "card-merge",
        help="Make a built dir's model card the canonical one: the release's card + --seasons from the build.",
    )
    cm.add_argument("--dir", required=True, help="Built artifact directory (holds the build's card).")
    cm.add_argument("--seasons", required=True, help="The seasons being PUBLISHED, e.g. 2026 or 2024:2026.")
    cm.add_argument("--tag", default="wnba_player_impact", help="GitHub release tag.")
    cm.add_argument("--repo", default=_REPO_DEFAULT, help="GitHub repo owning the release.")

    ci = sub.add_parser(
        "current-impact",
        help="Build (+ upload) the weekly current rating, wnba_current_impact_{season}.parquet.",
    )
    ci.add_argument("--seasons", required=True, type=_parse_seasons, help="Calendar seasons to write, 2007 or later.")
    ci.add_argument("--out", required=True, help="Output directory.")
    ci.add_argument(
        "--raw-store-dir",
        default=os.environ.get("SDV_PY_WNBA_RAW_JSON_DIR") or None,
        required=not os.environ.get("SDV_PY_WNBA_RAW_JSON_DIR"),
        help="Committed wehoop-wnba-stats-raw JSON (local dir or http(s) base). Offline only: "
        "a capture missing from the store fails the run.",
    )
    ci.add_argument(
        "--poss-dir",
        default=None,
        help="Possessions directory (default: this repo's wnba_stats/possessions/parquet).",
    )
    ci.add_argument("--tag", default="wnba_current_impact", help="GitHub release tag.")
    ci.add_argument("--publish", action="store_true", help="Upload the built seasons to --tag.")
    _add_repo_dry(ci)

    sv = sub.add_parser(
        "shot-value",
        help="Build (+ upload) expected points per shooter and team, wnba_shot_value_{players,teams}_{season}.",
    )
    sv.add_argument("--seasons", required=True, type=_parse_seasons, help="Calendar seasons, 1997 or later.")
    sv.add_argument("--out", required=True, help="Output directory.")
    sv.add_argument("--shots-dir", default=None, help="Shots directory (default: this repo's wnba_stats/shots/parquet).")
    sv.add_argument("--tag", default="wnba_shot_value", help="GitHub release tag.")
    sv.add_argument("--publish", action="store_true", help="Upload the built seasons to --tag.")
    sv.add_argument(
        "--allow-partial",
        action="store_true",
        help="The newest season is in progress: its row floor waits until July 1, then scales with games played.",
    )
    _add_repo_dry(sv)

    pt = sub.add_parser(
        "playtype-impact",
        help="Build (+ upload) matchup defensive RAPM, wnba_playtype_impact_matchup_drapm_{season}.",
    )
    pt.add_argument("--seasons", required=True, type=_parse_seasons, help="Calendar seasons, 2023 or later.")
    pt.add_argument("--out", required=True, help="Output directory.")
    pt.add_argument(
        "--matchups-dir", default=None, help="Matchups directory (default: this repo's wnba_stats/matchups/parquet)."
    )
    pt.add_argument("--tag", default="wnba_playtype_impact", help="GitHub release tag.")
    pt.add_argument("--publish", action="store_true", help="Upload the built seasons to --tag.")
    pt.add_argument(
        "--allow-partial",
        action="store_true",
        help="The newest season is in progress: its row floor waits until July 1, then scales with games played.",
    )
    _add_repo_dry(pt)

    gs = sub.add_parser(
        "game-stints",
        help="Build (+ upload) per-game player stints, lineup units and on/off, "
        "wnba_game_{stints,units,on_off}_{season} (stage 12).",
    )
    gs.add_argument("--seasons", required=True, type=_parse_seasons, help="Calendar seasons, 1997 or later.")
    gs.add_argument("--out", required=True, help="Output directory, empty or not there yet.")
    gs.add_argument(
        "--publish",
        action="store_true",
        help="Upload every built season to its table's release tag (new tags: the first publish is the owner's call).",
    )
    _add_repo_dry(gs)

    up = sub.add_parser(
        "upload",
        help="Upload an already-built artifact directory to a release (no recompute; --dry-run is fully network-free).",
    )
    up.add_argument(
        "--dir",
        required=True,
        dest="artifacts_dir",
        help="Directory containing the built artifacts.",
    )
    up.add_argument("--tag", required=True, help="GitHub release tag.")
    up.add_argument(
        "--pattern",
        default="*.parquet",
        help="Glob (relative to --dir) selecting the assets to upload.",
    )
    _add_repo_dry(up)

    return ap


def _print_result(res: dict, repo: str, tag: str, dry_run: bool) -> None:
    suffix = " (dry-run)" if dry_run else ""
    failed = res.get("failed") or []
    failed_part = f" failed={len(failed)}" if failed else ""
    print(f"publish: uploaded={res['uploaded']} files={len(res['files'])}{failed_part} -> {repo}:{tag}{suffix}")


def _publish_built(args, built: list[dict], prefix: str, notes: str, card: Path | None = None) -> int:
    """Upload a by-hand stage's built seasons (current-impact, shot-value, playtype-impact).

    Nothing built exits 0; without ``--publish`` or ``--dry-run`` nothing is uploaded; an ``--out`` holding
    another table's files for those seasons is refused (the uploader picks files by season and extension).
    A model *card* is merged onto the release's (``--publish`` only; a dry run stays offline) and uploaded
    only after every data file uploaded cleanly: it describes the seasons on the release.
    """
    if not built:
        print(f"{args.cmd}: no season built (no games yet); nothing to publish")
        return 0
    if not (args.publish or args.dry_run):
        print(f"publish: skipped seasons={len(built)} -> {args.out} (pass --publish or --dry-run)")
        return 0
    seasons = [b["season"] for b in built]
    exts = ("parquet", "rds", "csv")
    stray = [f.name for f in plan_uploads(args.out, seasons=seasons, exts=exts) if not f.name.startswith(prefix)]
    if stray:
        raise SystemExit(f"{args.cmd}: {args.out} holds other tables' files {stray[:3]}; use an empty --out")
    if card is not None and not args.dry_run:
        from .builders import published_model_card
        from .stages import merge_card

        merge_card(card, published_model_card(args.repo, args.tag, card_name=card.name))
    res = upload_artifacts(args.out, args.tag, args.repo, seasons=seasons, exts=exts, notes=notes, dry_run=args.dry_run)
    _print_result(res, args.repo, args.tag, args.dry_run)
    if res.get("failed"):
        if card is not None:
            print(f"publish: {len(res['failed'])} data uploads failed; {card.name} not uploaded")
        return 1
    if card is not None:
        card_res = upload_artifacts(
            args.out, args.tag, args.repo, pattern=card.name, notes=notes, dry_run=args.dry_run
        )
        _print_result(card_res, args.repo, args.tag, args.dry_run)
        return 1 if card_res.get("failed") else 0
    return 0


def _resolve_proxy_provider(no_proxy: bool, raw_store_dir: str | None = None):
    """Build the rotating proxy provider, or ``None`` for a direct (residential) run.

    Proxy is the DEFAULT: stats.wnba.com hangs rather than errors on datacenter IPs,
    so an unattended run that silently forgot its proxy would stall for hours instead
    of failing. Refusing to start beats hanging. ``--no-proxy`` is the explicit opt-out.

    A configured ``raw_store_dir`` is the other opt-out, and the one CI uses. The
    store answers the fetches, so demanding proxy credentials up front would abort
    exactly the runs this exists to enable -- a GitHub Actions build with the
    committed captures and no ``PROXY_*`` secrets. Missing proxies therefore warn
    instead of exiting; a genuine store miss still needs the network, so the
    warning says so rather than implying the run is guaranteed offline.
    """
    if no_proxy:
        print("impact: --no-proxy -- fetching stats.wnba.com directly (residential IP only)")
        return None

    from wnba_data_build.scrape.proxy import RoundRobin, load_proxies

    proxies = load_proxies()
    if not proxies and raw_store_dir:
        print(
            "impact: no proxies configured -- proceeding because --raw-store-dir is set, "
            "so the committed captures serve the fetches. A season MISSING from the store "
            "would fall through to stats.wnba.com unproxied and hang on a datacenter IP."
        )
        return None
    if not proxies:
        raise SystemExit(
            "impact: no proxies available (PROXY_ENDPOINT / PROXY_KEY / PROXY_PKG unset "
            "or the vendor API is unreachable). stats.wnba.com HANGS on datacenter IPs, so "
            "this would stall rather than fail. Set the proxy env vars, pass --raw-store-dir "
            "to serve the fetches from committed captures, or pass --no-proxy "
            "if you are on a residential IP."
        )
    print(f"impact: rotating through {len(proxies)} proxies")
    return RoundRobin(proxies).next


#: Left in a folder built with ``SDV_BOX_PRIOR_HEIGHT_FREE=1``: nothing in a folder that holds it is uploaded.
HEIGHT_FREE_MARK = "BOX_PRIOR_HEIGHT_FREE_NOT_PUBLISHED"
#: These upload unless ``--dry-run`` is passed; every other command uploads only with ``--publish``.
_UPLOADS_BY_DEFAULT = ("impact", "upload")


def _keep_height_free_unpublished(args) -> None:
    """Stop any upload of a build made without height, and mark the folder such a build writes.

    The box prior columns and the current rating built with ``current_impact.HEIGHT_FREE_ENV`` are for
    comparison only (models/REGISTRY.md): publishing them is an owner decision and a republish of every season.
    ``impact`` and ``upload`` publish by default here, so with the variable set they run only with ``--dry-run``.
    """
    from .current_impact import HEIGHT_FREE_ENV, height_free

    # The one folder a command builds into or uploads from: --out, or `upload --dir`.
    folder = getattr(args, "out", None) or getattr(args, "artifacts_dir", None)
    marked = folder is not None and (Path(folder) / HEIGHT_FREE_MARK).exists()
    uploads = not getattr(args, "dry_run", False) and (
        args.cmd in _UPLOADS_BY_DEFAULT or getattr(args, "publish", False)
    )
    if uploads and (height_free() or marked):
        why = f"{HEIGHT_FREE_ENV}=1 is set" if height_free() else f"{folder} holds a build made without height"
        raise SystemExit(
            f"{args.cmd}: {why}, and that version is not published (models/REGISTRY.md). "
            f"Pass --dry-run to build or plan only; to publish, unset {HEIGHT_FREE_ENV} and build into a fresh folder."
        )
    if height_free() and args.cmd in ("impact", "current-impact"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / HEIGHT_FREE_MARK).write_text(
            f"built with {HEIGHT_FREE_ENV}=1; not for upload\n", encoding="utf-8"
        )
        print(f"{args.cmd}: {HEIGHT_FREE_ENV}=1, box priors without height and position; build only")


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    _keep_height_free_unpublished(args)
    if args.cmd == "impact":
        from .builders import build_wnba_player_impact

        built = build_wnba_player_impact(
            args.seasons,
            args.out,
            proxy_provider=_resolve_proxy_provider(args.no_proxy, args.raw_store_dir),
            lineup_source=args.lineup_source,
            cache_dir=args.cache_dir,
            delay_s=args.delay_s,
            season_types=args.season_types,
            replacement_level=args.replacement_level,
            raw_store_dir=args.raw_store_dir,
        )
        total_rows = sum(b["rows"] for b in built)
        if built:
            # Publish floors (models/REGISTRY.md). Runs on EVERY invocation, not
            # only the publishing ones: a build whose gates fail must be visible
            # in the ad-hoc run that produced it, not first at upload time.
            check_publish_floors(
                Path(args.out),
                [b["season"] for b in built],
                replacement_level=args.replacement_level,
            )
        if built and not args.dry_run:
            # Both json sidecars on the release are canonical (the SPM sidecar: one
            # record per published season; the card: every published season + the
            # full-history gates); a partial build must overlay its seasons, not
            # replace them. Merged before ANY upload, so an unreadable release copy
            # blocks the publish instead of half-completing it. A --dry-run here is
            # the nightly's build-only step, so it does not merge: preview with
            # `card-merge --dir <out> --seasons <published>`.
            from .builders import (
                merge_model_card,
                merge_spm_coefficients,
                published_model_card,
                published_spm_coefficients,
            )

            seasons = [b["season"] for b in built]
            merge_spm_coefficients(Path(args.out), seasons, published_spm_coefficients(args.repo, args.tag))
            merge_model_card(Path(args.out), seasons, published_model_card(args.repo, args.tag))
        res = upload_artifacts(
            args.out,
            args.tag,
            args.repo,
            seasons=[b["season"] for b in built],
            notes=_IMPACT_RELEASE_NOTES,
            dry_run=args.dry_run,
        )
        card_res = upload_artifacts(
            args.out,
            args.tag,
            args.repo,
            # Both json sidecars: the model card and the additive SPM coefficient
            # vector (feature names + coefficients + train-time fit metrics).
            pattern="*.json",
            notes=_IMPACT_RELEASE_NOTES,
            dry_run=args.dry_run,
        )
        suffix = " (dry-run)" if args.dry_run else ""
        failed = list(res.get("failed") or []) + list(card_res.get("failed") or [])
        failed_part = f" failed={len(failed)}" if failed else ""
        print(
            f"publish: seasons={len(built)} rows={total_rows} "
            f"uploaded={res['uploaded'] + card_res['uploaded']} "
            f"files={len(res['files']) + len(card_res['files'])}"
            f"{failed_part} -> {args.repo}:{args.tag}{suffix}"
        )
        if failed:  # a --clobber that failed half way leaves an asset missing: never a green run
            print(f"publish: failed: {failed}", file=sys.stderr)
            return 1
    elif args.cmd == "gates":
        import json as _json

        seasons = _parse_seasons(args.seasons)
        frames = (
            gates.load_frames_from_release(seasons)
            if (args.from_release or not args.dir)
            else gates.load_frames_from_dir(Path(args.dir), seasons)
        )
        report = gates.gate_report(frames)
        print(gates.format_report(report))
        if args.json_out:
            Path(args.json_out).write_text(_json.dumps(report, indent=2), encoding="utf-8")
        return 1 if any(c["status"] == "FAIL" for c in report["checks"]) else 0
    elif args.cmd == "spm-coefficients":
        from .builders import spm_coefficients_from_frames, write_spm_coefficients

        frames = gates.load_frames_from_release(_parse_seasons(args.seasons))
        records = spm_coefficients_from_frames(frames, raw_store_dir=args.raw_store_dir)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        path = write_spm_coefficients(out, records)
        print(f"spm-coefficients: {len(records)} seasons -> {path}")
    elif args.cmd == "spm-merge":
        from .builders import merge_spm_coefficients, published_spm_coefficients

        seasons = _parse_seasons(args.seasons)
        path = merge_spm_coefficients(Path(args.dir), seasons, published_spm_coefficients(args.repo, args.tag))
        print(f"spm-merge: {seasons} onto the published sidecar -> {path}")
    elif args.cmd == "card-merge":
        from .builders import merge_model_card, published_model_card

        merge_model_card(Path(args.dir), _parse_seasons(args.seasons), published_model_card(args.repo, args.tag))
    elif args.cmd == "current-impact":
        from .current_impact import POSS_DIR, build_wnba_current_impact

        built = build_wnba_current_impact(
            args.seasons,
            args.out,
            raw_store_dir=args.raw_store_dir,
            poss_dir=Path(args.poss_dir) if args.poss_dir else POSS_DIR,
        )
        return _publish_built(args, built, "wnba_current_impact_", _CURRENT_RELEASE_NOTES)
    elif args.cmd == "shot-value":
        from .shot_value import CARD, DATASET, SHOTS_DIR, build_wnba_shot_value
        from .stages import write_card

        shots_dir = Path(args.shots_dir) if args.shots_dir else SHOTS_DIR
        built = build_wnba_shot_value(
            args.seasons, args.out, shots_dir=shots_dir, allow_partial=args.allow_partial
        )
        card = write_card(DATASET, Path(args.out), built, CARD) if built else None
        return _publish_built(args, built, f"{DATASET}_", _SHOT_VALUE_RELEASE_NOTES, card)
    elif args.cmd == "playtype-impact":
        from .playtype_impact import CARD, DATASET, MATCHUPS_DIR, build_wnba_playtype_impact
        from .stages import write_card

        matchups_dir = Path(args.matchups_dir) if args.matchups_dir else MATCHUPS_DIR
        built = build_wnba_playtype_impact(
            args.seasons, args.out, matchups_dir=matchups_dir, allow_partial=args.allow_partial
        )
        card = write_card(DATASET, Path(args.out), built, CARD) if built else None
        return _publish_built(args, built, f"{DATASET}_", _PLAYTYPE_RELEASE_NOTES, card)
    elif args.cmd == "game-stints":
        from . import game_stints

        return game_stints.run(args)
    elif args.cmd == "upload":
        res = upload_artifacts(
            args.artifacts_dir,
            args.tag,
            args.repo,
            pattern=args.pattern,
            dry_run=args.dry_run,
        )
        _print_result(res, args.repo, args.tag, args.dry_run)
    return 0
