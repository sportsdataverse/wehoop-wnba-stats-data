"""Schedule master (D34): registry-derived in_* flags, manifest, coverage.

Offline, fixture-backed. The load-bearing invariant: the ``in_*`` column set
exactly mirrors the ``DATASETS`` registry's game-level keys — a dataset added
to the registry gets its flag with no edit here, and a hand-listed flag with
no registry entry cannot exist.

WNBA divergences locked here: yearly schedule files are mixed-grain
leaguegamelog frames (two TEAM rows per game plus player game-log rows)
pivoted to game level by the master build, and seasons are bare calendar
years derived from ``season_id`` ("22023" -> "2023"), never a span.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import polars as pl
import pytest
import wnba_stats_99_schedule_master_creation as stage_99
from wnba_data_build.datasets import DATASETS
from wnba_data_build.master import (
    GAME_LEVEL,
    build_coverage,
    build_master,
    flag_columns,
    game_level,
    games_in_data_repo,
    stamp_from_built,
    stamp_from_raw,
)

GIDS = ["1022300001", "1022300002", "1042300101"]

#: A game-level dataset the build CLI writes (pbp is built but not written).
_BUILT = next(d for d in GAME_LEVEL if d.published)

GAME_LEVEL_COLUMNS = (
    "game_id",
    "season",
    "season_type_id",
    "game_date",
    "home_team_id",
    "home_team_abbreviation",
    "home_team_name",
    "home_team_score",
    "away_team_id",
    "away_team_abbreviation",
    "away_team_name",
    "away_team_score",
)

_TEAMS = {
    "1022300001": ((1611661319, "LVA", "Las Vegas Aces"), (1611661328, "SEA", "Seattle Storm")),
    "1022300002": (
        (1611661313, "NYL", "New York Liberty"),
        (1611661322, "WAS", "Washington Mystics"),
    ),
    "1042300101": (
        (1611661319, "LVA", "Las Vegas Aces"),
        (1611661313, "NYL", "New York Liberty"),
    ),
    "1022400001": ((1611661319, "LVA", "Las Vegas Aces"), (1611661328, "SEA", "Seattle Storm")),
}


def _yearly(year: str, gids: list[str]) -> pl.DataFrame:
    """Mixed-grain leaguegamelog rows, the committed-file shape: two TEAM rows
    per game plus a player game-log row (``player_id`` set) that the game-level
    pivot must drop."""
    rows = []
    for i, gid in enumerate(gids):
        sid = ("2" if i < len(gids) - 1 else "4") + year
        (home_id, home_abbr, home_name), (away_id, away_abbr, away_name) = _TEAMS[gid]
        date = f"{year}-05-19"
        home_vs = f"{home_abbr} vs. {away_abbr}"
        rows.append([sid, home_id, home_abbr, home_name, gid, date, home_vs, 88, None, None])
        rows.append(
            [
                sid,
                away_id,
                away_abbr,
                away_name,
                gid,
                date,
                f"{away_abbr} @ {home_abbr}",
                84,
                None,
                None,
            ]
        )
        # Player game-log row: same game id, must not double the pivot.
        rows.append([sid, home_id, home_abbr, home_name, gid, date, home_vs, 21, 203400, "p"])
    return pl.DataFrame(
        rows,
        schema={
            "season_id": pl.Utf8,
            "team_id": pl.Int64,
            "team_abbreviation": pl.Utf8,
            "team_name": pl.Utf8,
            "game_id": pl.Utf8,
            "game_date": pl.Utf8,
            "matchup": pl.Utf8,
            "pts": pl.Int64,
            "player_id": pl.Int64,
            "measure_type": pl.Utf8,
        },
        orient="row",
    )


def _flagged(frame: pl.DataFrame, flag: str, gids: list[str]) -> pl.DataFrame:
    return frame.with_columns(pl.col("game_id").is_in(gids).alias(flag))


def test_flag_columns_exactly_mirror_the_registry():
    assert flag_columns() == tuple(f"in_{d.key}" for d in DATASETS if d.level == "game")
    assert len(flag_columns()) > 0


def test_game_level_pivots_two_team_rows_into_one_game_row():
    frame = game_level(_yearly("2023", GIDS))
    assert frame.height == len(GIDS)
    row = frame.filter(pl.col("game_id") == GIDS[0]).to_dicts()[0]
    assert row["home_team_abbreviation"] == "LVA"
    assert row["away_team_abbreviation"] == "SEA"
    assert row["home_team_score"] == 88
    assert row["away_team_score"] == 84


def test_season_is_a_bare_calendar_year_from_season_id():
    """WNBA season format: SEASON_ID "22023" -> "2023", never a "2023-24" span."""
    frame = game_level(_yearly("2023", GIDS))
    assert frame["season"].unique().to_list() == ["2023"]
    assert frame.schema["season"] == pl.Utf8
    assert frame.filter(pl.col("game_id") == GIDS[-1])["season_type_id"].item() == "4"
    assert str(frame["game_date"].min()) == "2023-05-19"


def test_master_schema_is_game_level_schema_plus_registry_flags():
    master = build_master([_yearly("2023", GIDS), _yearly("2024", ["1022400001"])])
    assert set(master.columns) == set(GAME_LEVEL_COLUMNS) | set(flag_columns())
    assert master.columns == sorted(master.columns)  # pinned order
    assert master.schema["game_id"] == pl.Utf8
    assert master["season"].unique().sort().to_list() == ["2023", "2024"]
    for flag in flag_columns():
        assert master.schema[flag] == pl.Boolean


def test_stamp_from_built_reads_the_run_artifacts(tmp_path: Path):
    dataset = _BUILT  # pbp is not a build artifact any more; see the in_pbp tests
    built = tmp_path / dataset.release_tag
    built.mkdir(parents=True)
    pl.DataFrame({"game_id": GIDS[:2]}).write_parquet(built / f"{dataset.stem}_2023.parquet")

    stamped = game_level(stamp_from_built(_yearly("2023", GIDS), tmp_path, 2023))
    assert stamped[f"in_{dataset.key}"].to_list() == [True, True, False]
    # Datasets with no built file this run stay False, not absent.
    for other in (d for d in GAME_LEVEL if d != dataset):
        assert stamped[f"in_{other.key}"].to_list() == [False, False, False]


def test_stamp_from_built_restores_int_origin_ids(tmp_path: Path):
    """An Int64 built game_id must still match the Utf8 "1022300001"."""
    dataset = _BUILT
    built = tmp_path / dataset.release_tag
    built.mkdir(parents=True)
    pl.DataFrame({"game_id": [int(g) for g in GIDS[:1]]}).write_parquet(
        built / f"{dataset.stem}_2023.parquet"
    )
    stamped = game_level(stamp_from_built(_yearly("2023", GIDS), tmp_path, 2023))
    assert stamped[f"in_{dataset.key}"].to_list() == [True, False, False]


_TREE = Path(__file__).resolve().parents[1] / "wnba_stats"
#: The committed v3 pbp file (real, and in the CI sparse checkout).
_V3_PBP_2025 = _TREE / "pbp" / "parquet" / "wnba_play_by_play_2025.parquet"


def _v3_tree(tmp_path: Path) -> Path:
    base = tmp_path / "tree"
    (base / "pbp" / "parquet").mkdir(parents=True)
    shutil.copy(_V3_PBP_2025, base / "pbp" / "parquet" / _V3_PBP_2025.name)
    return base


def test_stamp_from_built_reads_in_pbp_from_the_v3_tree_file(tmp_path: Path):
    """in_pbp follows the published v3 wnba_play_by_play file, as the NBA twin does,
    and a stray built play_by_play file (the legacy writer's) is ignored."""
    stray = tmp_path / "out" / "wnba_stats_pbp"
    stray.mkdir(parents=True)
    pl.DataFrame({"game_id": ["1022599999"]}).write_parquet(stray / "play_by_play_2025.parquet")
    schedule = pl.DataFrame({"game_id": ["1022500001", "1022500002", "1022599999"]})

    stamped = stamp_from_built(schedule, tmp_path / "out", 2025, base=_v3_tree(tmp_path))
    assert stamped["in_pbp"].to_list() == [True, True, False]


def test_stamp_from_built_without_a_base_keeps_in_pbp(tmp_path: Path):
    """No base: in_pbp keeps its value, even with a stray built pbp file present."""
    stray = tmp_path / "wnba_stats_pbp"
    stray.mkdir()
    pl.DataFrame({"game_id": ["1022599999"]}).write_parquet(stray / "play_by_play_2025.parquet")
    schedule = pl.DataFrame({"game_id": ["1022500001"], "in_pbp": [True]})
    assert stamp_from_built(schedule, tmp_path, 2025)["in_pbp"].to_list() == [True]


def test_stage_99_stamps_in_pbp_from_the_tree(tmp_path: Path):
    """The in-loop stage-99 call passes its --base through to the in_pbp source."""
    base = _v3_tree(tmp_path)
    (base / "schedules" / "parquet").mkdir(parents=True)
    target = base / "schedules" / "parquet" / "wnba_stats_schedule_2025.parquet"
    pl.DataFrame({"game_id": ["1022500001", "1022599999"]}).write_parquet(target)

    rc = stage_99.main(
        [
            "--base",
            str(base),
            "--built-dir",
            str(tmp_path / "out"),
            "--season",
            "2025",
            "--stamp-only",
        ]
    )
    assert rc == 0
    assert pl.read_parquet(target)["in_pbp"].to_list() == [True, False]


def test_stamp_from_raw_uses_the_dataset_source_endpoint():
    endpoint_gids = {d.endpoint: {GIDS[0]} for d in GAME_LEVEL if d.endpoint}
    stamped = game_level(stamp_from_raw(_yearly("2023", GIDS), endpoint_gids))
    for dataset in GAME_LEVEL:
        # in_pbp is never taken from raw presence; with no tree it keeps its value
        want = [False] * 3 if dataset.key == "pbp" else [True, False, False]
        assert stamped[f"in_{dataset.key}"].to_list() == want


def test_stamp_from_raw_reads_in_pbp_from_the_v3_tree_file(tmp_path: Path):
    """A captured game the v3 build dropped is not in the release: in_pbp stays false."""
    endpoint_gids = {d.endpoint: {"1022500001", "1022599999"} for d in GAME_LEVEL if d.endpoint}
    schedule = pl.DataFrame({"game_id": ["1022500001", "1022599999"]})
    stamped = stamp_from_raw(schedule, endpoint_gids, season=2025, base=_v3_tree(tmp_path))
    assert stamped["in_pbp"].to_list() == [True, False]
    assert stamped[f"in_{_BUILT.key}"].to_list() == [True, True]


def test_stamp_from_built_clears_in_pbp_when_the_tree_has_no_file(tmp_path: Path):
    """A season the cutover has not published (or refused) carries no pbp."""
    schedule = pl.DataFrame({"game_id": ["1022700001"], "in_pbp": [True]})
    base = tmp_path / "tree"
    base.mkdir()
    assert stamp_from_built(schedule, tmp_path / "out", 2027, base=base)["in_pbp"].to_list() == [
        False
    ]


def _season_file(base: Path, season: int, gids: list[str], in_pbp: list[bool]) -> Path:
    d = base / "schedules" / "parquet"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"wnba_stats_schedule_{season}.parquet"
    frame = pl.DataFrame({"game_id": gids, "in_pbp": in_pbp})
    frame = frame.with_columns([pl.lit(False).alias(c) for c in flag_columns() if c != "in_pbp"])
    frame.write_parquet(path)
    return path


def test_stage_99_union_restamps_in_pbp_from_the_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The no-argument run repairs in_pbp for every season, so a game the tree file
    gained after its season's daily restamp (the season's last game) is not left
    false for good; a season file whose flags already agree is not rewritten."""
    base = _v3_tree(tmp_path)
    stale = _season_file(base, 2025, ["1022500001", "1022599999"], [False, True])
    current = _season_file(base, 2024, ["1022400001"], [False])  # no 2024 tree file
    before = current.read_bytes()
    built: list = []
    monkeypatch.setattr(stage_99, "build_master", lambda frames: built.append(frames) or _raise())
    with pytest.raises(_Stop):
        stage_99.main(["--base", str(base)])
    assert pl.read_parquet(stale)["in_pbp"].to_list() == [True, False]
    assert (
        current.read_bytes() == before
    )  # not rewritten: same bytes (a no-op rewrite could keep the mtime)
    # the master is built from the restamped files
    assert [f["in_pbp"].to_list() for f in built[0]] == [[False], [True, False]]


class _Stop(Exception):
    pass


def _raise():
    raise _Stop


def test_manifest_keeps_only_games_with_a_flag():
    frame = _flagged(_yearly("2023", GIDS), flag_columns()[0], [GIDS[0]])
    master = build_master([frame])
    manifest = games_in_data_repo(master)
    assert manifest["game_id"].to_list() == [GIDS[0]]
    assert manifest.columns == master.columns  # same schema, filtered rows


def test_coverage_grain_and_rates():
    frame = _flagged(_yearly("2023", GIDS), flag_columns()[0], GIDS[:2])
    coverage = build_coverage(build_master([frame]))
    assert coverage.height == 2  # (2023, "2") + (2023, "4")
    regular = coverage.filter(pl.col("season_type_id") == "2").to_dicts()[0]
    assert regular["n_games"] == 2
    assert regular[f"pct_{flag_columns()[0]}"] == 1.0
    assert str(regular["first_date"]) == "2023-05-19"


def test_build_master_requires_frames():
    with pytest.raises(ValueError, match="at least one season frame"):
        build_master([])


def test_stage_99_raw_root_reads_in_pbp_from_the_tree(tmp_path: Path):
    """The --raw-root restamp takes in_pbp from the v3 tree file, not from a capture."""
    base = _v3_tree(tmp_path)
    target = _season_file(base, 2025, ["1022500001", "1022599999"], [False, False])
    raw = tmp_path / "raw"
    for endpoint in ("playbyplayv3", "boxscoretraditionalv3"):
        (raw / endpoint / "2025").mkdir(parents=True)
        for gid in ("1022500001", "1022599999"):
            (raw / endpoint / "2025" / f"{gid}.json").write_text("{}", encoding="utf-8")

    rc = stage_99.main(["--base", str(base), "--raw-root", str(raw), "--stamp-only"])
    assert rc == 0
    stamped = pl.read_parquet(target)
    assert stamped["in_pbp"].to_list() == [True, False]  # 1022599999 is captured, not published
    assert stamped["in_player_boxscores"].to_list() == [True, True]
