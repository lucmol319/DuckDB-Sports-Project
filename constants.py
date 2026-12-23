from pathlib import Path

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = BASE_DIR / "football.duckdb"

EARLIEST_ALLOWED_SEASON = 2003 # A season is identified by the year it starts: 2003 means 2003-04.
CURRENT_SEASON = 2026  # still in progress, so it is re-downloaded every run
# When 2026-27 finishes, change CURRENT_SEASON to 2027. The old season will
# then be checked against its league's expected match count.

SEASONS = range(EARLIEST_ALLOWED_SEASON, CURRENT_SEASON + 1)

def season_format_for(league, season_start):
    """Return the league schedule that applies from this season onward."""
    season_format = {
        "matches_per_season": league["matches_per_season"],
        "matches_per_team": league["matches_per_team"],
    }
    for start, changes in sorted(league.get("season_formats", {}).items()):
        if start > season_start:
            break
        season_format.update(changes)
    return season_format

def season_format_case_sql(league, field, season_column="season"):
    """Build a SQL CASE expression for a season-dependent schedule value."""
    cases = []
    for start in sorted(league.get("season_formats", {}), reverse=True):
        value = season_format_for(league, start)[field]
        cases.append(
            f"WHEN CAST(SUBSTR({season_column}, 1, 4) AS INTEGER) "
            f">= {start} THEN {value}"
        )
    if not cases:
        return str(league[field])
    return f"CASE {' '.join(cases)} ELSE {league[field]} END"

LEAGUES = {
    "1": {
        "name": "English Premier League",
        "file_prefix": "EPL",
        "data_code": "E0",
        "matches_per_season": 380,  # 20 teams x 19 opponents
        "matches_per_team": 38,  # each team plays everyone twice
        "known_partial_seasons": {},
    },
    "2": {
        "name": "Scottish Premiership",
        "file_prefix": "SC0",
        "data_code": "SC0",
        "matches_per_season": 228,  # 12 teams x (38 matches / 2)
        "matches_per_team": 38,  # each team plays everyone twice
        "known_partial_seasons": {
            # The 2019-20 season was curtailed during the COVID-19 pandemic.
            2019: {
                "played_matches": 179,
                "reason": "curtailed during the COVID-19 pandemic",
            },
        },
    },
    "3": {
        "name": "German Bundesliga",
        "file_prefix": "GB1",
        "data_code": "D1",
        "matches_per_season": 306,
        "matches_per_team": 34,
        "known_partial_seasons": {},
    },
    "4": {
        "name": "Italian Serie A",
        "file_prefix": "I1",
        "data_code": "I1",
        "matches_per_season": 380,
        "matches_per_team": 38,
        "known_partial_seasons": {},
    },
    "5": {
        "name": "La Liga de Espana",
        "file_prefix": "SP1",
        "data_code": "SP1",
        "matches_per_season": 380,
        "matches_per_team": 38,
        "known_partial_seasons": {},
    },
    "6": {
        "name": "French Ligue 1",
        "file_prefix": "FL1",
        "data_code": "F1",
        "matches_per_season": 380,
        "matches_per_team": 38,
        "season_formats": {
            # Ligue 1 went from 20 teams to 18 starting in 2023-24.
            2023: {"matches_per_season": 306, "matches_per_team": 34},
        },
        "known_partial_seasons": {
            # The 2019-20 season was curtailed during the COVID-19 pandemic.
            2019: {
                "played_matches": 279,
                "reason": "curtailed during the COVID-19 pandemic",
            },
        },
    },
    "7": {
        "name": "Dutch Eredivisie",
        "file_prefix": "N1",
        "data_code": "N1",
        "matches_per_season": 306,
        "matches_per_team": 34,
        "known_partial_seasons": {
            # The 2019-20 season was curtailed during the COVID-19 pandemic.
            2019: {
                "played_matches": 232,
                "reason": "curtailed during the COVID-19 pandemic",
            },
        },
    },
}