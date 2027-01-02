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
#: The slice's last game day.
NIGHT = dt.date(2015, 6, 16)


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
    top = max(models)
    assert sorted(models) == list(range(1997, top + 1)) and top >= 2027
    for s, m in models.items():
        assert s not in m.train_seasons
        if s > 2005:
            assert max(m.train_seasons) == s - 1, s  # every earlier season, nothing later
    assert models[top].train_seasons == list(range(1997, top))


def test_current_impact_build(models, store, tmp_path):
    (res,) = _build(models, store, tmp_path / "out")
    out = pl.read_parquet(res["path"])
    assert res["rows"] == out.height > 0 and res["season"] == 2015
    # weekly, then the slice's last game day (2015-06-16) and the day after it: before and after that night
    assert out["as_of"].unique().sort().to_list() == [
        OPENING,
        dt.date(2015, 6, 12),
        NIGHT,
        dt.date(2015, 6, 17),
    ]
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


def _league_average(out, poss, side) -> dict[dt.date, float]:
    """Per date: the ratings averaged over the possessions of the 365 days before it, counted here by hand."""
    cols = [f"{side}_player_{i}" for i in range(1, 6)]
    rate = {"off": "o_current_impact", "def": "d_current_impact"}[side]
    got = {}
    for (day,), rated in out.group_by("as_of"):
        window = pl.col("game_date").is_between(day - dt.timedelta(days=365), day, closed="left")
        on = poss.filter(window).unpivot(on=cols, value_name="player_id").group_by("player_id").len()
        f = rated.join(on, on="player_id")
        got[day] = (f[rate] * f["len"]).sum() / f["len"].sum()
    return got


def test_current_impact_zero_is_the_league_average_on_every_date(
    models, store, tmp_path, monkeypatch
):
    """Opening night, the weekly date, the last game day (its own prior) and the day after it."""
    out = pl.read_parquet(_build(models, store, tmp_path / "a")[0]["path"])
    seen = []

    def uncentered(ratings, possessions):
        seen.append(possessions)
        return ratings

    monkeypatch.setattr(C, "center_current_impact", uncentered)
    raw = pl.read_parquet(_build(models, store, tmp_path / "b")[0]["path"])
    (poss,) = seen
    for side in ("off", "def"):
        got = _league_average(out, poss, side)
        assert len(got) == 4
        np.testing.assert_allclose(list(got.values()), 0, atol=1e-9)
        # the build without the centering is off zero, so the check can fail
        assert max(abs(v) for v in _league_average(raw, poss, side).values()) > 0.01
    # one shift per date and side: gaps between players stay
    both = out.join(raw, on=["as_of", "player_id"], suffix="_raw", validate="1:1")
    assert both.height == out.height == raw.height
    for c in ("o_current_impact", "d_current_impact", "current_impact"):
        shift = pl.col(c) - pl.col(f"{c}_raw")
        spread = both.group_by("as_of").agg(d=shift.max() - shift.min())
        assert spread["d"].max() < 1e-12


def _same(a: pl.DataFrame, b: pl.DataFrame) -> None:
    """Same rows, ids and counts equal, floats within 1e-12 (reruns differ in the last bit)."""
    a, b = (f.sort("as_of", "player_id") for f in (a, b))
    assert a.columns == b.columns and a.height == b.height > 0
    for c in a.columns:
        if a[c].dtype.is_float():
            np.testing.assert_allclose(a[c], b[c], rtol=0, atol=1e-12, err_msg=c)
        else:
            assert a[c].equals(b[c]), c


def _played_through(store, last: str) -> None:
    """Cut the store's 2015 logs and possessions to the games through ``last``."""
    _drop_poss(store, 2015, lambda d: d <= last)
    for name in ("regular-season", "regular-season_p"):
        f = store[0] / "leaguegamelog" / "2015" / f"{name}.json"
        _rows(f, lambda d: str(d["GAME_DATE"])[:10] <= last)


def test_the_last_game_day_is_what_the_run_before_that_night_rated(models, store, tmp_path):
    """June 7, the day after June 6's games: the run after June 7's games keeps the ratings the run before
    them had as its newest date, every column. Read at opening night's prior they would differ."""
    night = dt.date(2015, 6, 7)
    _played_through(store, "2015-06-07")
    full = pl.read_parquet(_build(models, store, tmp_path / "a")[0]["path"])
    assert full["as_of"].unique().sort().to_list() == [OPENING, night, dt.date(2015, 6, 8)]
    _played_through(store, "2015-06-06")
    prev = pl.read_parquet(_build(models, store, tmp_path / "b")[0]["path"])
    assert prev["as_of"].max() == night
    got = full.filter(pl.col("as_of") == night)
    _same(got, prev.filter(pl.col("as_of") == night))
    first = full.filter(pl.col("as_of") == OPENING).select("player_id", w="o_prior")
    moved = got.join(first, on="player_id").select((pl.col("o_prior") - pl.col("w")).abs().max())
    assert moved.item() > 0.1


def test_the_last_game_day_changes_no_other_date(models, store, tmp_path, monkeypatch):
    """The dates published before the game day was added come out the same."""
    full = pl.read_parquet(_build(models, store, tmp_path / "a")[0]["path"])
    seen = []
    real = C.wnba_current_impact

    def without_night(poss, priors, every):
        seen.append(priors["prior_date"].unique())
        return real(poss, priors, [d for d in every if d != NIGHT])

    monkeypatch.setattr(C, "wnba_current_impact", without_night)
    monkeypatch.setattr(C, "with_prior", lambda rated, prior: rated)
    old = pl.read_parquet(_build(models, store, tmp_path / "b")[0]["path"])
    assert NIGHT not in seen[0].to_list()  # the filter never reads that date's prior
    _same(full.filter(pl.col("as_of") != NIGHT), old)


def test_a_last_game_day_on_a_weekly_date_adds_nothing(models, store, tmp_path):
    _played_through(store, "2015-06-12")
    out = pl.read_parquet(_build(models, store, tmp_path / "out")[0]["path"])
    days = [OPENING, dt.date(2015, 6, 12), dt.date(2015, 6, 13)]
    assert out["as_of"].unique().sort().to_list() == days
    assert out.select(pl.struct("player_id", "as_of").is_unique().all()).item()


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


@pytest.mark.parametrize("how", ["no file", "no rows"])
def test_current_impact_skips_the_newest_season_with_no_possessions_yet(
    models, store, tmp_path, how
):
    """May: the newest season has no possessions file, or an empty one. Either way it is not written."""
    full = _build(models, store, tmp_path / "full", seasons=(2015,))
    f = store[1] / "wnba_possessions_2015.parquet"
    if how == "no file":
        f.unlink()
    else:
        pl.read_parquet(f).head(0).write_parquet(f)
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
    """Team-log games without player lines are a stale capture (2026's stopped at Jul 22 once)."""
    raw = store[0]
    _rows(
        raw / "leaguegamelog" / "2015" / "regular-season_p.json",
        lambda d: str(d["GAME_DATE"])[:10] < "2015-06-16",
    )
    with pytest.raises(
        ValueError, match="4 team-log games have no player lines, the latest 2015-06-16"
    ):
        C.season_logs(2015, str(raw))


def test_only_a_known_forfeit_may_lack_player_lines(store, monkeypatch):
    """A mid-season game without player lines raises too, unless it is a listed forfeit (2018's Aces game)."""
    assert "1021800162" in C.NO_PLAYER_LINES and C.NO_PLAYER_LINES <= C.NO_POSSESSIONS
    raw = store[0]
    gid = sorted(_game_ids(raw, 2015, lambda d: str(d["GAME_DATE"])[:10] == "2015-06-11"))[0]
    _rows(
        raw / "leaguegamelog" / "2015" / "regular-season_p.json", lambda d: str(d["GAME_ID"]) != gid
    )
    with pytest.raises(
        ValueError, match="1 team-log games have no player lines, the latest 2015-06-11"
    ):
        C.season_logs(2015, str(raw))
    monkeypatch.setattr(C, "NO_PLAYER_LINES", C.NO_PLAYER_LINES | {gid.zfill(10)})
    p, t = C.season_logs(2015, str(raw))
    assert gid in set(t["game_id"]) and gid not in set(p["game_id"])


def _drop_poss(store, season: int, keep) -> None:
    f = store[1] / f"wnba_possessions_{season}.parquet"
    gone = _game_ids(store[0], season, lambda d: not keep(str(d["GAME_DATE"])[:10]))
    pl.read_parquet(f).filter(~pl.col("game_id").cast(pl.Utf8).is_in(sorted(gone))).write_parquet(f)


def _dates_of(raw, season: int) -> set[str]:
    doc = json.loads(
        (raw / "leaguegamelog" / str(season) / "regular-season.json").read_text(encoding="utf-8")
    )
    rs = doc["resultSets"][0]
    return {str(r[rs["headers"].index("GAME_DATE")])[:10] for r in rs["rowSet"]}


def test_the_season_in_progress_rates_through_its_last_possession_day(
    models, store, tmp_path, capsys, monkeypatch
):
    """Possessions a game day behind the team log (the weekly run's normal case): rated through the last
    day with possessions, with a warning. The same file for a finished season (run later) raises, and
    more than TAIL_GAME_DAYS missing game days raise in season too."""
    _drop_poss(store, 2015, lambda d: d < "2015-06-16")  # the fixture's last game day, Jun 16
    with pytest.raises(ValueError, match="no possessions, the latest 2015-06-16"):
        _build(models, store, tmp_path / "done")  # run today: 2015 is finished
    monkeypatch.setattr(C, "_today", lambda: dt.date(2015, 6, 17))
    (res,) = _build(models, store, tmp_path / "out")
    dates = pl.read_parquet(res["path"])["as_of"].unique().sort().to_list()
    assert dates[-1] == dt.date(2015, 6, 15)
    assert "after 2015-06-14 have no possessions yet" in capsys.readouterr().out
    _drop_poss(store, 2015, lambda d: d < "2015-06-12")  # Jun 12, 14, 16: three game days
    with pytest.raises(ValueError, match="3 team-log games|team-log games have no possessions"):
        _build(models, store, tmp_path / "long")
    shutil.copytree(FX / "possessions", store[1], dirs_exist_ok=True)
    _drop_poss(store, 2015, lambda d: d != "2015-06-11")  # a gap inside the season in progress
    with pytest.raises(ValueError, match="no possessions, the latest 2015-06-11"):
        _build(models, store, tmp_path / "gap")


def test_a_stale_possessions_file_raises(models, store, tmp_path):
    """A gap inside the season, or any gap in a finished season, is a stale or partial possessions file."""
    _drop_poss(store, 2015, lambda d: d != "2015-06-11")
    with pytest.raises(
        ValueError, match="team-log games have no possessions, the latest 2015-06-11"
    ):
        _build(models, store, tmp_path / "a")
    shutil.copytree(FX / "possessions", store[1], dirs_exist_ok=True)
    end14 = max(_dates_of(store[0], 2014))
    _drop_poss(store, 2014, lambda d: d < end14)
    with pytest.raises(
        ValueError, match=f"season 2014: .* team-log games have no possessions, the latest {end14}"
    ):
        _build(models, store, tmp_path / "b")


def test_ages_fill_from_her_latest_earlier_season():
    """Her own age, else her latest earlier season's plus the gap, three seasons back at most."""
    frames = {
        2015: pl.DataFrame({"player_id": [1], "age": [30.0]}),
        2014: pl.DataFrame({"player_id": [1, 2], "age": [29.0, 24.0]}),
        2012: pl.DataFrame({"player_id": [3, 2], "age": [21.0, 20.0]}),
        2011: pl.DataFrame({"player_id": [5], "age": [30.0]}),
        2016: pl.DataFrame({"player_id": [4], "age": [26.0]}),
    }
    got = C.filled_ages(2015, frames.get).sort("player_id")
    # 2 takes 2014's 24+1 (not 2012's 20+3); 4 appears only later and 5 four seasons back: neither read
    assert got.rows() == [(1, 30.0), (2, 25.0), (3, 24.0)]
    assert C.filled_ages(1997, lambda y: None).height == 0


def test_the_prior_reads_only_box_lines_before_the_date(models, store, tmp_path):
    """Scrambling 2015's player box lines on or after June 12 leaves that date's priors and ratings unchanged."""
    raw = store[0]
    base = pl.read_parquet(_build(models, store, tmp_path / "a")[0]["path"])
    f = raw / "leaguegamelog" / "2015" / "regular-season_p.json"
    doc = json.loads(f.read_text(encoding="utf-8"))
    rs = doc["resultSets"][0]
    i_date, i_pts = rs["headers"].index("GAME_DATE"), rs["headers"].index("PTS")
    for r in rs["rowSet"]:
        if str(r[i_date])[:10] >= "2015-06-12":
            r[i_pts] = 60
    f.write_text(json.dumps(doc), encoding="utf-8")
    got = pl.read_parquet(_build(models, store, tmp_path / "b")[0]["path"])
    cut = dt.date(2015, 6, 12)
    a, b = (x.filter(pl.col("as_of") == cut).sort("player_id") for x in (base, got))
    assert a.height > 100 and a["player_id"].equals(b["player_id"])
    for c in ("o_prior", "d_prior", "current_impact"):
        np.testing.assert_allclose(b[c], a[c], rtol=0, atol=1e-12)
    late = (
        x.filter(pl.col("as_of") == dt.date(2015, 6, 17)).sort("player_id") for x in (base, got)
    )
    assert (
        next(late)["o_prior"] - next(late)["o_prior"]
    ).abs().max() > 0.1  # the scramble does reach later dates


def test_a_near_empty_season_is_not_written(models, store, tmp_path, monkeypatch):
    monkeypatch.setattr(C, "MIN_PLAYERS_LAST_DATE", 10_000)
    with pytest.raises(ValueError, match="under 10000; not written"):
        _build(models, store, tmp_path / "out")
    assert not list((tmp_path / "out").glob("wnba_current_impact_*"))
    monkeypatch.setattr(
        C, "_today", lambda: dt.date(2015, 6, 17)
    )  # in progress, its first two weeks: early weeks list fewer
    assert _build(models, store, tmp_path / "live")[0]["rows"] > 0
    monkeypatch.setattr(C, "EARLY_DAYS", 7)  # past the first weeks the gate holds in season too
    with pytest.raises(ValueError, match="under 10000; not written"):
        _build(models, store, tmp_path / "later")


def test_d38_columns_on_real_2015_box_lines(models, store, monkeypatch):
    """``wnba_player_impact``'s BB-D38 columns: the box prior at the WNBA padding, and a season rating that
    sits nearer that prior than plain RAPM does for most players (observed on the slice: 64% of 131)."""
    from sportsdataverse.nba.nba_rapm import nba_rapm

    raw = str(store[0])
    lp, lt = C.season_logs(2015, raw)
    dates = lt.select(
        "game_id", pl.col("game_date").cast(pl.Utf8).str.slice(0, 10).str.to_date()
    ).unique("game_id")
    poss = C.regular_possessions(2015, store[1], dates)
    bio = C.season_bio(2015, raw)
    d = C.box_prior_columns(poss, lp, lt, bio, models[2015])
    assert (
        d.columns == ["player_id", *C.D38_COLUMNS]
        and d.height > 100
        and d.null_count().sum_horizontal().item() == 0
    )
    r = d.join(nba_rapm(poss).select("player_id", "rapm"), on="player_id")
    nearer = ((r["reml_rapm"] - r["box_prior"]).abs() < (r["reml_rapm"] - r["rapm"]).abs()).mean()
    assert nearer > 0.55
    monkeypatch.setattr(
        C, "WNBA_BOX_PRIOR_PAD_POSS", 1000.0
    )  # the NBA's: the padding reaches the features
    nba_pad = C.box_prior_columns(poss, lp, lt, bio, models[2015])
    assert (
        nba_pad.sort("player_id")["box_prior"] - d.sort("player_id")["box_prior"]
    ).abs().max() > 0.5


def test_the_cli_parses_current_impact():
    a = build_parser().parse_args(
        ["current-impact", "--seasons", "2007:2026", "--out", "o", "--raw-store-dir", "r"]
    )
    assert a.seasons == list(range(2007, 2027)) and a.tag == "wnba_current_impact" and not a.publish


def test_publish_refuses_an_out_dir_holding_other_tables(monkeypatch, tmp_path):
    from wnba_model_publish import cli

    for stem in ("wnba_current_impact_2015", "wnba_player_impact_2015"):
        (tmp_path / f"{stem}.parquet").write_bytes(b"PAR1")
    built = [{"season": 2015, "rows": 1, "path": tmp_path / "wnba_current_impact_2015.parquet"}]
    monkeypatch.setattr(C, "build_wnba_current_impact", lambda *a, **k: built)
    argv = ["current-impact", "--seasons", "2015", "--out", str(tmp_path), "--raw-store-dir", str(tmp_path), "--dry-run"]
    with pytest.raises(SystemExit, match="other tables"):
        cli.main(argv)


BODY = ("height_rel", "position_c")


def test_the_height_free_models_are_read_only_with_the_switch(models, monkeypatch):
    """Unset or ``0`` reads the published models; ``1`` the ones fitted without height and position."""
    for off in (None, "0", ""):
        monkeypatch.delenv(C.HEIGHT_FREE_ENV, raising=False)
        if off is not None:
            monkeypatch.setenv(C.HEIGHT_FREE_ENV, off)
        assert not C.height_free()
        assert C.load_box_prior_models()[2015].feature_names == models[2015].feature_names
    monkeypatch.setenv(C.HEIGHT_FREE_ENV, "1")
    free = C.load_box_prior_models()
    assert sorted(free) == sorted(models)
    for s, m in free.items():
        assert m.feature_names == [n for n in models[s].feature_names if n not in BODY], s
        assert m.train_seasons == models[s].train_seasons, s  # the same walk-forward seasons
    assert C.load_box_prior_models(C.MODELS_PATH)[2015].feature_names == models[2015].feature_names


def test_height_free_columns_do_not_move_with_a_listed_height(models, store, monkeypatch):
    """Six more listed inches for half the league move the published columns and not the height-free ones."""
    raw = str(store[0])
    lp, lt = C.season_logs(2015, raw)
    dates = lt.select("game_id", pl.col("game_date").cast(pl.Utf8).str.slice(0, 10).str.to_date()).unique("game_id")
    poss = C.regular_possessions(2015, store[1], dates)
    bio = C.season_bio(2015, raw)
    taller = bio.with_columns(
        pl.when(pl.col("player_id") % 2 == 0).then(pl.col("height_in") + 6).otherwise(pl.col("height_in")).alias("height_in"),
        (5.0 - pl.col("position_num")).alias("position_num"),
    )
    monkeypatch.setenv(C.HEIGHT_FREE_ENV, "1")
    free = C.load_box_prior_models()[2015]

    def moved(model):
        a = C.box_prior_columns(poss, lp, lt, bio, model).sort("player_id")
        b = C.box_prior_columns(poss, lp, lt, taller, model).sort("player_id")
        return max(float((a[c] - b[c]).abs().max()) for c in C.D38_COLUMNS)

    assert moved(models[2015]) > 0.5  # observed on the slice: 1.47 from the height and position alone
    assert moved(free) < 1e-9


def test_the_current_rating_builds_from_the_height_free_models(models, store, tmp_path, monkeypatch):
    """With the switch and no models passed, the build reads the height-free file: the same rows, close values
    (observed on the slice, 669 rows: the total rating correlates 0.982 and moves up to 0.81)."""
    monkeypatch.setattr(C, "_today", lambda: dt.date(2015, 6, 17))
    a = pl.read_parquet(_build(models, store, tmp_path / "a")[0]["path"])
    monkeypatch.setenv(C.HEIGHT_FREE_ENV, "1")
    b = pl.read_parquet(_build(None, store, tmp_path / "b")[0]["path"])
    j = a.join(b, on=["player_id", "as_of"], suffix="_b")
    assert j.height == a.height == b.height > 600
    moved = (j["current_impact"] - j["current_impact_b"]).abs().max()
    assert 0.3 < moved < 1.5
    assert np.corrcoef(j["current_impact"], j["current_impact_b"])[0, 1] > 0.95
