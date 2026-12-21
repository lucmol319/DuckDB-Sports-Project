"""Home advantage analysis for sports data.
Builds season summaries and reports home advantage statistics.
"""

from constants import season_format_case_sql

def season_label2(start):
    """Handles season labels and codes for football-data.co.uk URLs."""
    return f"{start}-{str(start + 1)[-2:]}"


def build_season_summary(con, league):
    """
    One row per season: the table that charts.py reads.
    Stores goals and result rates, marking full seasons based on the selected
    league's match count. Known shortened seasons are not marked complete.
    """

    incomplete_labels = [
        season_label2(start) for start in league["known_partial_seasons"] # season_label2?
    ]
    excluded = ""
    if incomplete_labels:
        labels = ", ".join(f"'{label}'" for label in incomplete_labels)
        excluded = f" AND season NOT IN ({labels})"

    con.sql(f"""
        CREATE OR REPLACE TABLE season_summary AS
        SELECT
            season,
            COUNT(*) AS matches,
            COUNT(*) = ({season_format_case_sql(league, 'matches_per_season')})
                {excluded} AS is_complete,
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