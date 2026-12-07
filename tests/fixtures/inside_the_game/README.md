# Inside the Game fixtures

Real stats.wnba.com answers for `tests/test_inside_the_game.py`, fetched 2026-12-07
(`LeagueID=10`, `Season=2025`, `SeasonType=Regular Season` / `Playoffs`). They sit where
the raw store files them: the shared engine's season sweep
(`sportsdataverse.scrape.stats`) writes `{endpoint}/{season}/{season_type slug}.json`.

- `shotqualityleaders`: whole payloads (61 regular-season / 39 playoff rows).
- `gravityleaders`: whole payloads (62 / 45 rows).

`Season=2024` answers HTTP 500 for both endpoints (checked 2026-12-07), hence
`first_season=2025`. No capture of these endpoints exists in `wehoop-wnba-stats-raw`
yet; when one lands, the stages read it unchanged.
