import urllib.request
import duckdb
from constants import (
    DATA_DIR, DB_PATH, EARLIEST_ALLOWED_SEASON, CURRENT_SEASON, MATCHES_PER_SEASON
)
from bookmaker_odds import (
    build_match_probabilities, build_forecast_scores,
    build_calibration, report_forecast_scores
)
from shot_performance import (
    build_team_tables, report_shot_performance
)

def season_label(start):
    """Handles season labels and codes for football-data.co.uk URLs."""
    return f"{start}-{str(start + 1)[-2:]}"

# 
def season_code(start):
    """Conversion between season start year and football-data.co.uk season code"""
    return f"{str(start)[-2:]}{str(start + 1)[-2:]}"

def download_season(start, refresh=False):
    """Download one season's CSV. Skips files that already exist unless refresh=True."""
    label = season_label(start)
    dest = DATA_DIR / f"EPL {label} Season.csv"

    if dest.exists() and not refresh:
        return False
    url = f"https://www.football-data.co.uk/mmz4281/{season_code(start)}/E0.csv"

    try:
        urllib.request.urlretrieve(url, dest)
    except OSError as err:  # covers network errors and HTTP errors
        print(f"Could not download {label}: {err}")
        return False
    return True

def download_all(first_season=EARLIEST_ALLOWED_SEASON):
    """Loading and processing the data into DuckDB."""

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    downloaded = 0

    for start in range(first_season, CURRENT_SEASON + 1):
        # Finished seasons never change, so only the current one is refreshed.
        if download_season(start, refresh=(start == CURRENT_SEASON)):
            downloaded += 1
    print(f"Downloaded or refreshed {downloaded} season file(s).")

def load_raw(con):
    """Load every CSV into one table, all columns as text."""

    pattern = (DATA_DIR / "*.csv").as_posix()
    con.sql(f"""
        CREATE OR REPLACE TABLE raw_matches AS
        SELECT *
        FROM read_csv(
            '{pattern}',
            union_by_name = true,
            filename = true,
            all_varchar = true
        )
    """)

def build_matches(con, first_season):
    """Clean the raw table: proper types, consistent dates, a season column."""

    con.sql(f"""
        CREATE OR REPLACE TABLE matches AS
        SELECT
            regexp_extract(filename, 'EPL (\\d{{4}}-\\d{{2}}) Season', 1) AS season,
            COALESCE(
                try_strptime(Date, '%d/%m/%Y'),
                try_strptime(Date, '%d/%m/%y')
            )::DATE AS match_date,
            HomeTeam AS home_team,
            AwayTeam AS away_team,
            TRY_CAST(FTHG AS INTEGER) AS home_goals,
            TRY_CAST(FTAG AS INTEGER) AS away_goals,
            FTR AS result,
            TRY_CAST(HS AS INTEGER) AS home_shots,
            TRY_CAST("AS" AS INTEGER) AS away_shots,
            TRY_CAST(B365H AS DOUBLE) AS odds_home,
            TRY_CAST(B365D AS DOUBLE) AS odds_draw,
            TRY_CAST(B365A AS DOUBLE) AS odds_away
        FROM raw_matches
        WHERE HomeTeam IS NOT NULL
          AND TRY_CAST(
              SUBSTR(regexp_extract(filename, 'EPL (\\d{{4}})-\\d{{2}} Season', 1), 1, 4)
              AS INTEGER
          ) >= {first_season}
    """)

    clean = con.sql("SELECT COUNT(*) FROM matches").fetchone()[0]
    print(f"Loaded {clean} matches from {season_label(first_season)} onward.")

def check_season_sizes(con, first_season):
    """Data quality check: every finished season should have exactly 380 matches.

    Warns (but does not stop the pipeline) if a season has the wrong number of
    matches, or if a season's file is missing entirely. The season still in
    progress is skipped.
    """
    in_progress = season_label(CURRENT_SEASON)
    counts = dict(con.sql("""
        SELECT season, COUNT(*) AS matches
        FROM matches
        GROUP BY season
    """).fetchall())

    problems = []
    for start in range(first_season, CURRENT_SEASON + 1):
        label = season_label(start)
        if label == in_progress:
            continue
        found = counts.get(label, 0)
        if found == 0:
            problems.append(f"{label}: no matches loaded (is the file missing?)")
        elif found != MATCHES_PER_SEASON:
            problems.append(
                f"{label}: expected {MATCHES_PER_SEASON} matches, found {found}"
            )

    if problems:
        print("DATA CHECK WARNINGS:")
        for problem in problems:
            print(f"  - {problem}")
    else:
        print(f"Data check passed: every finished season has {MATCHES_PER_SEASON} matches.")
    return problems

def build_season_summary(con):
    """
    One row per season: the table that charts.py reads.
    Builds a season_summary table with one row per season: goals, win, draw, and away-win rates, and an is_complete flag (true when a season has 380 matches).
    That keeps the 2026-27 season, which has only 50 matches so far, out of the trend automatically.
    """

    # The f in the SQL string allows us to inject the MATCHES_PER_SEASON constant directly into the query.
    con.sql(f"""
        CREATE OR REPLACE TABLE season_summary AS
        SELECT
            season,
            COUNT(*) AS matches,
            COUNT(*) = {MATCHES_PER_SEASON} AS is_complete,
            AVG(home_goals) AS avg_home_goals,
            AVG(away_goals) AS avg_away_goals,
            AVG(home_goals - away_goals) AS home_goal_edge,
            AVG(CASE WHEN result = 'H' THEN 1.0 ELSE 0 END) AS home_win_rate,
            AVG(CASE WHEN result = 'D' THEN 1.0 ELSE 0 END) AS draw_rate,
            AVG(CASE WHEN result = 'A' THEN 1.0 ELSE 0 END) AS away_win_rate
        FROM matches
        GROUP BY season
        ORDER BY season
    """)

def report_home_advantage(con):
    """Reporting functions for analyzing the cleaned data."""
    con.sql("""
        SELECT
            season,
            matches,
            ROUND(avg_home_goals, 2) AS avg_home_goals,
            ROUND(avg_away_goals, 2) AS avg_away_goals,
            ROUND(home_goal_edge, 2) AS home_goal_edge,
            ROUND(home_win_rate, 3) AS home_win_rate
        FROM season_summary
        ORDER BY season
    """).show(max_width=200)

def prompt_choice(prompt, choices):
    """Keep prompting until the user enters one of the allowed choices."""
    while True:
        choice = input(prompt).strip().lower()
        if choice in choices:
            return choice
        print(f"Please choose one of: {', '.join(choices)}.")

def select_start_season():
    """Ask for the first season to include, using its starting year."""
    while True:
        value = input(
            f"Start with which season? Enter a year from "
            f"{EARLIEST_ALLOWED_SEASON} to {CURRENT_SEASON}: "
        ).strip()
        try:
            start = int(value)
        except ValueError:
            print("Please enter a season start year.")
            continue
        if EARLIEST_ALLOWED_SEASON <= start <= CURRENT_SEASON:
            print(f"Starting with {season_label(start)} ({start}-{start+1}).") # ex: "Starting with 2022-23 (2022-2023)"
            return start
        print(f"Choose a year from {EARLIEST_ALLOWED_SEASON} to {CURRENT_SEASON}.")

def chart_results(question):
    """Create charts for the selected analysis when its data is available."""
    from charts import (
        load_complete_seasons, plot_home_win_rate,
        load_calibration, plot_calibration,
        load_team_gaps, plot_team_gaps,
        load_persistence, plot_persistence
    )

    if question == "1":
        rows = load_complete_seasons()
        if rows:
            plot_home_win_rate(rows)
        else:
            print("No complete seasons available to chart.")
    elif question == "2":
        rows = load_calibration()
        if rows:
            plot_calibration(rows)
        else:
            print("No calibration data available to chart.")
            
    elif question == "3":
        team_gaps = load_team_gaps()
        if team_gaps:
            plot_team_gaps(team_gaps)
        else:
            print("No team-season data available to chart.")
        persistence = load_persistence()
        if len(persistence) >= 3:
            plot_persistence(persistence)
        else:
            print("Not enough season pairs available to chart persistence.")

def run_analysis(question, first_season, make_chart):
    """Prepare data and run one of the three analyses."""
    download_all(first_season)
    con = duckdb.connect(str(DB_PATH))  # saves your work to a file
    try:
        load_raw(con)
        build_matches(con, first_season)
        check_season_sizes(con, first_season)

        if question == "1":
            build_season_summary(con)
            report_home_advantage(con)
        elif question == "2":
            build_match_probabilities(con)
            build_forecast_scores(con)
            build_calibration(con)
            report_forecast_scores(con)
        else:
            build_team_tables(con)
            report_shot_performance(con)
    finally:
        con.close()

    if make_chart:
        chart_results(question)

def main():
    while True:
        print("\nChoose an analysis:")
        print("1. Is home advantage changing?")
        print("2. How good are bookmaker odds as predictions?")
        print("3. Do some teams beat their shot numbers?")
        print("4. Exit")
        question = prompt_choice("Enter 1, 2, 3, or 4: ", ("1", "2", "3", "4"))
        if question == "4":
            print("Goodbye.")
            return

        first_season = select_start_season()
        make_chart = prompt_choice(
            "Chart the results? (y/n): ", ("y", "n")
        ) == "y"
        run_analysis(question, first_season, make_chart)

if __name__ == "__main__":
    main()