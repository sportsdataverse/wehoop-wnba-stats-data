"""CLI dispatch tests. The routing table is the only non-trivial logic here; the
builders and IO are covered elsewhere, so these stub them and assert the wiring."""

from __future__ import annotations

import polars as pl
import pytest
from wnba_data_build import cli
from wnba_data_build.datasets import DATASETS


def test_resolve_datasets_defaults_to_all_in_registry_order() -> None:
    # team_strength is the nightly's: one raise in the daily would stop every other upload
    got = cli._resolve_datasets(None)
    assert got == [d for d in DATASETS if d.key != "team_strength"]
    assert [d.key for d in cli._resolve_datasets(["team_strength"])] == ["team_strength"]


def test_resolve_datasets_subset_keeps_registry_order_and_dedupes() -> None:
    # request out of order + a duplicate; expect registry order, once each.
    got = [d.key for d in cli._resolve_datasets(["shots", "standings", "shots"])]
    order = [d.key for d in DATASETS]
    assert got == sorted({"shots", "standings"}, key=order.index)


def test_resolve_datasets_rejects_unknown_key() -> None:
    with pytest.raises(SystemExit):
        cli._resolve_datasets(["not_a_dataset"])


def test_shots_derives_from_the_passed_pbp_frame_without_rebuilding(
    monkeypatch,
) -> None:
    """shots must reuse the caller's pbp frame, not trigger a second build_pbp."""
    calls = {"build_pbp": 0, "build_shots": 0}

    def fake_build_pbp(root, season):
        calls["build_pbp"] += 1
        return pl.DataFrame({"x": [1]})

    def fake_build_shots(pbp):
        calls["build_shots"] += 1
        assert pbp.equals(pl.DataFrame({"x": [1]}))
        return pl.DataFrame({"shot": [1]})

    monkeypatch.setattr(cli._build, "build_pbp", fake_build_pbp)
    monkeypatch.setattr(cli._build, "build_shots", fake_build_shots)

    shots = next(d for d in DATASETS if d.key == "shots")
    pbp_frame = pl.DataFrame({"x": [1]})
    out = cli.build_dataset("root", shots, 2024, _pbp=pbp_frame)

    assert out.equals(pl.DataFrame({"shot": [1]}))
    assert calls == {"build_pbp": 0, "build_shots": 1}, "reused pbp, no rebuild"


def test_boxscores_route_to_team_and_player_levels(monkeypatch) -> None:
    seen = []
    monkeypatch.setattr(
        cli._build,
        "build_boxscores",
        lambda root, season, *, team_level: seen.append(team_level) or pl.DataFrame(),
    )
    for key in ("player_boxscores", "team_boxscores"):
        ds = next(d for d in DATASETS if d.key == key)
        cli.build_dataset("root", ds, 2024)
    assert seen == [False, True]


def test_pbp_is_built_for_shots_but_never_written_or_published(monkeypatch, tmp_path) -> None:
    """wnba_stats_pbp carries the v3 pipeline's wnba_play_by_play_{season}; the daily
    build must not put a second play_by_play_{season} beside it (not under --out, so
    neither uploaded nor synced into the tree), while shots still derive from it."""
    monkeypatch.setattr(cli._build, "build_pbp", lambda root, season: pl.DataFrame({"x": [1]}))
    monkeypatch.setattr(cli._build, "build_shots", lambda pbp: pl.DataFrame({"shot": [1]}))
    written: list[str] = []
    uploaded: list[str] = []

    def fake_write(df, out_dir, stem, **kwargs):
        written.append(f"{out_dir.name}/{stem}")
        return {"parquet": out_dir / f"{stem}.parquet"}

    monkeypatch.setattr(cli, "write_release_formats", fake_write)
    monkeypatch.setattr(
        cli, "upload_artifacts", lambda out_dir, tag, *a, **k: uploaded.append(tag) or {"uploaded": 1, "failed": []}
    )

    rc = cli.main(
        ["--seasons", "2025", "--datasets", "pbp", "shots", "--out", str(tmp_path), "--dry-run"]
    )

    assert rc == 0
    assert written == ["wnba_stats_shots/shots_2025"]
    assert uploaded == ["wnba_stats_shots"]


@pytest.mark.parametrize(
    ("failed", "drift", "want"),
    [([], [], 0), ([], ["unlisted"], 4), (["x.parquet"], [], 1), (["x.parquet"], ["unlisted"], 1)],
)
def test_publish_exit_code(monkeypatch, tmp_path, failed, drift, want) -> None:
    """4 = uploaded but not in the manifest, which the nightly still copies; 1 = not all uploaded."""
    monkeypatch.setattr(cli, "build_dataset", lambda *a, **k: pl.DataFrame({"x": [1]}))
    monkeypatch.setattr(cli, "write_release_formats", lambda d, o, s, **k: {"parquet": o / s})
    monkeypatch.setattr(cli, "upload_artifacts", lambda *a, **k: {"uploaded": 1, "failed": failed})
    monkeypatch.setattr(cli, "check_tags", lambda *a, **k: drift)
    args = ["--seasons", "2026", "--datasets", "team_strength", "--out", str(tmp_path), "--publish"]
    assert cli.main(args) == want
