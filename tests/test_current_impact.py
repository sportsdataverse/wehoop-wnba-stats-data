"""The WNBA current-impact build (NM-0407) on real WNBA slices (tests/fixtures/current_impact, README there)."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from sportsdataverse.nba.nba_box_prior import BOX_PRIOR_FEATURES, apply_box_prior
from wnba_model_publish import current_impact as C
from wnba_model_publish.cli import build_parser

FX = Path(__file__).parent / "fixtures" / "current_impact"
OPENING = dt.date(2015, 6, 5)


@pytest.fixture(scope="module")
def models():
    return C.load_box_prior_models()


@pytest.fixture
def store(tmp_path):
    """A writable copy of the fixture's raw store and possessions."""
    shutil.copytree(FX / "raw", tmp_path / "raw")
    shutil.copytree(FX / "possessions", tmp_path / "poss")
    return tmp_path / "raw", tmp_path / "poss"


def _build(models, store, out, seasons=(2015,), **kw):
    raw, poss = store
    kw = {"models": models, "start": 2014, **kw}
    return C.build_wnba_current_impact(
        list(seasons), out, raw_store_dir=str(raw), poss_dir=poss, **kw
    )


def _rows(path: Path, keep) -> None:
    """Rewrite a raw-store JSON in place, keeping the rows ``keep(row_dict)`` accepts."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    rs = doc["resultSets"][0]
    rs["rowSet"] = [r for r in rs["rowSet"] if keep(dict(zip(rs["headers"], r)))]
    path.write_text(json.dumps(doc), encoding="utf-8")


def test_committed_models_reproduce_the_d38_fit_priors(models):
    """The JSON export is the fit: applying it to the fit's own features gives the fit's priors."""
    fx = pl.read_parquet(FX / "d38_fit_features_priors.parquet")
    assert sorted(fx["season"].unique()) == [2004, 2015, 2026]
    for (s,), f in fx.group_by("season"):
        got = apply_box_prior(f.select("player_id", *BOX_PRIOR_FEATURES), models[s])
        np.testing.assert_allclose(got["o_prior"], f["o_prior"], rtol=0, atol=1e-9)
        np.testing.assert_allclose(got["d_prior"], f["d_prior"], rtol=0, atol=1e-9)


def test_models_are_walk_forward(models):
    assert sorted(models) == list(range(1997, 2028))
    for s, m in models.items():
        assert s not in m.train_seasons
        if s > 2005:
            assert max(m.train_seasons) == s - 1, s  # every earlier season, nothing later
    assert models[2027].train_seasons == list(range(1997, 2027))


def test_current_impact_build(models, store, tmp_path):
    (res,) = _build(models, store, tmp_path / "out")
    out = pl.read_parquet(res["path"])
    assert res["rows"] == out.height > 0 and res["season"] == 2015
    assert out["as_of"].unique().sort().to_list() == [OPENING, dt.date(2015, 6, 12)]
    assert out["season"].unique().to_list() == [
        2015
    ]  # opening night too (its last games are 2014's)
    assert out.select(pl.struct("player_id", "as_of").is_unique().all()).item()
    assert (out["last_game_date"] < out["as_of"]).all()
    assert (out["as_of"] - out["last_game_date"] <= dt.timedelta(days=C.ACTIVE_DAYS)).all()
    night = out.filter(pl.col("as_of") == OPENING)
    assert night.height > 100 and (night["off_poss"] == 0).all()  # no 2015 game yet ...
    assert (
        night["o_prior"].abs().min() > 0
    )  # ... but last season's box lines give every player a prior
    np.testing.assert_allclose(
        out["current_impact"], out["o_current_impact"] + out["d_current_impact"]
    )
    for ext in ("csv", "rds"):
        assert Path(res["path"]).with_suffix(f".{ext}").exists()


def _game_ids(raw: Path, season: int, keep) -> set[str]:
    doc = json.loads(
        (raw / "leaguegamelog" / str(season) / "regular-season.json").read_text(encoding="utf-8")
    )
    rs = doc["resultSets"][0]
    return {
        str(d["GAME_ID"]) for d in (dict(zip(rs["headers"], r)) for r in rs["rowSet"]) if keep(d)
    }


def test_current_impact_reads_only_games_before_the_date(models, store, tmp_path):
    """Rewriting 2015's possessions on or after June 12 leaves that date's ratings unchanged; rewriting the week
    before it moves them (so the comparison can fail)."""
    raw, poss = store
    cut = dt.date(2015, 6, 12)

    def at(tag, cond):
        f = poss / "wnba_possessions_2015.parquet"
        orig = pl.read_parquet(f)
        if cond is not None:
            ids = _game_ids(raw, 2015, cond)
            orig.with_columns(
                pl.when(pl.col("game_id").cast(pl.Utf8).is_in(sorted(ids)))
                .then(3)
                .otherwise(pl.col("points"))
                .alias("points")
            ).write_parquet(f)
        (res,) = _build(models, store, tmp_path / tag)
        orig.write_parquet(f)
        return pl.read_parquet(res["path"]).filter(pl.col("as_of") == cut).sort("player_id")

    base = at("a", None)
    after = at("b", lambda d: str(d["GAME_DATE"])[:10] >= str(cut))
    before = at("c", lambda d: str(d["GAME_DATE"])[:10] < str(cut))
    assert base["player_id"].equals(after["player_id"]) and base.height > 100
    np.testing.assert_allclose(after["current_impact"], base["current_impact"], rtol=0, atol=1e-12)
    assert (before["current_impact"] - base["current_impact"]).abs().max() > 0.1


def test_current_impact_skips_the_newest_season_with_no_possessions_yet(models, store, tmp_path):
    """May: the newest season has no possessions file. The earlier seasons are still written, unchanged."""
    full = _build(models, store, tmp_path / "full", seasons=(2015,))
    (store[1] / "wnba_possessions_2015.parquet").unlink()
    assert _build(models, store, tmp_path / "none", seasons=(2015,)) == []
    assert not list((tmp_path / "none").glob("wnba_current_impact_*"))
    with pytest.raises(ValueError, match="warm-up only"):
        _build(models, store, tmp_path / "x", seasons=(2014,))
    assert full[0]["season"] == 2015


@pytest.mark.parametrize("season", [2013, 2014])
def test_current_impact_raises_when_an_earlier_season_has_no_possessions(
    models, store, tmp_path, season
):
    """Only the newest season may be missing: an earlier one (2013 is the lead-in season) is a data error."""
    (store[1] / f"wnba_possessions_{season}.parquet").unlink()
    with pytest.raises(ValueError, match="no regular-season possessions"):
        _build(models, store, tmp_path / "out")


def test_current_impact_needs_a_model_for_every_filter_season(models, store, tmp_path):
    with pytest.raises(ValueError, match="no box prior model"):
        _build({k: v for k, v in models.items() if k != 2015}, store, tmp_path / "out")


def test_a_stale_player_log_raises(store):
    """The player log ending before the team log is a stale capture (2026's stopped at Jul 22 once)."""
    raw = store[0]
    _rows(
        raw / "leaguegamelog" / "2015" / "regular-season_p.json",
        lambda d: str(d["GAME_DATE"])[:10] < "2015-06-16",
    )
    with pytest.raises(
        ValueError, match="player leaguegamelog ends 2015-06-14, the team log 2015-06-16"
    ):
        C.season_logs(2015, str(raw))


def test_a_game_missing_from_the_player_log_alone_is_not_stale(store):
    """A forfeit has team lines and no player lines; a mid-season gap is not staleness."""
    raw = store[0]
    gid = sorted(_game_ids(raw, 2015, lambda d: str(d["GAME_DATE"])[:10] == "2015-06-11"))[0]
    _rows(
        raw / "leaguegamelog" / "2015" / "regular-season_p.json",
        lambda d: str(d["GAME_ID"]) != gid,
    )
    p, t = C.season_logs(2015, str(raw))
    assert gid in set(t["game_id"]) and gid not in set(p["game_id"])


def test_the_cli_parses_current_impact():
    a = build_parser().parse_args(
        ["current-impact", "--seasons", "2007:2026", "--out", "o", "--raw-store-dir", "r"]
    )
    assert a.seasons == list(range(2007, 2027)) and a.tag == "wnba_current_impact" and not a.publish
