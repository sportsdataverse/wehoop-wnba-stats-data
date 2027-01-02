"""Offline tests for wnba_model_publish CLI parsing + store-layout mapping."""

import argparse

import pytest
from wnba_model_publish.builders import (
    _season_store_year,
    _season_str,
    _slug,
    _store_variant,
)
from wnba_model_publish.cli import _parse_season_types, _parse_seasons, build_parser


def test_parse_seasons_range_and_single():
    assert _parse_seasons("1997:2000") == [1997, 1998, 1999, 2000]
    assert _parse_seasons("2024") == [2024]


def test_parse_seasons_rejects_inverted():
    with pytest.raises(argparse.ArgumentTypeError):
        _parse_seasons("2024:2020")


def test_parse_season_types_canonical_order():
    assert _parse_season_types("Playoffs,Regular Season") == [
        "Regular Season",
        "Playoffs",
    ]


def test_parse_season_types_rejects_playoffs_alone():
    with pytest.raises(argparse.ArgumentTypeError):
        _parse_season_types("Playoffs")


def test_season_str_is_calendar_year():
    # WNBA seasons are single calendar years — no "2023-24" form.
    assert _season_str(2024) == "2024"
    assert _season_str(1997) == "1997"


def test_season_store_year_verbatim():
    # Both store halves are keyed by the same calendar year for the WNBA.
    assert _season_store_year(2024) == 2024
    assert _season_store_year("2024") == 2024
    assert _season_store_year(None) is None
    assert _season_store_year("bad") is None


def test_store_variant_layout():
    assert _store_variant("playerindex", {}) == ""
    assert _store_variant("leaguegamelog", {"season_type_all_star": "Regular Season"}) == "regular-season"
    assert (
        _store_variant(
            "leaguegamelog",
            {"season_type_all_star": "Playoffs", "player_or_team_abbreviation": "P"},
        )
        == "playoffs_p"
    )
    assert _store_variant("leaguedashplayerbiostats", {"season_type_all_star": "Playoffs"}) == "playoffs_totals"
    assert _store_variant("unknown_endpoint", {}) is None
    assert _slug("Regular Season") == "regular-season"


def test_cli_defaults():
    args = build_parser().parse_args(["impact", "--seasons", "1997:2026", "--out", "out/impact"])
    assert args.tag == "wnba_player_impact"
    assert args.seasons[0] == 1997 and args.seasons[-1] == 2026
    assert args.season_types == ["Regular Season", "Playoffs"]


def test_impact_exits_1_when_an_asset_did_not_upload(monkeypatch, tmp_path, capsys):
    """The 2026-12-31 run left wnba_player_impact_2021.csv off the release and still ended green."""
    from wnba_model_publish import builders, cli

    monkeypatch.setattr(builders, "build_wnba_player_impact", lambda *a, **k: [{"season": 2021, "rows": 1}])
    for name in ("merge_spm_coefficients", "merge_model_card"):
        monkeypatch.setattr(builders, name, lambda *a, **k: None)
    for name in ("published_spm_coefficients", "published_model_card"):
        monkeypatch.setattr(builders, name, lambda *a, **k: {})
    monkeypatch.setattr(cli, "check_publish_floors", lambda *a, **k: None)
    failed = ["wnba_player_impact_2021.csv"]
    monkeypatch.setattr(cli, "upload_artifacts", lambda *a, **k: {"uploaded": 0, "failed": failed, "files": failed})
    argv = ["impact", "--seasons", "2021", "--out", str(tmp_path), "--no-proxy"]
    assert cli.main(argv) == 1
    assert "wnba_player_impact_2021.csv" in capsys.readouterr().err
    failed = []
    assert cli.main(argv) == 0


def test_cli_never_uploads_a_build_made_without_height(monkeypatch, tmp_path, capsys):
    """SDV_BOX_PRIOR_HEIGHT_FREE=1 builds only: every upload stops, and the folder it wrote stays unpublished."""
    from wnba_model_publish import builders, cli
    from wnba_model_publish import current_impact as C

    def planned(*a, dry_run=False, **k):
        assert dry_run, "uploaded"
        return {"files": [], "uploaded": 0, "failed": []}

    built: list[str] = []  # stubbed before anything runs: a guard that fails must never start a real build

    def no_games(name):
        return lambda *a, **k: built.append(name) or []

    monkeypatch.setattr(cli, "upload_artifacts", planned)
    monkeypatch.setattr(builders, "build_wnba_player_impact", no_games("impact"))
    monkeypatch.setattr(C, "build_wnba_current_impact", no_games("current-impact"))
    out = tmp_path / "out"
    impact = ["impact", "--seasons", "2026", "--out", str(out), "--no-proxy"]  # uploads unless --dry-run
    current = ["current-impact", "--seasons", "2026", "--out", str(out), "--raw-store-dir", str(tmp_path)]
    upload = ["upload", "--dir", str(out), "--tag", "wnba_player_impact"]  # uploads unless --dry-run
    monkeypatch.setenv(C.HEIGHT_FREE_ENV, "1")
    for cmd in (impact, [*current, "--publish"], upload):
        with pytest.raises(SystemExit, match="is set, and that version is not published"):
            cli.main(cmd)
    assert not built and not out.exists()  # a refused publish builds nothing
    assert cli.main([*impact, "--dry-run"]) == 0
    assert built == ["impact"] and (out / cli.HEIGHT_FREE_MARK).exists()
    assert "build only" in capsys.readouterr().out
    monkeypatch.delenv(C.HEIGHT_FREE_ENV)  # a later shell without the switch still cannot upload that folder
    for cmd in (impact, [*current, "--publish"], upload):
        with pytest.raises(SystemExit, match="holds a build made without height"):
            cli.main(cmd)
    assert built == ["impact"]
    assert cli.main([*upload, "--dry-run"]) == 0  # plans only
    assert cli.main(current) == 0  # without --publish nothing is uploaded, with or without the switch
