"""Hermetic tests: the WNBA impact build attaches rank context and writes league averages.

The sportsdataverse model functions are stubbed at the builders-module seam (as the NBA
sibling's test_model_publish_builders.py does), so this exercises the orchestration: the
``nba_player_impact_context`` columns land on the published table and the
``wnba_player_impact_league_averages_{season}`` files land beside it in all three formats,
inside the season-scoped upload set. The ranking maths is tested in sportsdataverse-py.
"""

from __future__ import annotations

import polars as pl
import pytest
import wnba_model_publish.builders as B
from sportsdataverse._common.league_context import LEAGUE_AVERAGES_SCHEMA
from sportsdataverse.nba.nba_player_impact import IMPACT_RANKED

PLAYERS = [1, 2, 3]


class _Coef:
    feature_names = ["pts", "ast"]
    o_coef = [0.10, 0.05]
    d_coef = [-0.02, 0.01]
    o_intercept = -2.0
    d_intercept = 0.5


def _ids(n: int = len(PLAYERS)) -> pl.Series:
    return pl.Series("player_id", PLAYERS[:n], dtype=pl.Int64)


def _with_poss(frame: pl.DataFrame, poss: int) -> pl.DataFrame:
    return frame.with_columns(
        off_poss=pl.lit(poss, dtype=pl.Int64), def_poss=pl.lit(poss, dtype=pl.Int64)
    )


def _stub(monkeypatch, poss: int) -> None:
    n = len(PLAYERS)
    rapm = pl.DataFrame(
        {"player_id": _ids(), "o_rapm": [1.0] * n, "d_rapm": [0.5] * n, "rapm": [1.5] * n}
    )
    adj = pl.DataFrame(
        {
            "player_id": _ids(),
            "o_adj_rapm": [1.1] * n,
            "d_adj_rapm": [0.4] * n,
            "adj_rapm": [1.5] * n,
        }
    )
    monkeypatch.setattr(
        B,
        "_compile_wnba_season",
        lambda season, stype, **kw: pl.DataFrame({"game_id": ["g1"], "points": [2]}),
    )
    monkeypatch.setattr(B, "nba_rapm", lambda p, **kw: _with_poss(rapm, poss))
    monkeypatch.setattr(B, "nba_adj_rapm", lambda p, prior, **kw: _with_poss(adj, poss))
    monkeypatch.setattr(
        B,
        "nba_box_logs",
        lambda *a, **kw: {
            # game_id/team_id/min/tov: what _repair_team_logs reads off both frames.
            "player": pl.DataFrame(
                {
                    "player_id": _ids(),
                    "game_id": ["g1"] * n,
                    "team_id": pl.Series([10, 11, 12], dtype=pl.Int64),
                    "min": [40.0] * n,
                    "tov": [2.0] * n,
                }
            ),
            "team": pl.DataFrame(
                {
                    "team_id": pl.Series([10, 11, 12], dtype=pl.Int64),
                    "game_id": ["g1"] * n,
                    "plus_minus": [5, -3, 8],
                    "min": [200.0] * n,
                    "tov": [14.0] * n,
                }
            ),
        },
    )
    monkeypatch.setattr(
        B,
        "box_features",
        lambda p, t, **kw: pl.DataFrame({"player_id": _ids(), "pts": [20.0] * n, "ast": [4.0] * n}),
    )
    monkeypatch.setattr(B, "train_spm", lambda bf, target, **kw: _Coef())
    monkeypatch.setattr(
        B,
        "nba_spm",
        lambda bf, coef, **kw: pl.DataFrame(
            {
                "player_id": _ids(),
                "ospm": [2.0] * n,
                "dspm": [1.0] * n,
                "spm": [3.0] * n,
                "min": [500.0] * n,
                "gp": pl.Series([30] * n, dtype=pl.Int64),
            }
        ),
    )
    monkeypatch.setattr(
        B, "nba_player_positions", lambda s, **kw: pl.DataFrame({"player_id": _ids()})
    )
    monkeypatch.setattr(
        B,
        "nba_bpm",
        lambda p, t, pos, **kw: pl.DataFrame(
            {
                "player_id": _ids(),
                "obpm": [1.0] * n,
                "dbpm": [0.0] * n,
                "bpm": [1.0] * n,
                "min": [500.0] * n,
                "gp": pl.Series([30] * n, dtype=pl.Int64),
            }
        ),
    )
    monkeypatch.setattr(B, "calibrate_pts_per_win", lambda ts: 30.0)
    monkeypatch.setattr(
        B,
        "nba_war",
        lambda ratings, poss_, **kw: pl.DataFrame({"player_id": _ids(), "war": [2.0] * n}),
    )
    monkeypatch.setattr(
        B, "nba_player_ages", lambda s, **kw: pl.DataFrame({"player_id": _ids(), "age": [25.0] * n})
    )

    rated = []

    def _rate(poss_, box_prior, ages, season, belief):
        rated.append({"poss": poss_, "box_prior": box_prior, "ages": ages, "season": season, "belief": belief})
        columns = pl.DataFrame({"player_id": _ids(), **{c: [1.0] * n for c in B.BOBAN_COLS}})
        # A belief that names every season it has seen.
        now = pl.DataFrame({"season": [season]})
        return columns, now if belief is None else pl.concat([belief, now])

    monkeypatch.setattr(B, "rate", _rate)
    return rated


def test_impact_carries_rank_context_for_every_ranked_metric(monkeypatch, tmp_path):
    _stub(monkeypatch, poss=100)
    results = B.build_wnba_player_impact([2025], tmp_path, box_prior_models={})
    df = pl.read_parquet(results[0]["path"])
    for m in IMPACT_RANKED:
        assert df.schema[f"{m}_n"] == pl.Int64
        assert df.schema[f"{m}_rank"] == pl.Float64
        assert df.schema[f"{m}_pct"] == pl.Float64
    # BB-D38 columns ride last, null for a season with no box prior model.
    from wnba_model_publish.current_impact import D38_COLUMNS

    assert df.columns[-len(D38_COLUMNS) :] == D38_COLUMNS
    assert all(df[c].null_count() == df.height for c in D38_COLUMNS)
    # 3 players is under the 10-player rank cohort: ranks null, sample sizes populated.
    assert df["adj_rapm_rank"].null_count() == df.height
    assert df["adj_rapm_n"].to_list() == [200] * df.height
    assert df["d_adj_rapm_n"].to_list() == [100] * df.height


def test_d38_columns_fill_regular_season_rows_only(monkeypatch, tmp_path):
    """With a model for the season: box_prior_columns' values on Regular Season rows, null on
    Playoffs rows; ages from nba_player_ages; the card names the 1997-2005 rule."""
    from wnba_model_publish.current_impact import D38_COLUMNS

    _stub(monkeypatch, poss=100)
    n = len(PLAYERS)
    seen = {}

    def _cols(poss, lp, lt, bio, model):
        seen["bio"], seen["model"] = bio, model
        return pl.DataFrame(
            {"player_id": _ids(), **{c: [float(i)] * n for i, c in enumerate(D38_COLUMNS)}}
        )

    monkeypatch.setattr(B, "box_prior_columns", _cols)
    monkeypatch.setattr(
        B,
        "wnba_stats_playerindex",
        lambda *a, **kw: pl.DataFrame(
            {"person_id": _ids(), "height": ["6-2"] * n, "position": ["G"] * n}
        ),
    )
    # 2025's biostats lack player 3: her age is 2024's (this run's) plus one
    monkeypatch.setattr(
        B,
        "nba_player_ages",
        lambda s, **kw: pl.DataFrame(
            {"player_id": _ids(2), "age": [25.0, 25.0]}
            if s == "2025"
            else {"player_id": _ids(), "age": [20.0] * n}
        ),
    )
    model = object()
    res = B.build_wnba_player_impact([2024, 2025], tmp_path, box_prior_models={2025: model})[-1]
    df = pl.read_parquet(res["path"])
    rs, po = (df.filter(pl.col("season_type") == t) for t in ("Regular Season", "Playoffs"))
    assert rs.height == n and po.height == n and seen["model"] is model
    assert [rs[c].to_list() for c in D38_COLUMNS] == [[float(i)] * n for i in range(6)]
    assert all(po[c].null_count() == po.height for c in D38_COLUMNS)
    assert seen["bio"].sort("player_id")["age"].to_list() == [25.0, 25.0, 21.0]
    assert "1997-2005 leave-one-season-out" in (tmp_path / B.CARD_NAME).read_text(encoding="utf-8")
    # a one-season build with no raw store fills her age from a fetch of the season before
    B.build_wnba_player_impact([2025], tmp_path / "one", box_prior_models={2025: model})
    assert seen["bio"].sort("player_id")["age"].to_list() == [25.0, 25.0, 21.0]
    # a team-log game without possessions (a skipped fetch): no BB-D38 from mismatched samples
    monkeypatch.setattr(
        B, "_compile_wnba_season", lambda season, stype, **kw: pl.DataFrame({"game_id": ["g2"], "points": [2]})
    )
    gap = B.build_wnba_player_impact([2024, 2025], tmp_path / "gap", box_prior_models={2025: model})[-1]
    rs = pl.read_parquet(gap["path"]).filter(pl.col("season_type") == "Regular Season")
    assert all(rs[c].null_count() == rs.height for c in D38_COLUMNS)


def test_games_without_possessions_spares_the_listed_games():
    team = pl.DataFrame({"game_id": ["1021800162", "1029800096", "1022400001", "1022400002"]})
    assert B._games_without_possessions(pl.DataFrame({"game_id": ["1022400001", "1022400002"]}), team) == 0
    assert B._games_without_possessions(pl.DataFrame({"game_id": ["1022400001"]}), team) == 1


def test_league_averages_written_beside_each_season_in_three_formats(monkeypatch, tmp_path):
    # Possessions past every WNBA gate, so each metric with a value has a qualified cohort.
    _stub(monkeypatch, poss=4000)
    B.build_wnba_player_impact([2024, 2025], tmp_path, box_prior_models={})
    boban = {m for m in IMPACT_RANKED if m.startswith("boban_")}
    for season, metrics in ((2024, set(IMPACT_RANKED) - boban), (2025, set(IMPACT_RANKED))):
        stem = tmp_path / f"wnba_player_impact_league_averages_{season}"
        for ext in ("parquet", "csv", "rds"):
            assert stem.with_suffix(f".{ext}").is_file()
        avg = pl.read_parquet(stem.with_suffix(".parquet"))
        assert avg.schema == pl.Schema(LEAGUE_AVERAGES_SCHEMA)
        assert set(avg["category"].unique().to_list()) == {
            "player_impact_playoffs",
            "player_impact_regular_season",
        }
        # BOBAN needs two seasons of panel: null (so unqualified) in the first one.
        assert set(avg["metric"].unique().to_list()) == metrics
        assert avg["level"].unique().to_list() == ["wnba"]
        rs = avg.filter(
            (pl.col("category") == "player_impact_regular_season")
            & (pl.col("metric") == "adj_rapm")
        )
        assert rs["n"].to_list() == [3]
        assert rs["mean"].to_list() == [pytest.approx(1.5)]


def test_league_averages_ride_the_season_scoped_impact_upload(monkeypatch, tmp_path):
    from wnba_data_build.publish import plan_uploads

    _stub(monkeypatch, poss=100)
    B.build_wnba_player_impact([2024, 2025], tmp_path, box_prior_models={})
    names = {p.name for p in plan_uploads(tmp_path, [2025])}
    assert {
        f"wnba_player_impact_league_averages_2025.{e}" for e in ("parquet", "csv", "rds")
    } <= names
    assert not any("2024" in n for n in names)


def test_boban_carries_one_belief_through_the_seasons(monkeypatch, tmp_path):
    """One step per season, not per season_type: a playoff step would age everybody twice."""
    rated = _stub(monkeypatch, poss=100)
    results = B.build_wnba_player_impact([2023, 2024, 2025], tmp_path, box_prior_models={})
    frames = [pl.read_parquet(r["path"]) for r in results]
    assert [f["boban_projected_rating"].null_count() for f in frames] == [frames[0].height, 0, 0]
    assert [r["season"] for r in rated] == [2023, 2024, 2025]
    assert rated[0]["belief"] is None
    assert rated[2]["belief"]["season"].to_list() == [2023, 2024]
    assert sorted(rated[1]["ages"]["season"].unique().to_list()) == [2023, 2024]


def test_a_season_seeded_from_published_files_equals_the_full_build(monkeypatch, tmp_path):
    """The nightly builds a few seasons: the earlier ones' files must stand in for building them."""
    rated = _stub(monkeypatch, poss=100)
    chain = B.build_wnba_player_impact([2023, 2024, 2025], tmp_path / "chain", box_prior_models={})
    past = {r["season"]: pl.read_parquet(r["path"]) for r in chain[:2]}
    want = list(rated)
    rated.clear()
    asked = []

    def past_possessions(season):
        asked.append(season)
        return want[season - 2023]["poss"]

    kw = dict(box_prior_models={}, history=past)
    with pytest.raises(ValueError, match="history needs past_possessions"):
        B.build_wnba_player_impact([2025], tmp_path / "none", **kw)
    with pytest.raises(ValueError, match="history ends in 2024, the build starts in 2026"):
        B.build_wnba_player_impact([2026], tmp_path / "gap", past_possessions=past_possessions, **kw)
    seeded = B.build_wnba_player_impact(
        [2025], tmp_path / "seeded", past_possessions=past_possessions, **kw
    )
    assert [r["season"] for r in seeded] == [2025]
    assert asked == [2023, 2024]
    assert [r["season"] for r in rated] == [2023, 2024, 2025]
    for got, full in zip(rated, want):
        assert got["poss"].equals(full["poss"]) and got["ages"].equals(full["ages"])
    assert rated[2]["belief"].equals(want[2]["belief"])
    new = pl.read_parquet(seeded[0]["path"])
    boban = [c for c in new.columns if c.startswith("boban_")]
    assert new.select("player_id", *boban).equals(pl.read_parquet(chain[2]["path"]).select("player_id", *boban))
