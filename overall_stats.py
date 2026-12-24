"""
Analysis for overall stats across seasons (ex: total Arsenal points obtained since 2021-22 season)
Builds season summaries and reports overall stats across seasons.
"""

# Function to calculate total points by every team that was in the league (ex: Bundesliga)
def build_team_stats(con, league):
    con.sql(f"""
        CREATE OR REPLACE TABLE team_stats AS
        SELECT team,
               SUM(points) AS total_points,
               SUM(goals_for) AS total_goals_for,
               SUM(goals_against) AS total_goals_against,
               SUM(shots_for) AS total_shots_for,
               SUM(shots_against) AS total_shots_against
        FROM team_matches
        GROUP BY team
    """)

# Function to report overall team stats across seasons
def report_team_stats(con):
    print("Overall stats across seasons:")
    con.sql("""
        SELECT team,
               total_points,
               total_goals_for,
               total_goals_against,
               total_shots_for,
               total_shots_against
        FROM team_stats
        ORDER BY total_points DESC
    """)