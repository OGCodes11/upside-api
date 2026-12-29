"""Build PSI inputs for a prospect from the database, following the rules pre-registered
on Nov 23, 2026 (docs/PHASE2_RESULT.md). A rule change needs a new dated, pre-registered method first, never a code edit alone.

version="v1" (the default) is PSI v1 exactly as published. version="v1.1" is PSI v2's Arm 1 (docs/PSI_V2_PREREG.md,
section 4): the same inputs plus the pre-registered fixes. So far: fix 2, AST%/STL%/BLK% from box scores
(scoring/box_rates.py), and fix 3, SF or PF for a bare "F" label (forward_position_v1_1).
"""

import sqlite3
from dataclasses import dataclass, field
from datetime import date

from scoring import position as position_est
from scoring.common import AdvancedStats, Position, StatLine

P5_CONFERENCES = {"ACC", "Big 12", "Big Ten", "Pac-12", "SEC"}
CLASS_AGE = 19.5
DRAFT_DAY = (6, 25)  # age is measured on June 25 of the draft year
LAST_BROKEN_DRTG_SEASON = 2013  # CBBD defensive ratings are unusable for this season and earlier
PLAUSIBLE_DRTG = (60, 150)
VERSIONS = ("v1", "v1.1")
CBBD_POSITION = {"G": "SG", "F": "SF", "C": "C", "PG": "PG", "SG": "SG", "SF": "SF", "PF": "PF"}


@dataclass
class ProspectInputs:
    prospect_id: int
    name: str
    draft_year: int
    draft_pick: int
    position: Position
    position_source: str  # combine or cbbd; v1.1 adds "+f_rule" when fix 3 set SF/PF for a bare "F"
    competition_level: str
    conference: str
    final_season: int
    team: str
    per40: StatLine
    advanced: AdvancedStats
    age: float
    age_source: str  # nba or none
    games_played_pct: float
    combine: dict | None  # height_in, weight_lb, wingspan_in, max_vert_in, lane_agility_s, sprint_s
    missing_box_flag: bool
    notes: list[str] = field(default_factory=list)


def position_from_label(label: str | None) -> Position | None:
    """First part of a combine or CBBD position: 'SG-SF' -> SG, 'G-F' -> SG, 'F-C' -> SF."""
    if not label:
        return None
    return CBBD_POSITION.get(label.split("-")[0].strip().upper())


def forward_position_v1_1(label: str | None, height_in: float | None, height_shoes_in: float | None,
                          weight_lb: float | None) -> tuple[Position, str] | None:
    """PSI v2 fix 3 (Arm 1 only): SF or PF for a bare "F" label, from position_est_v1 (height_weight_v1).
    SF/PF -> that; F-ambiguous -> barefoot height >= 79.25 in -> PF, else SF; no barefoot height -> SF.
    Returns (position, how), or None when the label isn't a bare "F"."""
    est = position_est.estimate_forward_position(label, height_in, height_shoes_in, weight_lb)
    if est.position_est is None:
        return None
    if est.position_est in ("SF", "PF"):
        return est.position_est, f"position_est_v1 {est.position_est_source}"
    if height_in is not None:
        return ("PF" if height_in >= position_est.BAREFOOT_CUTOFF else "SF"), "F-ambiguous, barefoot height"
    return "SF", "F-ambiguous, no barefoot height"


def competition_level(conference: str) -> str:
    return "NCAA_P5" if conference in P5_CONFERENCES else "NCAA_D1"


def age_on_draft_day(birth_date: str | None, draft_year: int) -> float | None:
    if not birth_date:
        return None
    born = date.fromisoformat(birth_date)
    return round((date(draft_year, *DRAFT_DAY) - born).days / 365.25, 2)


def _pct(made, attempted) -> float:
    return 100 * made / attempted if attempted else 0.0


def build_inputs(conn: sqlite3.Connection, prospect_id: int, version: str = "v1") -> ProspectInputs | None:
    """None when the prospect has no linked college season up to his draft year."""
    if version not in VERSIONS:
        raise ValueError(f"version must be one of {VERSIONS}, got {version!r}")
    p = conn.execute(
        "SELECT id, name, draft_year, draft_pick, cbbd_athlete_id, birth_date, missing_box_flag"
        " FROM prospects WHERE id = ?", (prospect_id,)).fetchone()
    if p is None or p["cbbd_athlete_id"] is None or p["draft_year"] is None:
        return None
    s = conn.execute(
        """SELECT * FROM college_player_seasons WHERE athlete_id = ? AND season <= ?
           ORDER BY season DESC, games DESC LIMIT 1""", (p["cbbd_athlete_id"], p["draft_year"])).fetchone()
    if s is None or not s["minutes"]:
        return None
    notes = []

    combine = conn.execute(
        """SELECT height_in, height_shoes_in, weight_lb, wingspan_in, max_vert_in, lane_agility_s, sprint_s,
                  c.combine_year,
                  pr.position AS combine_position
           FROM combine c JOIN prospects pr ON pr.id = c.prospect_id
           WHERE c.prospect_id = ? AND c.combine_year <= ? ORDER BY c.combine_year DESC LIMIT 1""",
        (prospect_id, p["draft_year"])).fetchone()
    position = position_from_label(combine["combine_position"]) if combine else None
    position_source, label = "combine", combine["combine_position"] if combine else None
    if position is None:
        position = position_from_label(s["position"]) or "SF"  # ATH, NA or blank -> SF
        position_source, label = "cbbd", s["position"]
    if version == "v1.1":
        fixed = forward_position_v1_1(label, combine["height_in"] if combine else None,
                                      combine["height_shoes_in"] if combine else None,
                                      combine["weight_lb"] if combine else None)
        if fixed is not None:
            position, how = fixed
            position_source += "+f_rule"
            notes.append(f'bare "F" label -> {position} ({how})')
    has_size = combine is not None and None not in (combine["height_in"], combine["weight_lb"], combine["wingspan_in"])

    per40_factor = 40 / s["minutes"]
    per40 = StatLine(
        games_played=s["games"], minutes=40,
        pts=s["points"] * per40_factor, reb=s["reb"] * per40_factor, ast=s["ast"] * per40_factor,
        stl=s["stl"] * per40_factor, blk=s["blk"] * per40_factor, tov=s["tov"] * per40_factor,
        fg_pct=_pct(s["fgm"], s["fga"]), three_pct=_pct(s["fg3m"], s["fg3a"]), ft_pct=_pct(s["ftm"], s["fta"]),
        usg=s["usage"] or 0, position=position,
    )

    drtg = s["drtg"]
    if drtg is not None and (s["season"] <= LAST_BROKEN_DRTG_SEASON
                             or not PLAUSIBLE_DRTG[0] <= drtg <= PLAUSIBLE_DRTG[1]):
        notes.append(f"defensive rating {drtg} treated as missing")
        drtg = None
    advanced = AdvancedStats(
        ts=s["ts_pct"] * 100 if s["ts_pct"] is not None else None,
        ast_tov=s["ast"] / s["tov"] if s["tov"] else None,
        ortg=s["ortg"],
        drtg=drtg,
        net_rating=s["ortg"] - drtg if s["ortg"] is not None and drtg is not None else None,
        usg=s["usage"],
    )
    if version == "v1.1":
        # Imported here, not at the top: v1 (and the public repo, which doesn't have box_rates.py) never needs it.
        from scoring import box_rates
        r = box_rates.prospect_rates(conn, p["cbbd_athlete_id"], s["season"], s["team"])
        advanced.ast_pct, advanced.stl_pct, advanced.blk_pct = r["ast_pct"], r["stl_pct"], r["blk_pct"]
        if r["ast_pct"] is None:
            notes.append(f"AST%/STL%/BLK% missing: {r['games']} box-score games (need {box_rates.MIN_GAMES})")

    age = age_on_draft_day(p["birth_date"], p["draft_year"])
    age_source = "nba"
    if age is None:
        age, age_source = CLASS_AGE, "none"

    team_games = conn.execute(
        """SELECT COUNT(*) FROM game_teams gt JOIN games g ON g.league = gt.league AND g.game_id = gt.game_id
           WHERE gt.league = 'ncaa_d1' AND gt.team = ? AND g.season = ? AND g.has_box_score = 1
             AND g.game_type IN ('regular_season', 'conference_tournament')""",
        (s["team"], s["season"])).fetchone()[0]
    games_played_pct = min(100.0, 100 * s["games"] / team_games) if team_games else 100.0
    if not team_games:
        notes.append("no team game count; games-played share set to 100")

    return ProspectInputs(
        prospect_id=p["id"], name=p["name"], draft_year=p["draft_year"], draft_pick=p["draft_pick"],
        position=position, position_source=position_source,
        competition_level=competition_level(s["conference"]), conference=s["conference"],
        final_season=s["season"], team=s["team"], per40=per40, advanced=advanced,
        age=age, age_source=age_source, games_played_pct=games_played_pct,
        combine={k: combine[k] for k in ("height_in", "weight_lb", "wingspan_in", "max_vert_in",
                                         "lane_agility_s", "sprint_s")} if has_size else None,
        missing_box_flag=bool(p["missing_box_flag"]), notes=notes,
    )
