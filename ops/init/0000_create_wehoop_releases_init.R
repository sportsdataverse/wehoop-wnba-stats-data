# Create the GitHub releases on sportsdataverse/sportsdataverse-data that
# the wnba_stats_*.R parsers upload artifacts to via piggyback::pb_upload.
# Each release is created with an empty body; assets land later during the
# daily/weekly parser runs.
#
# Source-specific: this repo (wehoop-wnba-stats-data) owns the wnba_stats_*
# tags. The sister init scripts in wehoop-wnba-data and wehoop-wbb-data own
# their own source's tags.
#
# Idempotent: a release that already exists is skipped, not re-created.
# Re-run this any time a new wnba_stats_*.R script lands.

create_release <- function(tag, body) {
  tryCatch(
    piggyback::pb_release_create(
      repo = "sportsdataverse/sportsdataverse-data",
      tag  = tag,
      name = tag,
      body = body,
      .token = Sys.getenv("GITHUB_PAT")
    ),
    error = function(e) {
      # piggyback can wrap "already exists" across a newline depending on tag
      # length / cli width; collapse whitespace before matching so we don't
      # miss the line-broken variant.
      msg <- gsub("\\s+", " ", conditionMessage(e))
      if (grepl("already exists|already_exists|Validation Failed", msg, ignore.case = TRUE)) {
        message("Skipping (already exists): ", tag)
      } else {
        stop(e)
      }
    }
  )
}

#--- WNBA Stats (stats.wnba.com) ---------------------------------------------

# Original 4 (pre-Phase 1; pre-existing on sportsdataverse-data)
create_release("wnba_stats_schedules",        "WNBA Schedules Data (from stats.wnba.com)")
create_release("wnba_stats_team_boxscores",   "WNBA Team Boxscores Data (from stats.wnba.com)")
create_release("wnba_stats_player_boxscores", "WNBA Player Boxscores Data (from stats.wnba.com)")
create_release("wnba_stats_pbp",              "WNBA Play-by-Play Data (from stats.wnba.com)")

# Phase 1-6 additions (per-season + per-game + annual draft + coaches/lineups
# unique to the Stats API surface).
create_release("wnba_stats_rosters",             "WNBA Team Rosters Data (from stats.wnba.com)")
create_release("wnba_stats_player_season_stats", "WNBA Player Season Stats Data (from stats.wnba.com)")
create_release("wnba_stats_lineups",             "WNBA Lineups Data (from stats.wnba.com)")
create_release("wnba_stats_team_season_stats",   "WNBA Team Season Stats Data (from stats.wnba.com)")
create_release("wnba_stats_standings",           "WNBA Standings Data (from stats.wnba.com)")
create_release("wnba_stats_draft",               "WNBA Draft Data (from stats.wnba.com)")
create_release("wnba_stats_shots",               "WNBA Shots Data (from stats.wnba.com)")
create_release("wnba_stats_game_rosters",        "WNBA Game Rosters Data (from stats.wnba.com)")
create_release("wnba_stats_officials",           "WNBA Officials Data (from stats.wnba.com)")
create_release("wnba_stats_coaches",             "WNBA Coaches Data (from stats.wnba.com)")
create_release("wnba_stats_player_game_logs",    "WNBA Player Game Logs Data (from stats.wnba.com)")
# Stage 16 (F3b-T3): derived from the committed shots by sdv-py's rolling_windows.
create_release("wnba_stats_rolling_windows",     "WNBA Rolling Shooting Windows Data (derived from wnba_stats_shots)")
# Stage 17 (F4-T4): derived from the committed shots by sdv-py's metric_curves.
# The build CLI's --publish also creates it (with datasets.RELEASE_NOTES as the
# body) on first upload; listed here so the inventory stays complete.
create_release("wnba_stats_metric_curves",       "WNBA Metric Curves Data (FG% by shot distance, derived from wnba_stats_shots)")
# Stage 20: derived from the committed v3 possessions + schedules by sdv-py's nba_team_strength.
create_release("wnba_stats_team_strength",       "WNBA Team Strength Data (derived from wnba_stats_possessions + wnba_stats_schedules)")
# Stages 18-19: Inside the Game (stats.wnba.com shotqualityleaders / gravityleaders).
create_release("wnba_stats_shot_quality",       "WNBA Shot Quality Leaders Data (from stats.wnba.com)")
create_release("wnba_stats_gravity",            "WNBA Gravity Leaders Data (from stats.wnba.com)")
# Stages 21-22: the league office's referee assignments and injury report PDFs.
create_release("wnba_stats_referee_assignments", "WNBA Referee Assignments Data (from official.nba.com)")
create_release("wnba_stats_injury_report",      "WNBA Official Injury Report Data (from the league's PDFs)")

# Program V (D26d) cutover targets. `wnba_stats_game_lineups` is the PER-GAME
# lineups dataset and is deliberately NOT `wnba_stats_lineups` above, which
# carries the season-level leaguedashlineups dataset -- a different dataset,
# not an older version of this one.
create_release("wnba_stats_possessions",         "WNBA Possessions Data (from stats.wnba.com)")
create_release("wnba_stats_game_lineups",        "WNBA Per-Game Lineups Data (from stats.wnba.com)")

# matchups_cli (leagueseasonmatchups; playoffs derived from boxscorematchupsv3).
# Created 2026-11-21 with this body by `gh release create`, ahead of the first publish.
create_release("wnba_stats_matchups",            "WNBA Player Matchups Data (from stats.wnba.com leagueseasonmatchups; playoffs derived from boxscorematchupsv3)")
