"""Publish built parquet to sportsdataverse-data GitHub releases (gh CLI).

Ported verbatim from hoopR-nba-stats-data's ``nba_data_build/publish.py`` —
this module is fully tag/repo-agnostic (no NBA/WNBA specifics).
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Iterable, Optional

from sportsdataverse.release import upload_release_sidecars

_GH_TIMEOUT = 600
# Every released dataset ships all three formats to the tag.
_RELEASE_EXTS: tuple[str, ...] = ("parquet", "rds", "csv")

# Season detection stays anchored on the canonical parquet so a season is counted
# once, not once per format.
_SEASON_RE = re.compile(r"_(\d{4})\.parquet$")

Runner = Callable[[list[str]], str]
ExistsCheck = Callable[[str, str], bool]


def _why_not_found(args: list[str]) -> str:
    """The real reason behind a ``gh release`` command's "release not found".

    gh looks a tag up twice at once, REST for a published release and GraphQL for a draft, and says
    "release not found" when either one does. A spent hourly request limit (GraphQL has its own) or a
    5xx is hidden that way for a release that exists, so ask REST alone: only its 404 means missing.
    """
    flag = "--repo" if "--repo" in args else "-R"
    repo = args[args.index(flag) + 1]
    try:
        p = subprocess.run(
            ["gh", "api", f"repos/{repo}/releases/tags/{args[2]}", "--silent"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return "release lookup timed out"
    if p.returncode == 0:
        return "gh missed the tag, but the release exists"
    why = (p.stderr or "").strip()
    if "HTTP 404" in why:
        return "release not found"
    return why or "gh failed without a reason"


#: Waits (seconds) before each repeat of a ``gh release upload`` that GitHub answered with a 5xx.
_UPLOAD_RETRY_WAITS = (5, 20)


def _gh_runner(args: list[str]) -> str:
    """Run `gh <args>`, returning stdout. Raises on non-zero, with the real reason in ``stderr``.

    A ``release upload`` that got a 5xx is repeated: ``--clobber`` deletes the old asset first, so a
    failure in between leaves the file missing (wnba_player_impact_2021.csv, 2026-12-31), and a repeat
    of a half-landed one is safe. A 4xx, a spent request limit included, fails the same way each time.
    """
    waits = _UPLOAD_RETRY_WAITS if args[:2] == ["release", "upload"] else ()
    for wait in (*waits, None):
        try:
            return subprocess.run(
                ["gh", *args], check=True, capture_output=True, text=True, timeout=_GH_TIMEOUT
            ).stdout
        except subprocess.CalledProcessError as exc:
            if args[0] == "release" and "release not found" in (exc.stderr or "").lower():
                exc.stderr = _why_not_found(args)
            print(f"gh {' '.join(args[:3])}: {exc.stderr}", file=sys.stderr)  # the traceback leaves it out
            if wait is None or not re.search(r"HTTP 5\d\d", exc.stderr or ""):
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def _release_digests(tag: str, repo: str, run: Runner) -> Optional[dict[str, str]]:
    """``{asset name: "sha256:<hex>"}`` for *tag* in ONE core API call; ``None`` = no release.

    The release object embeds its whole asset list with a server-computed
    ``digest`` per asset, so this one call replaces both the old ``gh release
    view`` existence probe and any per-file lookup. Only a genuine 404 counts as
    absence -- a rate limit / auth / network failure must never be read as
    "release missing" (that misreading ran ``release create`` on an existing tag
    and crashed a publish during a 2026-08-23 rate-limit window).
    """
    try:
        out = run(
            [
                "api",
                f"repos/{repo}/releases/tags/{tag}",
                "--jq",
                r'.assets[] | "\(.name)\t\(.digest)"',
            ]
        )
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        if "HTTP 404" in stderr:
            return None
        raise RuntimeError(f"gh api releases/tags/{tag} --repo {repo} failed: {stderr}") from exc
    return dict(ln.split("\t", 1) for ln in (out or "").splitlines() if "\t" in ln)


def _sha256(path: Path) -> str:
    with open(path, "rb") as fh:
        return "sha256:" + hashlib.file_digest(fh, "sha256").hexdigest()


def _publishable(path: Path) -> bool:
    """False for staging leftovers that must never reach a release.

    Writers stage to a dotfile ``.{stem}.{ext}.{hash}.partial`` and rename. A
    failed rename (Windows AV/indexer lock) strands that file in the directory
    this function globs, where its truncated bytes would upload under a
    plausible name. Suffix and dot-prefix are both checked because a custom
    ``pattern`` can reach names the extension globs would not.
    """
    return not path.name.startswith(".") and not path.name.endswith(".partial")


#: Release sidecar metadata: the loader a consumer reads each tag through.
#: R's sportsdataverse_save() writes this as package_function.txt/.json beside
#: every published asset; this repo's hand-rolled `gh release upload` dropped it
#: along with the timestamp pair. Values that the R producer already published to
#: a tag are reused verbatim; the rest name the wehoop/sdv-py loader. A tag that is not
#: listed still gets its timestamp re-stamped -- it just ships no package_function,
#: which leaves whatever is already on the release untouched.
PKG_FUNCTION: dict[str, str] = {
    "wnba_stats_coaches": "wehoop::load_wnba_stats_coaches_manifest()",
    "wnba_stats_draft": "wehoop::load_wnba_stats_draft_manifest()",
    "wnba_stats_game_lineups": "sportsdataverse.wnba.load_wnba_stats_game_lineups()",
    "wnba_stats_game_rosters": "wehoop::load_wnba_stats_game_rosters_manifest()",
    "wnba_stats_lineups": "wehoop::load_wnba_stats_lineups_manifest()",
    "wnba_stats_injury_report": "sportsdataverse.wnba.load_wnba_stats_injury_report()",
    "wnba_stats_referee_assignments": "sportsdataverse.wnba.load_wnba_stats_referee_assignments()",
    "wnba_stats_officials": "wehoop::load_wnba_stats_officials_manifest()",
    "wnba_stats_pbp": "wehoop::load_wnba_stats_pbp_manifest()",
    "wnba_stats_player_boxscores": "sportsdataverse.wnba.load_wnba_stats_player_boxscores()",
    "wnba_stats_player_game_logs": "wehoop::load_wnba_stats_player_game_logs()",
    "wnba_stats_player_season_stats": "wehoop::load_wnba_stats_player_stats_manifest()",
    "wnba_stats_possessions": "sportsdataverse.wnba.load_wnba_stats_possessions()",
    "wnba_stats_rosters": "wehoop::load_wnba_stats_rosters_manifest()",
    "wnba_stats_schedules": "wehoop::load_wnba_stats_schedule()",
    "wnba_stats_shots": "wehoop::load_wnba_stats_shots_manifest()",
    "wnba_stats_standings": "wehoop::load_wnba_stats_standings_manifest()",
    "wnba_stats_team_boxscores": "sportsdataverse.wnba.load_wnba_stats_team_boxscores()",
    "wnba_stats_team_season_stats": "wehoop::load_wnba_stats_team_stats_manifest()",
}

def plan_uploads(
    artifacts_dir: Path,
    seasons: Optional[Iterable[int]] = None,
    *,
    pattern: str = "*.parquet",
    exts: tuple[str, ...] = _RELEASE_EXTS,
) -> list[Path]:
    """Return the files under *artifacts_dir* to upload (sorted).

    Two selection modes (backported from hoopR-nba-stats-data's publish.py):

    * default (``pattern="*.parquet"``): glob each extension in *exts* and,
      when *seasons* is given, keep only files ending in ``_{season}.{ext}``
      for one of those seasons. *exts* defaults to all three release formats
      — the release is the distribution channel (rds/csv are not committed to
      this repo) and ``wehoop::load_wnba_stats_*()`` reads the ``.rds``.
      Season scoping avoids re-uploading the whole backfill-to-date on every
      single-season call (O(n^2) across a multi-season backfill).
    * custom *pattern* (e.g. a model-card ``*_card.json`` sidecar): returned
      unscoped, *exts* ignored.
    """
    if pattern != "*.parquet":
        return sorted(f for f in Path(artifacts_dir).glob(pattern) if _publishable(f))
    files = sorted(
        f for ext in exts for f in Path(artifacts_dir).glob(f"*.{ext}") if _publishable(f)
    )
    if seasons is None:
        return files
    suffixes = tuple(f"_{s}.{ext}" for s in seasons for ext in exts)
    return [f for f in files if f.name.endswith(suffixes)]


def published_seasons(tag: str, repo: str, *, runner: Optional[Runner] = None) -> set[int]:
    """Season start-years already on the release, parsed from `_{season}.parquet` asset names.

    Returns an empty set if the release does not exist.
    """
    run = runner or _gh_runner
    try:
        out = run(
            [
                "release",
                "view",
                tag,
                "--repo",
                repo,
                "--json",
                "assets",
                "--jq",
                ".assets[].name",
            ]
        )
    except subprocess.CalledProcessError as exc:
        # A missing release is expected on the first run -> empty set. Any OTHER gh
        # failure (auth, permission, rate limit) must surface, not masquerade as
        # "nothing published" (which would trigger a full, multi-hour recompile).
        stderr = (exc.stderr or "").lower()
        if "release not found" in stderr:
            return set()
        raise
    return {int(m.group(1)) for line in (out or "").splitlines() if (m := _SEASON_RE.search(line))}


def upload_artifacts(
    artifacts_dir: Path,
    tag: str,
    repo: str,
    *,
    seasons: Optional[Iterable[int]] = None,
    pattern: str = "*.parquet",
    exts: tuple[str, ...] = _RELEASE_EXTS,
    notes: Optional[str] = None,
    dry_run: bool = False,
    runner: Optional[Runner] = None,
    exists_check: Optional[ExistsCheck] = None,
) -> dict[str, object]:
    """Upload each parquet under *artifacts_dir* to release *tag* on *repo* (creating it if needed).

    ``seasons`` scopes the upload set (see :func:`plan_uploads`) -- pass the
    seasons this invocation actually built, not the whole directory. Each
    file uploads best-effort: one failed ``gh release upload`` is logged and
    skipped rather than aborting every file still queued behind it.

    ``runner`` (default: real `gh` subprocess) and ``exists_check`` are injectable for tests.

    Returns:
        dict with keys:
            ``uploaded``: int count of files uploaded (0 if *dry_run* is True).
            ``failed``: list of asset filenames whose upload raised (or a parquet
            held back because a sibling format of its stem failed).
            ``skipped``: asset filenames already on the release unchanged.
            ``files``: list of asset filenames that were (or would be) uploaded.
    """
    run = runner or _gh_runner
    files = plan_uploads(artifacts_dir, seasons, pattern=pattern, exts=exts)
    if dry_run:
        return {"uploaded": 0, "failed": [], "files": [f.name for f in files]}
    # One listing per tag replaces the existence probe; an injected exists_check
    # (tests) keeps the old probe and treats the release as empty.
    if exists_check is not None:
        remote: Optional[dict[str, str]] = {} if exists_check(tag, repo) else None
    else:
        remote = _release_digests(tag, repo, run)
    if remote is None:
        try:
            run(
                [
                    "release",
                    "create",
                    tag,
                    "--repo",
                    repo,
                    "--title",
                    tag,
                    "--notes",
                    notes or f"{tag} datasets (WNBA model zoo)",
                ]
            )
        except subprocess.CalledProcessError as exc:
            # Belt-and-suspenders for the race the listing didn't catch (e.g. a
            # concurrent run created the tag between the check and here).
            stderr = (exc.stderr or "").lower() if isinstance(exc.stderr, str) else ""
            if "already exists" in stderr:
                print(f"release {tag} already exists on {repo} -- continuing", file=sys.stderr)
            else:
                raise
        remote = {}
    # Skip what the release already holds (the droplet shares one 5,000/h API
    # quota). A file is unchanged when its sha256 equals the asset digest. The
    # rds embeds a write timestamp so it never matches itself; it and the csv
    # are derived from the parquet, so a stem whose parquet matches and whose
    # siblings are all on the release is skipped whole. Per stem the parquet
    # goes LAST and is held back if a sibling failed, so a matching parquet
    # always means the stem's last upload completed.
    by_stem: dict[str, list[Path]] = {}
    for f in files:
        by_stem.setdefault(f.name[: -len(f.suffix)] if f.suffix else f.name, []).append(f)
    uploaded: list[str] = []
    failed: list[str] = []
    skipped: list[str] = []
    for group in by_stem.values():
        group.sort(key=lambda f: f.suffix == ".parquet")
        pq = group[-1] if group[-1].suffix == ".parquet" else None
        if pq is not None and remote.get(pq.name) == _sha256(pq):
            if all(f.name in remote for f in group):
                skipped += [f.name for f in group]
                continue
        sibling_failed = False
        for f in group:
            if f is pq and sibling_failed:
                failed.append(f.name)
                continue
            if f is not pq and remote.get(f.name) == _sha256(f):
                skipped.append(f.name)
                continue
            try:
                run(["release", "upload", tag, str(f), "--repo", repo, "--clobber"])
                uploaded.append(f.name)
            except subprocess.CalledProcessError as exc:
                print(f"WARNING: upload failed for {f.name}: {exc}", file=sys.stderr)
                failed.append(f.name)
                sibling_failed = True
    if skipped:
        print(f"{tag}: {len(skipped)} unchanged asset(s) skipped, {len(uploaded)} uploaded")
    # stamp LAST so the timestamp describes a finished upload, and only when a DATA
    # asset actually uploaded -- a stamp on a no-op run would claim data moved when it
    # did not, and `uploaded` also counts custom-pattern artifacts (a model card is not
    # a data refresh), so gate on the same default selection plan_uploads branches on.
    if uploaded and pattern == "*.parquet":
        upload_release_sidecars(tag, runner=run, pkg_function=PKG_FUNCTION.get(tag), repo=repo)
    return {
        "uploaded": len(uploaded),
        "failed": failed,
        "skipped": skipped,
        "files": [f.name for f in files],
    }
