"""Registry of the published WNBA stats datasets — the R creation scripts' contract.

Each entry names where a dataset comes from in the raw store and where it goes on
``sportsdataverse-data``, so the builders stay declarative and the release tags
live in one place rather than scattered across ten scripts.

``wehoop_type`` is not decoration: the R producers stamp it via
``wehoop:::make_wehoop_data(type, timestamp)`` and it is what
``print.wehoop_data`` shows as the header. The strings are copied verbatim from
the scripts they replace so published artifacts keep identifying themselves the
same way.

Datasets whose source is ``None`` are *derived* rather than reshaped from a single
endpoint (shots comes out of play-by-play), and are built by dedicated code.
"""

from __future__ import annotations

from typing import NamedTuple


class Dataset(NamedTuple):
    """One published dataset."""

    key: str
    #: Raw-store endpoint, or None when the dataset is derived from another.
    endpoint: str | None
    #: resultSet name within the payload; None takes the first non-empty set.
    result_set: str | None
    #: Released filename stem; the season is appended (``standings_2025``).
    stem: str
    release_tag: str
    #: Stamped as the rds's ``wehoop_type``.
    wehoop_type: str
    #: "season" = one payload per season; "game" = one per game, bound per season.
    level: str = "season"
    #: Earliest season upstream actually covers. Seasons before it are refused by
    #: the builder rather than published as a well-formed frame holding a
    #: fraction of a season -- see ``officials``.
    first_season: int | None = None
    #: False = built in memory for the datasets derived from it, but never written,
    #: uploaded or copied into the tree -- another pipeline owns its release files.
    published: bool = True


_R = "from wehoop data repository"

DATASETS: tuple[Dataset, ...] = (
    Dataset(
        "standings",
        "leaguestandingsv3",
        None,
        "standings",
        "wnba_stats_standings",
        f"WNBA Stats League Standings V3 {_R}",
    ),
    Dataset(
        "player_season_stats",
        "leaguedashplayerstats",
        None,
        "player_season_stats",
        "wnba_stats_player_season_stats",
        f"WNBA Stats Player Season Stats {_R}",
    ),
    Dataset(
        "team_season_stats",
        "leaguedashteamstats",
        None,
        "team_season_stats",
        "wnba_stats_team_season_stats",
        f"WNBA Stats Team Season Stats {_R}",
    ),
    Dataset(
        "lineups",
        "leaguedashlineups",
        None,
        "lineups",
        "wnba_stats_lineups",
        f"WNBA Stats Lineups {_R}",
    ),
    Dataset(
        "rosters",
        "commonteamroster",
        "CommonTeamRoster",
        "rosters",
        "wnba_stats_rosters",
        f"WNBA Stats Rosters {_R}",
    ),
    Dataset(
        "coaches",
        "commonteamroster",
        "Coaches",
        "coaches",
        "wnba_stats_coaches",
        f"WNBA Stats Coaches {_R}",
    ),
    Dataset(
        "draft",
        "drafthistory",
        None,
        "draft",
        "wnba_stats_draft",
        f"WNBA Stats Draft History {_R}",
    ),
    Dataset(
        "schedules",
        "leaguegamelog",
        None,
        "wnba_stats_schedule",
        "wnba_stats_schedules",
        f"WNBA Stats Schedule {_R}",
    ),
    Dataset(
        "player_game_logs",
        "leaguegamelog",
        None,
        "player_game_logs",
        "wnba_stats_player_game_logs",
        f"WNBA Stats Player Game Logs {_R}",
    ),
    # -- per-game, bound into one frame per season --------------------------------
    Dataset(
        "pbp",
        "playbyplayv3",
        None,
        "play_by_play",
        "wnba_stats_pbp",
        f"WNBA Stats Play-by-Play {_R}",
        level="game",
        # The published pbp on wnba_stats_pbp is the v3 pipeline's
        # wnba_play_by_play_{season} (v3_backfill + v3_cutover). This frame only
        # feeds shots; writing it put a second, legacy-shaped play_by_play_{season}
        # beside the v3 file on the same tag and in the tree.
        published=False,
    ),
    Dataset(
        "game_rosters",
        "boxscoresummaryv2",
        "InactivePlayers",
        "game_rosters",
        "wnba_stats_game_rosters",
        f"WNBA Stats Game Rosters {_R}",
        level="game",
    ),
    Dataset(
        "officials",
        "boxscoresummaryv2",
        "Officials",
        "officials",
        "wnba_stats_officials",
        f"WNBA Stats Officials {_R}",
        level="game",
        # stats.wnba.com starts officiating crews in 2004, and starts them
        # complete: 240/240 games in 2004 versus 2/158 in 1998, 1/203 in 1999,
        # 2/274 in 2001, 1/273 in 2002 (1997/2000/2003 carry none at all).
        # Those stray games build into a valid 3-6 row frame that looks like a
        # season and isn't, so the floor is enforced here rather than left to
        # whoever next passes --seasons 1998.
        first_season=2004,
    ),
    Dataset(
        "player_boxscores",
        "boxscoretraditionalv3",
        None,
        "player_boxscores",
        "wnba_stats_player_boxscores",
        f"WNBA Stats Player Boxscores {_R}",
        level="game",
    ),
    Dataset(
        "team_boxscores",
        "boxscoretraditionalv3",
        None,
        "team_boxscores",
        "wnba_stats_team_boxscores",
        f"WNBA Stats Team Boxscores {_R}",
        level="game",
    ),
    # -- derived ------------------------------------------------------------------
    Dataset(
        "shots",
        None,
        None,
        "shots",
        "wnba_stats_shots",
        f"WNBA Stats Shots {_R}",
        level="derived",
    ),
    # -- derived from the committed tree (stages 16-17, F3b-T3 / F4-T4) -------------
    #
    # Built by sdv-py over the season's `shots` -- the frame this run just built,
    # or the committed `wnba_stats/shots/parquet/shots_{Y}.parquet` when shots is
    # not in the run (cli.build_dataset). `rolling_windows` also reads every
    # earlier committed shots season (career history), dated by the committed
    # schedule master plus this season's `schedules`.
    Dataset(
        "rolling_windows",
        None,
        None,
        "rolling_windows",
        "wnba_stats_rolling_windows",
        f"WNBA Stats Rolling Shooting Windows {_R}",
        level="derived",
    ),
    Dataset(
        "metric_curves",
        None,
        None,
        "metric_curves",
        "wnba_stats_metric_curves",
        f"WNBA Stats Metric Curves {_R}",
        level="derived",
    ),
    # -- Inside the Game (stages 18-19) -------------------------------------------
    #
    # Flat `{params, <rows key>: [...]}` payloads, not resultSets: built by
    # inside_the_game.py, `result_set` naming the rows key. Both answer HTTP 500
    # for 2024 and earlier, hence the floor.
    Dataset(
        "shot_quality",
        "shotqualityleaders",
        "shots",
        "shot_quality",
        "wnba_stats_shot_quality",
        f"WNBA Stats Shot Quality Leaders {_R}",
        first_season=2025,
    ),
    Dataset(
        "gravity",
        "gravityleaders",
        "leaders",
        "gravity",
        "wnba_stats_gravity",
        f"WNBA Stats Gravity Leaders {_R}",
        first_season=2025,
    ),
    # -- derived from the committed v3 possessions + schedules (stage 20) --------------
    #
    # sdv-py's `wnba_team_strength` over the season's two v3 files in the tree, so it
    # never reads the raw store. Built only by the nightly season refresh, right after it
    # copies those files in (NIGHTLY_ONLY).
    Dataset(
        "team_strength",
        None,
        None,
        "team_strength",
        "wnba_stats_team_strength",
        f"WNBA Stats Team Strength {_R}",
        level="derived",
    ),
    # -- the league office's files (stages 21-22) --------------------------------------
    #
    # One raw file per date, joined to the schedule. referee_assignments is
    # official.nba.com's crew list; injury_report is the league's PDFs, already parsed.
    Dataset(
        "referee_assignments",
        "official_nba_referee_assignments",
        None,
        "referee_assignments",
        "wnba_stats_referee_assignments",
        f"WNBA Stats Referee Assignments {_R}",
        first_season=2018,  # the feed has the WNBA from May 2018
    ),
    Dataset(
        "injury_report",
        "injury_report",
        None,
        "injury_report",
        "wnba_stats_injury_report",
        f"WNBA Stats Official Injury Report {_R}",
        first_season=2026,  # the league's archive starts 2026-05-07
    ),
)

#: Left out of a run that names no dataset (the daily compile). Publishing follows every
#: build, so one raise here (a stale season's possessions) would upload nothing for that
#: season; and a past season rebuilt from the tree would overwrite the release's backfill.
NIGHTLY_ONLY: tuple[str, ...] = ("team_strength",)

#: The Inside the Game datasets (inside_the_game.py builds them).
INSIDE_THE_GAME: tuple[str, ...] = ("shot_quality", "gravity")

#: Reader-facing description per release tag: the body a tag is created with
#: (``upload_artifacts(notes=)``) and the paragraph its generated dataset page
#: carries. A tag with no entry keeps publish.py's generic body.
RELEASE_NOTES: dict[str, str] = {
    "wnba_stats_team_strength": (
        "Team strength -- adjusted offensive, defensive and net ratings, strength of schedule and "
        "strength of victory, with pace and the four factors for and against. One row per (season, "
        "team), regular season only (Commissioner's Cup final and playoff games are not "
        "counted), computed by `sportsdataverse.nba.nba_team_strength` from the committed "
        "`wnba_stats_possessions` and `wnba_stats_schedules`. `adj_off_rtg` / `adj_def_rtg` / "
        "`adj_net_rtg` are a possession-level ridge regression with a home-court term: points per "
        "100 possessions against an average opponent on a neutral court. `sos` is the mean "
        "opponent `adj_net_rtg` over the team's games and `sov` the same over its wins. Pace is "
        "per 40 minutes. Every metric carries `_rank` (1 = best; 1 = hardest schedule for `sos`), "
        "`_pct` (percentile) and `_n` (the sample behind it). `wins` / `losses` come from the "
        "schedule's final scores; a game never played (scored 0-0) counts for neither side. The "
        "current season is as of the last nightly refresh. Span 1997-present (seasons are calendar years)."
    ),
    "wnba_stats_rolling_windows": (
        "Rolling shooting form -- every shooter's last N field-goal attempts (`fga`, metric "
        "`fg_pct`) and last N three-point attempts (`fg3a`, metric `fg3_pct`), N = 50 and 200, "
        "computed by `sportsdataverse.analytics.rolling_windows` from the committed `wnba_stats_shots`. "
        "One row per (season, player, window_unit, window_n) for every player with an attempt "
        "that season. Windows count ATTEMPTS, not games, and cross season boundaries: `cur` is "
        "the make rate over the last `n` attempts through the season (`n < window_n` only for a "
        "short career, `qualified = false`); `prev` is the window before it, `season_start` the "
        "window entering the season and `career_baseline` every attempt before `cur`'s window -- "
        "each null rather than partial when there is not a full window of history. "
        "`delta_prev_rank` is 1 for the biggest riser among qualified rows with a `prev`. "
        "Attempts are regular-season and playoff shots only (`season_type_id` 2 and 4, read off "
        "the game id's type digit), ordered by game date, period and clock. Ids are "
        'stats.wnba.com ids as text with `id_source = "wnba_stats"`; `entity_name` is the family '
        "name the shots carry. Span 1997-present, the shots' own span (seasons are calendar "
        "years)."
    ),
    "wnba_stats_metric_curves": (
        "FG% by shot distance -- league, team and player curves per season, computed by "
        "`sportsdataverse.analytics.metric_curves` from the committed `wnba_stats_shots`. One row per "
        "(season, entity, bucket): 1-ft bins from 0 to 35 ft, then 35-50 and 50-95 ft "
        "(`x_lo` inclusive, `x_hi` exclusive), each carrying `attempts`, `successes` (makes) "
        "and `rate = successes / attempts`; an empty bucket is absent, never a zero row. "
        "Attempts are regular-season and playoff shots only (`season_type_id` 2 and 4, read "
        "off the game id's type digit -- the committed WNBA shots carry no other game type). "
        'Ids are stats.wnba.com ids as text with `id_source = "wnba_stats"`: `entity_id` is '
        "the `team_id` / `person_id` (null on the league row), `team_id` on a player row is "
        "the team of most of that player's attempts. `down` and `epa_per_att` are null on "
        "every row (the cross-league contract's football-only columns). Span 1997-present, "
        "the shots' own span (seasons are calendar years)."
    ),
}

_ITG = (
    "From stats.wnba.com `{ep}` (LeagueID 10), {page}. "
    "{grain} `season_type` is `regular-season` or `playoffs`. The endpoint filters to "
    "qualified players server-side and no parameter lifts it (the 2025 regular-season rows "
    "bottom out at {cut}), so a player missing here was below the "
    "bar, not untracked. Ids are stats.wnba.com ids "
    "(`player_id` / `team_id` Int64). Span 2025-present; earlier seasons answer HTTP 500. "
    "Columns and slugs match hoopR-nba-stats-data's `nba_stats_{tag}`."
)
RELEASE_NOTES["wnba_stats_shot_quality"] = _ITG.format(
    ep="shotqualityleaders",
    page="the WNBA twin of nba.com's Inside the Game shot difficulty page",
    grain="One row per qualified shooter per season type: average shot quality (all, made, "
    "missed; 2PT and 3PT), FG% above expected, defender distance, hand height and pressure, "
    "with the league rank of each.",
    cut="FGA 207; the playoff bar is lower",
    tag="shot_quality",
)
RELEASE_NOTES["wnba_stats_gravity"] = _ITG.format(
    ep="gravityleaders",
    page="the WNBA twin of nba.com's Inside the Game gravity page",
    grain="One row per qualified player per season type: gravity score overall and on/off "
    "ball x perimeter/interior (frames, score and average score); `minutes` and the box "
    "columns (`pts`, `reb`, `ast`, ...) are per-game averages.",
    cut="GP 28 and 19.1 MPG; playoff rows go down to GP 2",
    tag="gravity",
)

RELEASE_NOTES["wnba_stats_referee_assignments"] = (
    "Referee crews from official.nba.com's daily assignments: one row per official per game, for "
    "regular season and playoffs (`season_type_id`). `crew_position` is the league's order; it does "
    "not name the roles, but the first is the crew chief by custom, and a fourth is the alternate. A "
    "postponed game appears once, on the day it was played, and a game that was called off does not "
    "appear. The crew is the one announced that morning, so a late change can differ from "
    "`wnba_stats_officials`, which has the officials of the box score. Match officials between the two "
    "by `official_id` first and then by name: in 2018 a dozen or so carry another id there, and in 2022 "
    "two do. The league's files for 2018-05-18 to 2018-05-21 (8 games) and 2021-07-04 (2 games) list no "
    "crew, so those games are missing. Columns match hoopR-nba-stats-data's "
    "`nba_stats_referee_assignments`. Span 2018-05-22 to present (seasons are calendar years)."
)
RELEASE_NOTES["wnba_stats_injury_report"] = (
    "The WNBA's official injury report -- every version whose listings changed, one row per listing. "
    "The league re-publishes the report every 15 minutes, so a player appears once per kept version "
    "she is listed in, and `report_datetime` (US/Eastern, naive) tells the versions apart. "
    "`current_status` is the printed status; a team that had not filed by a version is one row with a "
    'null `report_player_name` and `reason` "NOT YET SUBMITTED". `game_id` and `team_id` are joined '
    "from the schedule (`game_id` is null for a game not played on its printed date); `person_id` is "
    "matched by name on the team from the season's player boxscores, then its rosters "
    "(`match_method` exact / family / league / roster, null when unmatched). `category` and "
    "`previous_status` are always null: the WNBA does not print them, and they stay so the columns "
    "match hoopR-nba-stats-data's `nba_stats_injury_report`. Span 2026-05-07 (the archive's first "
    "report) to present; seasons are calendar years."
)

BY_KEY: dict[str, Dataset] = {d.key: d for d in DATASETS}

#: Every release tag this repo publishes to.
RELEASE_TAGS: tuple[str, ...] = tuple(dict.fromkeys(d.release_tag for d in DATASETS))
