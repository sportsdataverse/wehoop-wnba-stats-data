"""Inside the Game datasets (stages 18-19) built from real 2025 payloads.

The fixtures under ``fixtures/inside_the_game/raw`` are stats.wnba.com answers laid out
the way the raw store files them (see that directory's README). The published model is
the twin of hoopR-nba-stats-data's ``nba_stats_shot_quality`` / ``nba_stats_gravity``.
"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest
from wnba_data_build import cli, docs
from wnba_data_build.datasets import BY_KEY, DATASETS, INSIDE_THE_GAME, RELEASE_NOTES
from wnba_data_build.inside_the_game import RENAMES, build_inside_the_game, snake
from wnba_data_build.models import check_frame, polars_schema

RAW = Path(__file__).parent / "fixtures" / "inside_the_game" / "raw"

#: (season_type -> rows) per dataset, read off the 2025 payloads.
ROWS = {
    "shot_quality": {"regular-season": 61, "playoffs": 39},
    "gravity": {"regular-season": 62, "playoffs": 45},
}


def _build(key: str, season: int = 2025) -> pl.DataFrame:
    return build_inside_the_game(RAW, BY_KEY[key], season)


@pytest.mark.parametrize("key", INSIDE_THE_GAME)
def test_builds_to_the_declared_schema(key):
    df = _build(key)
    assert check_frame(key, df) == []
    # every upstream column is declared: nothing rides along undocumented
    assert df.columns == list(polars_schema(key))
    assert df["season"].unique().to_list() == [2025]
    assert dict(df.group_by("season_type").len().iter_rows()) == ROWS[key]
    for col in ("player_id", "team_id"):
        assert df.schema[col] == pl.Int64 and df[col].null_count() == 0
    assert df.select("season_type", "player_id").is_duplicated().sum() == 0


@pytest.mark.parametrize("key", INSIDE_THE_GAME)
def test_uncaptured_season_is_empty_with_the_schema(key):
    df = _build(key, 2026)
    assert df.is_empty() and df.schema == polars_schema(key)


def test_snake_names():
    assert snake("AVGSHOTQUALITY3PT_RANK", RENAMES["shot_quality"]) == "avg_shot_quality_3pt_rank"
    assert snake("FG3PCTABOVEEXPECTED", RENAMES["shot_quality"]) == "fg3_pct_above_expected"
    assert snake("AVGOFFBALLINTERIORGRAVITYSCORE", RENAMES["gravity"]) == (
        "avg_off_ball_interior_gravity_score"
    )


def test_registry_and_surfaces():
    keys = [d.key for d in DATASETS]
    start = keys.index(INSIDE_THE_GAME[0])
    assert keys[start : start + 3] == [*INSIDE_THE_GAME, "team_strength"], "stages 18, 19, 20"
    for num, key in ((18, "shot_quality"), (19, "gravity")):
        ds = BY_KEY[key]
        assert (ds.stem, ds.release_tag, ds.first_season) == (key, f"wnba_stats_{key}", 2025)
        assert ds.release_tag in RELEASE_NOTES
        assert docs.BUILDER[key] == f"python/wnba_stats_{num}_{key}_creation.py"


def test_cli_writes_every_format_and_respects_first_season(tmp_path, capsys):
    rc = cli.main(
        [
            "--root",
            str(RAW),
            "--seasons",
            "2024",
            "2025",
            "--out",
            str(tmp_path),
            "--datasets",
            *INSIDE_THE_GAME,
        ]
    )
    assert rc == 0
    assert "skip shot_quality 2024: before first_season 2025" in capsys.readouterr().out
    for key in INSIDE_THE_GAME:
        for ext in ("parquet", "rds", "csv"):
            assert (tmp_path / f"wnba_stats_{key}" / f"{key}_2025.{ext}").exists()
    back = pl.read_parquet(tmp_path / "wnba_stats_gravity" / "gravity_2025.parquet")
    assert back["player_id"].dtype == pl.Int64 and back["season_type"].dtype == pl.Utf8


def _one(tmp_path: Path, endpoint: str, stem: str, edit) -> Path:
    """A one-payload store under ``tmp_path`` from a real fixture, rows edited."""
    payload = json.loads((RAW / endpoint / "2025" / "regular-season.json").read_text())
    rows_key = next(k for k, v in payload.items() if isinstance(v, list))
    payload[rows_key] = [edit(dict(r)) for r in payload[rows_key][:2]]
    d = tmp_path / endpoint / "2025"
    d.mkdir(parents=True)
    (d / f"{stem}.json").write_text(json.dumps(payload))
    return tmp_path


def test_new_upstream_column_is_kept_not_dropped(tmp_path):
    root = _one(tmp_path, "gravityleaders", "playoffs", lambda r: {**r, "NEWMETRIC": 1.5})
    df = build_inside_the_game(root, BY_KEY["gravity"], 2025)
    assert df.columns[-1] == "newmetric" and check_frame("gravity", df) == []


def test_renamed_upstream_id_raises(tmp_path):
    def drop(r):
        r.pop("PLAYERID")
        return r

    root = _one(tmp_path, "gravityleaders", "regular-season", drop)
    with pytest.raises(ValueError, match="player_id is missing or all null"):
        build_inside_the_game(root, BY_KEY["gravity"], 2025)


def test_fractional_int_column_raises(tmp_path):
    root = _one(tmp_path, "shotqualityleaders", "playoffs", lambda r: {**r, "FGA": 7.5})
    with pytest.raises(ValueError, match="fga has fractional values"):
        build_inside_the_game(root, BY_KEY["shot_quality"], 2025)


@pytest.mark.parametrize("stem", ["regular-season_totals", "preseason", "commissioners-cup"])
def test_unexpected_capture_variant_raises(tmp_path, stem):
    root = _one(tmp_path, "shotqualityleaders", stem, lambda r: r)
    with pytest.raises(ValueError, match="unexpected capture variant"):
        build_inside_the_game(root, BY_KEY["shot_quality"], 2025)


def test_a_single_null_id_survives_the_cast(tmp_path):
    rows = iter([None, 1642784])
    root = _one(tmp_path, "gravityleaders", "playoffs", lambda r: {**r, "PLAYERID": next(rows)})
    df = build_inside_the_game(root, BY_KEY["gravity"], 2025)
    assert df.schema["player_id"] == pl.Int64 and df["player_id"].to_list() == [None, 1642784]


def test_all_null_new_column_is_typed_string(tmp_path):
    root = _one(tmp_path, "gravityleaders", "playoffs", lambda r: {**r, "NEWTHING": None})
    df = build_inside_the_game(root, BY_KEY["gravity"], 2025)
    assert df.schema["newthing"] == pl.String


def test_variant_name_is_checked_before_an_empty_capture_is_skipped(tmp_path):
    root = _one(tmp_path, "gravityleaders", "regular-season", lambda r: r)
    (root / "gravityleaders" / "2025" / "preseason.json").write_text('{"leaders": []}')
    with pytest.raises(ValueError, match="preseason.json: unexpected capture variant"):
        build_inside_the_game(root, BY_KEY["gravity"], 2025)


@pytest.mark.parametrize("body", ["{not json", '{"message": "An error has occurred."}'])
def test_unreadable_variant_raises_instead_of_dropping_its_rows(tmp_path, body):
    root = _one(tmp_path, "gravityleaders", "regular-season", lambda r: r)
    (root / "gravityleaders" / "2025" / "playoffs.json").write_text(body)
    with pytest.raises(ValueError, match="playoffs.json: no 'leaders' list"):
        build_inside_the_game(root, BY_KEY["gravity"], 2025)


def test_explicit_empty_variant_is_skipped(tmp_path):
    root = _one(tmp_path, "gravityleaders", "playoffs", lambda r: r)
    (root / "gravityleaders" / "2025" / "regular-season.json").write_text('{"leaders": []}')
    df = build_inside_the_game(root, BY_KEY["gravity"], 2025)
    assert df["season_type"].unique().to_list() == ["playoffs"]


def test_one_variant_losing_its_id_raises_even_when_another_has_it(tmp_path):
    def drop(r):
        r.pop("PLAYERID")
        return r

    root = _one(tmp_path, "gravityleaders", "playoffs", drop)
    src = RAW / "gravityleaders" / "2025" / "regular-season.json"
    (root / "gravityleaders" / "2025" / "regular-season.json").write_text(src.read_text())
    with pytest.raises(ValueError, match="playoffs.json: player_id is missing or all null"):
        build_inside_the_game(root, BY_KEY["gravity"], 2025)
