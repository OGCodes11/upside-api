"""Which players are kept private: programs listed in data/excluded_teams.txt (never committed).

Used by the public snapshot build (scripts/build_public_db.py) and by the private availability endpoint.
Lives in app/ because the API image copies app/ and scoring/, not scripts/.
"""
import os
import re
import sqlite3
from pathlib import Path

EXCLUSIONS_PATH = Path("data/excluded_teams.txt")


def exclusions_path() -> Path:
    return Path(os.environ.get("UPSIDE_EXCLUSIONS_PATH", EXCLUSIONS_PATH))


def read_excluded_teams(path: Path) -> set[str]:
    """One program per line, as named in the college data and draft records. Blank lines and # comments skipped."""
    lines = (line.split("#", 1)[0].strip() for line in path.read_text().splitlines())
    return {line for line in lines if line}


def placeholders(values) -> str:
    return ", ".join("?" * len(values))


def excluded_prospect_ids(source: sqlite3.Connection, teams: set[str]) -> set[int]:
    """Prospects drafted from an excluded program, or with any season there in the college data."""
    if not teams:
        return set()
    t = tuple(teams)
    rows = source.execute(
        f"""SELECT id FROM prospects
            WHERE school IN ({placeholders(t)})
               OR cbbd_athlete_id IN (SELECT athlete_id FROM college_player_seasons
                                      WHERE team IN ({placeholders(t)}))""", t + t).fetchall()
    return {r[0] for r in rows}


def normalize_name(name: str) -> str:
    """'Jr.', punctuation and case don't count: 'A.J. Smith Jr.' -> 'aj smith'."""
    words = re.sub(r"[^a-z ]", "", name.lower().replace("-", " ")).split()
    return " ".join(w for w in words if w not in {"jr", "sr", "ii", "iii", "iv"})


def excluded_names(source: sqlite3.Connection, teams: set[str]) -> set[str]:
    """Normalized names of college players from an excluded program. Catches people with no college link.
    It errs toward leaving someone out: anyone who shares such a player's full name is excluded too."""
    if not teams:
        return set()
    return {normalize_name(r[0]) for r in source.execute(
        f"SELECT DISTINCT name FROM college_player_seasons WHERE team IN ({placeholders(teams)})", tuple(teams))}
