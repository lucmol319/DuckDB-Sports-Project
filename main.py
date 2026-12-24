import csv
import urllib.request
import duckdb
from constants import (
    DATA_DIR, DB_PATH, EARLIEST_ALLOWED_SEASON, CURRENT_SEASON, LEAGUES,
    season_format_for,
)
from home_advantage import (
    build_season_summary, report_home_advantage
)
from bookmaker_odds import (
    build_match_probabilities, build_forecast_scores,
    build_calibration, report_forecast_scores
)
from shot_performance import (
    build_team_tables, report_shot_performance
)
from overall_stats import (
    build_team_stats, report_team_stats
)

def season_label(start):
    """Handles season labels and codes for football-data.co.uk URLs."""
    return f"{start}-{str(start + 1)[-2:]}"

def season_code(start):
    """Conversion between season start year and football-data.co.uk season code"""
    return f"{str(start)[-2:]}{str(start + 1)[-2:]}"

def download_season(start, league, refresh=False):
    """Download one season's CSV. Skips files that already exist unless refresh=True."""
    # Construct the destination file path for the season CSV.
    # Could split this into a more generic function if needed for other leagues.
    label = season_label(start)
    dest = DATA_DIR / f"{league['file_prefix']} {label} Season.csv"

    if dest.exists() and not refresh:
        return False
    url = (
        f"https://www.football-data.co.uk/mmz4281/"
        f"{season_code(start)}/{league['data_code']}.csv"
    )

    try:
        urllib.request.urlretrieve(url, dest)
    except OSError as err:  # covers network errors and HTTP errors
        print(f"Could not download {label}: {err}")
        return False
    return True

def download_all(league, first_season=EARLIEST_ALLOWED_SEASON):
    """Loading and processing the data into DuckDB."""

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    downloaded = 0

    for start in range(first_season, CURRENT_SEASON + 1):
        # Finished seasons never change, so only the current one is refreshed.
        if download_season(
            start, league, refresh=(start == CURRENT_SEASON)
        ):
            downloaded += 1
    print(f"Downloaded or refreshed {downloaded} season file(s).")

def load_raw(con, league):
    """Load league CSVs, tolerating only extra trailing blank fields."""

    # Define the required and optional columns for the CSV files.
    required_columns = (
        "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"
    )
    optional_columns = ("HS", "AS", "B365H", "B365D", "B365A")
    data_columns = required_columns + optional_columns

    # Locate all CSV files for the league in the data directory.
    files = sorted(DATA_DIR.glob(f"{league['file_prefix']} * Season.csv"))
    if not files:
        raise FileNotFoundError(
            f"No {league['name']} season CSV files found in {DATA_DIR}."
        )

    # Create the raw_matches table with the defined column structure.
    column_definitions = ", ".join(
        f'"{column}" VARCHAR' for column in data_columns
    )
    con.sql(f"""
        CREATE OR REPLACE TABLE raw_matches (
            {column_definitions},
            filename VARCHAR
        )
    """)
    placeholders = ", ".join("?" for _ in range(len(data_columns) + 1))
    insert_sql = f"INSERT INTO raw_matches VALUES ({placeholders})"
    loaded = 0

    # Iterate over each CSV file for the league, validate its structure, and load it into the raw_matches table.
    for path in files:
        padded_rows = 0
        with path.open(encoding="latin-1", newline="") as source:
            reader = csv.DictReader(source)
            if reader.fieldnames is None:
                raise ValueError(f"{path.name} has no CSV header.")
            missing = sorted(set(required_columns) - set(reader.fieldnames))
            if missing:
                raise ValueError(
                    f"{path.name} is missing required columns: {', '.join(missing)}"
                )
            missing_optional = sorted(set(optional_columns) - set(reader.fieldnames))
            if missing_optional:
                print(
                    f"DATA CHECK NOTE: {path.name} is missing optional columns: "
                    f"{', '.join(missing_optional)}."
                )

            batch = []
            for row in reader:
                extra_fields = row.pop(None, [])
                if extra_fields:
                    if any(value.strip() for value in extra_fields):
                        raise ValueError(
                            f"{path.name}, row {reader.line_num} has non-blank "
                            "fields beyond its CSV header."
                        )
                    padded_rows += 1
                values = tuple(
                    (row.get(column) or "").strip() or None
                    for column in data_columns
                )
                batch.append(values + (str(path),))
                if len(batch) == 1000:
                    con.executemany(insert_sql, batch)
                    loaded += len(batch)
                    batch.clear()

            if batch:
                con.executemany(insert_sql, batch)
                loaded += len(batch)
        if padded_rows:
            print(
                f"DATA CHECK NOTE: ignored extra blank fields in {padded_rows} "
                f"rows of {path.name}."
            )

    print(f"Loaded {loaded} raw {league['name']} rows.")

def build_matches(con, first_season, league):
    """Clean the raw table: proper types, consistent dates, a season column."""

    con.sql(f"""
        CREATE OR REPLACE TABLE matches AS
        SELECT
            '{league["name"]}' AS league,
            regexp_extract(filename, '([0-9]{{4}}-[0-9]{{2}}) Season', 1) AS season,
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
          AND regexp_matches(
              filename,
              '{league["file_prefix"]} [0-9]{{4}}-[0-9]{{2}} Season[.]csv$'
          )
          AND TRY_CAST(
              SUBSTR(regexp_extract(filename, '([0-9]{{4}})-[0-9]{{2}} Season', 1), 1, 4)
              AS INTEGER
          ) >= {first_season}
    """)

    clean = con.sql("SELECT COUNT(*) FROM matches").fetchone()[0]
    print(
        f"Loaded {clean} {league['name']} matches "
        f"from {season_label(first_season)} onward."
    )

def check_season_sizes(con, first_season, league):
    """Data quality check: every full season should have its expected matches.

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
    notes = []
    for start in range(first_season, CURRENT_SEASON + 1):
        label = season_label(start)
        if label == in_progress:
            continue
        found = counts.get(label, 0)
        partial = league["known_partial_seasons"].get(start)
        if partial:
            expected = partial["played_matches"]
            if found == expected:
                notes.append(
                    f"{label}: known shortened season ({found} matches; "
                    f"{partial['reason']})."
                )
            else:
                problems.append(
                    f"{label}: expected {expected} matches for the known "
                    f"shortened season, found {found}"
                )
            continue
        if found == 0:
            problems.append(f"{label}: no matches loaded (is the file missing?)")
        else:
            expected = season_format_for(league, start)["matches_per_season"]
            if found != expected:
                problems.append(
                    f"{label}: expected {expected} matches, found {found}"
                )

    if notes:
        print("DATA CHECK NOTES:")
        for note in notes:
            print(f"  - {note}")
    if problems:
        print("DATA CHECK WARNINGS:")
        for problem in problems:
            print(f"  - {problem}")
    else:
        print(
            f"Data check passed: every full {league['name']} season has "
            "its expected number of matches."
        )
    return problems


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

def chart_results(question, league):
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
            plot_home_win_rate(rows, league["name"])
        else:
            print("No complete seasons available to chart.")
    elif question == "2":
        rows = load_calibration()
        if rows:
            plot_calibration(rows, league["name"])
        else:
            print("No calibration data available to chart.")      
    elif question == "3":
        team_gaps = load_team_gaps()
        if team_gaps:
            plot_team_gaps(team_gaps, league_name=league["name"])
        else:
            print("No team-season data available to chart.")
        persistence = load_persistence()
        if len(persistence) >= 3:
            plot_persistence(persistence, league["name"])
        else:
            print("Not enough season pairs available to chart persistence.")
    else:
        print(f"Unknown analysis question: {question}")

def run_analysis(question, first_season, make_chart, league):
    """Prepare data and run one of the three analyses."""
    download_all(league, first_season)
    con = duckdb.connect(str(DB_PATH))  # saves your work to a file
    try:
        load_raw(con, league)
        build_matches(con, first_season, league)
        check_season_sizes(con, first_season, league)

        if question == "1":
            build_season_summary(con, league)
            report_home_advantage(con)
            print("Home advantage reported")
        elif question == "2":
            build_match_probabilities(con)
            build_forecast_scores(con)
            build_calibration(con)
            report_forecast_scores(con)
            print("Forecast scores reported")
        elif question == "3":
            build_team_tables(con, league)
            report_shot_performance(con)
            print("Shot performance reported")
        else:
            build_team_stats(con, league)
            report_team_stats(con)
            # print(f"Unknown analysis question: {question}")
    finally:
        con.close()

    if make_chart:
        chart_results(question, league)

def main():
    while True:
        print("\nChoose a league:")
        for option, league in LEAGUES.items():
            print(f"{option}. {league['name']}")
        print(f"{len(LEAGUES) + 1}. Exit")
        league_choice = prompt_choice(
            "Enter a league number or exit: ",
            (*LEAGUES.keys(), str(len(LEAGUES) + 1))
        )
        if league_choice == str(len(LEAGUES) + 1):
            print("Goodbye.")
            return
        league = LEAGUES[league_choice]

        while True:
            print(f"\n{league['name']} - choose an analysis:")
            print("1. Is home advantage changing?")
            print("2. How good are bookmaker odds as predictions?")
            print("3. Do some teams beat their shot numbers?")
            print("4. Choose another league")
            print("5. Exit")
            question = prompt_choice(
                "Enter 1, 2, 3, 4, or 5: ", ("1", "2", "3", "4", "5")
            )
            if question == "4":
                break
            if question == "5":
                print("Goodbye.")
                return

            first_season = select_start_season()
            make_chart = prompt_choice(
                "Chart the results? (y/n): ", ("y", "n")
            ) == "y"
            run_analysis(question, first_season, make_chart, league)

if __name__ == "__main__":
    main()