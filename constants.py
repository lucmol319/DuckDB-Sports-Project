from pathlib import Path

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = BASE_DIR / "football.duckdb"

EARLIEST_ALLOWED_SEASON = 2003 # A season is identified by the year it starts: 2003 means 2003-04.
CURRENT_SEASON = 2026  # still in progress, so it is re-downloaded every run
# When 2026-27 finishes, change CURRENT_SEASON to 2027. The old season will
# then be checked against its league's expected match count.

SEASONS = range(EARLIEST_ALLOWED_SEASON, CURRENT_SEASON + 1)
MATCHES_PER_SEASON = 380  # 20 teams x 19 opponents
MATCHES_PER_TEAM = 38  # each team plays everyone twice

LEAGUES = {
    "1": {
        "name": "English Premier League",
        "file_prefix": "EPL",
        "data_code": "E0",
        "matches_per_season": MATCHES_PER_SEASON,
        "matches_per_team": MATCHES_PER_TEAM,
        "known_partial_seasons": {},
    },
    "2": {
        "name": "Scottish Premiership",
        "file_prefix": "SC0",
        "data_code": "SC0",
        "matches_per_season": 228,  # 12 teams x (38 matches / 2)
        "matches_per_team": MATCHES_PER_TEAM,
        "known_partial_seasons": {
            # The 2019-20 season was curtailed during the COVID-19 pandemic.
            2019: {
                "played_matches": 179,
                "reason": "curtailed during the COVID-19 pandemic",
            },
        },
    },
}