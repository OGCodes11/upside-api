import json
import os
import re
import secrets
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Generic, TypeVar

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Security
from fastapi.openapi.utils import get_openapi
from fastapi.responses import RedirectResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel

from app.db import check_public_snapshot, connect_readonly, get_db, public_mode
from app.privacy import (excluded_names, excluded_prospect_ids, exclusions_path, normalize_name, placeholders,
                         read_excluded_teams)
from scoring import reinjury
from scoring.psi import PSI_WEIGHTS


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """In public mode, refuse to start unless the database is a public snapshot."""
    if public_mode():
        conn = connect_readonly()
        try:
            check_public_snapshot(conn)
        finally:
            conn.close()
    yield


DESCRIPTION = """
Scores for NBA draft prospects and season-to-season changes for NBA players. **Derived data only**:
scores, ranks, flags and year-over-year changes. No raw stat lines from the sources.

**Read the scores with this result in mind.** In a pre-registered backtest of the 2012–2021 draft classes,
PSI ranked players by Year-3 NBA minutes far worse than draft slot did: rank correlation **0.15–0.18**
for PSI against **0.58–0.62** for draft slot.
[The one-page result](https://github.com/OGCodes11/upside-api/blob/main/docs/PHASE2_RESULT.md) ·
[Source code](https://github.com/OGCodes11/upside-api)

**How to use this page:** open an endpoint, fill in the fields, and press **Execute**.
A good first try: **List prospects** with `draft_year` 2017, then **PSI breakdown** with `prospect_id` 543.

The live service runs on a free plan that sleeps when idle, so the first request after a quiet spell
can take about a minute. Unofficial: not affiliated with the NBA, the NCAA, NBA.com or CollegeBasketballData.com.
"""

TAGS = [
    {"name": "Prospects", "description": "Draft prospects and their PSI (Prospect Strength Index) scores."},
    {"name": "Drafts", "description": "Each draft's actual picks next to how PSI ranked the same players."},
    {"name": "Players", "description": "Year-over-year changes for NBA players."},
    {"name": "Raw data (local only)",
     "description": "Raw NBA season lines for local analysis. Hidden and locked on the public service."},
]
RAW_TAG = "Raw data (local only)"

app = FastAPI(
    title="Upside API",
    version="0.6",
    description=DESCRIPTION,
    openapi_tags=TAGS,
    lifespan=lifespan,
    swagger_ui_parameters={
        "tryItOutEnabled": True,  # fields are editable without clicking "Try it out" first
        "defaultModelsExpandDepth": -1,  # hide the "Schemas" list at the bottom
        "docExpansion": "list",
        "displayRequestDuration": True,
    },
)

LIMIT = Query(25, ge=1, le=100, description="Results per page, 1 to 100")
OFFSET = Query(0, ge=0, description="Results to skip. With limit=25: 0 for page 1, 25 for page 2, and so on")
NOT_FOUND = {404: {"description": "No record with that id"}}


def openapi_schema() -> dict:
    """The docs schema. In public mode it leaves out the raw endpoints, which are locked there anyway."""
    schema = get_openapi(title=app.title, version=app.version, description=app.description,
                         tags=app.openapi_tags, routes=app.routes)
    if public_mode():
        schema["tags"] = [t for t in schema.get("tags", []) if t["name"] != RAW_TAG]
        schema["paths"] = {path: ops for path, ops in schema["paths"].items()
                           if not any(RAW_TAG in op.get("tags", []) for op in ops.values())}
        components = schema.get("components", {})
        components.pop("securitySchemes", None)  # no "Authorize" button for endpoints that aren't shown
        text = json.dumps(schema["paths"])
        used, pending = set(), {m for m in re.findall(r"#/components/schemas/([\w-]+)", text)}
        while pending:  # keep only the models the remaining endpoints use
            name = pending.pop()
            if name not in used:
                used.add(name)
                pending |= set(re.findall(r"#/components/schemas/([\w-]+)", json.dumps(components["schemas"][name])))
        components["schemas"] = {k: v for k, v in components.get("schemas", {}).items() if k in used}
    return schema


app.openapi = openapi_schema


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """The bare URL opens the interactive docs instead of a 404."""
    return RedirectResponse("/docs")

T = TypeVar("T")
SEASON_PATTERN = r"^\d{4}-\d{2}$"

# --- Raw-data lock ---
# Locally (PUBLIC_MODE unset) the raw endpoints are open. With PUBLIC_MODE=1 they need an
# X-API-Key header matching UPSIDE_API_KEY. Raw NBA.com stat lines are never served publicly.
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_raw_access(key: str | None = Security(api_key_header)) -> None:
    if not public_mode():
        return
    expected = os.environ.get("UPSIDE_API_KEY")
    # No key configured means nobody gets in: fail closed rather than open.
    if not expected or key is None or not secrets.compare_digest(key, expected):
        raise HTTPException(status_code=401, detail="Missing or invalid API key",
                            headers={"WWW-Authenticate": "API-Key"})


def require_raw_tables(db: sqlite3.Connection = Depends(get_db)) -> sqlite3.Connection:
    """The public snapshot has no raw stat tables. Say so instead of failing with a 500."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'player_season_stats'"
                  ).fetchone() is None:
        raise HTTPException(status_code=503, detail="Raw stats are not available in this deployment")
    return db


RAW_ACCESS = [Depends(require_raw_access)]


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int  # rows matching the filters, across all pages
    limit: int
    offset: int


class PlayerSeason(BaseModel):
    id: int
    name: str
    season: str
    team: str
    traded: bool  # played for more than one team; stats are combined, team is his last one
    gp: int
    min: float | None
    pts: float | None
    reb: float | None
    ast: float | None


class PlayerProfile(BaseModel):
    id: int
    name: str
    team: str  # team in his most recent season
    first_season: str
    last_season: str
    seasons_played: int
    position_est: str | None = None  # SF, PF or F-ambiguous for a bare "F" label; None otherwise
    position_est_source: str | None = None  # the rule that made it, e.g. height_weight_v1


class SeasonLine(BaseModel):
    season: str
    team: str
    traded: bool  # played for more than one team; stats are combined, team is his last one
    games: int
    minutes: float | None  # per game
    pts: float | None
    reb: float | None
    ast: float | None


# --- Public, derived-data models: PSI, component scores, flags, ranks, year-over-year changes ---

class ProspectSummary(BaseModel):
    id: int
    name: str
    draft_year: int | None
    draft_pick: int | None
    school: str | None
    conference: str | None
    psi: float | None  # None when the prospect can't be scored (no college season, not drafted)
    psi_rank: int | None  # 1 = highest in his draft class
    class_size: int | None
    missing_box_flag: bool | None
    small_postseason_sample: bool | None
    college_link: str | None  # how he was matched to his college career
    position_est: str | None = None  # SF, PF or F-ambiguous for a bare "F" label; None otherwise
    position_est_source: str | None = None  # the rule that made it, e.g. height_weight_role_v2
    position_conflict: bool | None = None  # height and college role lean opposite ways


class Component(BaseModel):
    name: str
    weight: float
    score: float
    status: str  # scored, or why it is neutral


class TournamentSplit(BaseModel):
    """Kept apart from PSI on purpose: tournament play is a visible split, not part of the score."""
    final_season: int
    postseason_games: int | None
    small_postseason_sample: bool | None
    regular_pts_per40: float | None
    postseason_pts_per40: float | None
    regular_ts_pct: float | None
    postseason_ts_pct: float | None


class RoleLeans(BaseModel):
    """How he played in his final college season, as SF/PF leans (position_est v2). Each lean is kept."""
    season: int
    games: int
    minutes: float | None
    conference: str | None  # rebound and block rates against weak competition may lean PF: a known blind spot
    small_sample: bool  # under 300 minutes or 10 games: every lean is neutral
    orb_per40: float | None
    blk_per40: float | None
    three_rate: float | None  # 3PA / FGA
    ast_per40: float | None
    orb_lean: str
    blk_lean: str
    three_lean: str
    ast_lean: str
    role_lean: str  # SF or PF only with a 2-vote margin among the four


class PSIFlags(BaseModel):
    missing_box_flag: bool | None
    college_link: str | None
    position: str  # the position PSI v1 scored him at
    position_source: str  # where that came from: combine or cbbd
    position_est: str | None = None  # SF, PF or F-ambiguous for a bare "F" label; None otherwise
    position_est_source: str | None = None  # the rule that made it, e.g. height_weight_v1
    height_lean: str | None = None  # SF, PF or neutral: from combine height
    weight_lean: str | None = None  # SF, PF or neutral: from combine weight
    role: RoleLeans | None = None  # SF, PF or neutral leans from college box scores
    position_est_v1: str | None = None  # the v1 (height and weight only) result, kept for comparison
    position_conflict: bool | None = None  # height and role lean opposite ways; None if it can't be checked
    physical_source: str
    age_source: str
    competition_level: str


class ProspectPSI(BaseModel):
    id: int
    name: str
    draft_year: int | None
    psi_version: str
    psi: float
    psi_rank: int
    class_size: int
    components: list[Component]
    skill_dimensions: dict[str, float]
    missing_inputs: list[str]
    notes: list[str]
    flags: PSIFlags
    tournament_split: TournamentSplit


class DraftPick(BaseModel):
    pick: int  # overall pick number
    round: int
    prospect_id: int
    name: str
    school: str | None
    conference: str | None
    psi: float | None  # None when PSI can't score him (no Division I season)
    psi_rank: int | None  # 1 = highest PSI among the scored picks of his class
    pick_rank: int | None  # 1 = earliest pick among those same scored players
    rank_gap: int | None  # pick_rank - psi_rank: positive means PSI ranked him higher than the draft did


class DraftOutcome(BaseModel):
    """How one pick's NBA career turned out (table player_outcomes). Raw-derived: locked on the public service."""
    pick: int
    player_id: int  # NBA.com player id
    prospect_id: int
    name: str
    in_prereg_population: bool  # linked to a D1 college career: the players M0 is fit on
    y1_min: float | None  # regular-season minutes in Years 1-3; 0 if he didn't play, None if unfinished
    y2_min: float | None
    y3_min: float | None
    y1_3_min: float | None
    years_in_league: int  # seasons with at least one game, through outcomes_as_of
    in_league_y5: bool | None  # played in Year 5; None if that season isn't finished
    best_season_quality: float | None  # best quality_stat over seasons with 500+ minutes
    quality_stat: str  # plus_minus_per36: noisy and team-dependent
    quality_small_sample: bool  # never had a 500-minute season
    seasons_observed: int
    outcomes_as_of: str
    y3_expected_min: float | None  # M0's expected Year-3 minutes for his pick, from the other classes' fit
    value_over_slot: float | None  # log(1 + y3_min) - M0 prediction; None outside the prereg population
    # and for 2010-2011 (built for the volume test, docs/VOLUME_PREREG.md, which applies M0 in memory)
    value_over_slot_min: float | None  # y3_min - y3_expected_min


class AbsenceRun(BaseModel):
    """Straight team games he missed between his first and last appearance of a season (player_absences)."""
    season: int  # ending year: 2024 = 2023-24
    team: str
    start_date: str  # first team game he missed
    end_date: str  # last team game he missed
    team_games_missed: int  # team games with box scores in the run
    short: bool  # a run of 1-2 games
    reason: str  # 'unknown' unless a sourced injury explains it ('injury'). An absence is not an injury


class AbsenceSeason(BaseModel):
    """One season checked for absences, so seasons with none still show (player_absence_seasons)."""
    season: int
    team: str
    team_games: int  # team games with box scores
    games_played: int
    first_game: str
    last_game: str
    games_after_last: int  # team games after his last appearance: not counted as absences
    ended_early: bool  # more than 5 team games after his last appearance


class Injury(BaseModel):
    """A publicly reported injury, entered by hand with its source (injury_history)."""
    level: str  # 'college' or 'nba'
    date: str | None  # None when only the season is known
    season: int | None
    body_part: str
    injury_type: str
    side: str  # 'L', 'R' or 'unknown'
    surgery: str  # 'yes', 'no' or 'unknown'
    games_missed: int | None  # None if not reported
    source: str  # URL, or publication and date
    notes: str | None
    absence_season: int | None  # the absence run it explains, if linked
    absence_start_date: str | None


class ReinjuryFlag(BaseModel):
    body_part: str
    flag: str  # 'major_prior' or 'prior'
    injuries: int  # recorded injuries to that body part


class ProspectAvailability(BaseModel):
    """Absences from box scores, sourced injuries and reinjury flags. Private; feeds no talent score."""
    prospect_id: int
    name: str
    draft_year: int | None
    college_id: int | None  # CBBD athlete id; None means no college record, so no absences can be built
    absences: Page[AbsenceRun]  # paged with limit/offset
    seasons: list[AbsenceSeason]
    injuries: list[Injury]
    reinjury_highest: str  # 'major_prior', 'prior' or 'none_known'
    reinjury_flags: list[ReinjuryFlag]  # body parts not listed are 'none_known': nothing recorded, NOT healthy


class SeasonChange(BaseModel):
    season: str
    previous_season: str
    seasons_apart: int
    games_change: int | None
    minutes_change: float | None  # per game
    pts_change: float | None
    reb_change: float | None
    ast_change: float | None
    traded: bool
    small_sample: bool  # either season had fewer than 20 games


class Trend(BaseModel):
    """Average change per season across all of his year-over-year changes."""
    changes: int
    small_sample_changes: int
    minutes_per_season: float | None
    pts_per_season: float | None
    reb_per_season: float | None
    ast_per_season: float | None


class Progression(Page[SeasonChange]):
    player_id: int
    position_est: str | None = None  # SF, PF or F-ambiguous for a bare "F" label; None otherwise
    position_est_source: str | None = None  # the rule that made it, e.g. height_weight_v1
    trend: Trend


def role_leans(p: sqlite3.Row) -> RoleLeans | None:
    if p["role_lean"] is None:
        return None
    return RoleLeans(season=p["role_season"], games=p["role_games"], minutes=p["role_minutes"],
                     conference=p["role_conf"], small_sample=bool(p["role_small_sample"]),
                     orb_per40=p["orb_per40"], blk_per40=p["blk_per40"], three_rate=p["three_rate"],
                     ast_per40=p["ast_per40"], orb_lean=p["orb_lean"], blk_lean=p["blk_lean"],
                     three_lean=p["three_lean"], ast_lean=p["ast_lean"], role_lean=p["role_lean"])


def position_estimate(db: sqlite3.Connection, player_id: int) -> dict:
    """position_est and its source, copied onto the player from his prospect row, if he has one."""
    row = db.execute("SELECT position_est, position_est_source FROM players WHERE id = ?",
                     (player_id,)).fetchone()
    return dict(row) if row else {}


PLAYER_SEASON_FILTER = """
    FROM player_season_stats s
    JOIN players p ON p.id = s.player_id
    JOIN teams t ON t.id = s.team_id
    WHERE s.season_id = :season
      AND (:team IS NULL OR t.abbreviation = :team)
"""


@app.get("/v1/players", response_model=Page[PlayerSeason], dependencies=RAW_ACCESS, tags=[RAW_TAG],
         summary="List NBA season lines")
def list_players(
    season: str | None = Query(None, pattern=SEASON_PATTERN, description="Defaults to the latest season"),
    team: str | None = Query(None, description="Team abbreviation, e.g. GSW"),
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: sqlite3.Connection = Depends(require_raw_tables),
):
    if season is None:
        season = db.execute("SELECT MAX(id) FROM seasons").fetchone()[0]
    params = {"season": season, "team": team.upper() if team else None, "limit": limit, "offset": offset}

    total = db.execute(f"SELECT COUNT(*) {PLAYER_SEASON_FILTER}", params).fetchone()[0]
    rows = db.execute(
        f"""
        SELECT p.id, p.name, s.season_id AS season, t.abbreviation AS team,
               s.team_count > 1 AS traded, s.gp, s.min, s.pts, s.reb, s.ast
        {PLAYER_SEASON_FILTER}
        ORDER BY p.name, p.id
        LIMIT :limit OFFSET :offset
        """,
        params,
    ).fetchall()
    return Page(items=[PlayerSeason(**dict(r)) for r in rows], total=total, limit=limit, offset=offset)


@app.get("/v1/players/{player_id}/seasons", response_model=Page[SeasonLine], dependencies=RAW_ACCESS,
         tags=[RAW_TAG], summary="One player's NBA season lines", responses=NOT_FOUND)
def list_player_seasons(
    player_id: int = Path(description="NBA.com player id"),
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: sqlite3.Connection = Depends(require_raw_tables),
):
    if db.execute("SELECT 1 FROM players WHERE id = ?", (player_id,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Player not found")
    total = db.execute("SELECT COUNT(*) FROM player_season_stats WHERE player_id = ?", (player_id,)).fetchone()[0]
    rows = db.execute(
        """
        SELECT s.season_id AS season, t.abbreviation AS team, s.team_count > 1 AS traded,
               s.gp AS games, s.min AS minutes, s.pts, s.reb, s.ast
        FROM player_season_stats s
        JOIN teams t ON t.id = s.team_id
        WHERE s.player_id = :player_id
        ORDER BY s.season_id
        LIMIT :limit OFFSET :offset
        """,
        {"player_id": player_id, "limit": limit, "offset": offset},
    ).fetchall()
    return Page(items=[SeasonLine(**dict(r)) for r in rows], total=total, limit=limit, offset=offset)


@app.get("/v1/players/{player_id}/progression", response_model=Progression, tags=["Players"],
         summary="Season-to-season changes",
         description="How a player's per-game numbers changed from each NBA season to his next one, plus "
                     "`trend`: his average change per season across all of them. No raw season lines.\n\n"
                     "`small_sample` marks a change where either season had fewer than 20 games. "
                     "`seasons_apart` is more than 1 when he missed a season in between.", responses=NOT_FOUND)
def player_progression(
    player_id: int = Path(description="NBA.com player id, e.g. 1628369 (Jayson Tatum)"),
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: sqlite3.Connection = Depends(get_db),
):
    if db.execute("SELECT 1 FROM players WHERE id = ?", (player_id,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Player not found")
    trend = db.execute(
        """SELECT COUNT(*) AS changes, COALESCE(SUM(small_sample), 0) AS small_sample_changes,
                  ROUND(AVG(minutes_change), 2) AS minutes_per_season, ROUND(AVG(pts_change), 2) AS pts_per_season,
                  ROUND(AVG(reb_change), 2) AS reb_per_season, ROUND(AVG(ast_change), 2) AS ast_per_season
           FROM player_progression WHERE player_id = ?""", (player_id,)).fetchone()
    rows = db.execute(
        """SELECT season, previous_season, seasons_apart, games_change, minutes_change, pts_change,
                  reb_change, ast_change, traded, small_sample
           FROM player_progression WHERE player_id = ? ORDER BY season LIMIT ? OFFSET ?""",
        (player_id, limit, offset)).fetchall()
    return Progression(
        player_id=player_id, items=[SeasonChange(**dict(r)) for r in rows], total=trend["changes"],
        limit=limit, offset=offset, trend=Trend(**dict(trend)), **position_estimate(db, player_id),
    )


@app.get("/v1/prospects", response_model=Page[ProspectSummary], tags=["Prospects"], summary="List prospects",
         description="Every draft prospect with his PSI (0-100), his rank within his draft class (1 = highest) "
                     "and the data-quality flags. Sorted by class, then PSI. Prospects PSI can't score (no "
                     "Division I season, or undrafted) are listed with `psi: null`.\n\n"
                     "**Flags:** `missing_box_flag`: over 10% of his teams' pre-draft games have no box score. "
                     "`small_postseason_sample`: fewer than 5 postseason games. `college_link`: how he was "
                     "matched to his college record.")
def list_prospects(
    draft_year: int | None = Query(None, ge=2000, le=2100,
                                   description="Only this draft class, e.g. 2017. Leave empty for every class"),
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: sqlite3.Connection = Depends(get_db),
):
    where, params = ("WHERE p.draft_year = :year", {"year": draft_year}) if draft_year else ("", {})
    total = db.execute(f"SELECT COUNT(*) FROM prospects p {where}", params).fetchone()[0]
    rows = db.execute(
        f"""SELECT p.id, p.name, p.draft_year, p.draft_pick, p.school, p.conference,
                   s.psi, s.psi_rank, s.class_size, p.missing_box_flag, s.small_postseason_sample, p.college_link,
                   p.position_est, p.position_est_source, p.position_conflict
            FROM prospects p LEFT JOIN prospect_scores s ON s.prospect_id = p.id
            {where}
            ORDER BY p.draft_year IS NULL, p.draft_year, s.psi IS NULL, s.psi DESC, p.name, p.id
            LIMIT :limit OFFSET :offset""",
        {**params, "limit": limit, "offset": offset}).fetchall()
    return Page(items=[ProspectSummary(**dict(r)) for r in rows], total=total, limit=limit, offset=offset)


@app.get("/v1/prospects/{prospect_id}/psi", response_model=ProspectPSI, tags=["Prospects"],
         summary="PSI breakdown",
         description="The six PSI components with their weights and scores, the six skill scores, the inputs "
                     "the scorer was missing, and the flags. **Intangibles and Team Fit are hand-entered by "
                     "design, so in v1 they are a neutral 50 for everyone**, and say so in `status`.\n\n"
                     "`tournament_split` compares his regular season with his postseason. It is kept apart from "
                     "PSI on purpose and never changes the score.", responses={404: {"description": "Unknown prospect, or one with no PSI"}})
def prospect_psi(
    prospect_id: int = Path(description="Prospect id from List prospects, e.g. 543"),
    db: sqlite3.Connection = Depends(get_db),
):
    p = db.execute("SELECT * FROM prospects WHERE id = ?",
                   (prospect_id,)).fetchone()
    if p is None:
        raise HTTPException(status_code=404, detail="Prospect not found")
    s = db.execute("SELECT * FROM prospect_scores WHERE prospect_id = ?", (prospect_id,)).fetchone()
    if s is None:
        raise HTTPException(status_code=404, detail="No PSI for this prospect")

    def status(name: str) -> str:
        if name in ("intangibles", "team_fit"):
            return "neutral: hand-entered, not scored"
        if name == "physical" and s["physical_source"] == "none":
            return "neutral: no combine measurements"
        return "scored"

    return ProspectPSI(
        id=p["id"], name=p["name"], draft_year=p["draft_year"], psi_version=s["psi_version"], psi=s["psi"],
        psi_rank=s["psi_rank"], class_size=s["class_size"],
        components=[Component(name=n, weight=w, score=s[n], status=status(n)) for n, w in PSI_WEIGHTS.items()],
        skill_dimensions=json.loads(s["skill_dimensions"]), missing_inputs=json.loads(s["missing_inputs"]),
        notes=json.loads(s["notes"]),
        flags=PSIFlags(missing_box_flag=None if p["missing_box_flag"] is None else bool(p["missing_box_flag"]),
                       college_link=p["college_link"], position=s["position"],
                       position_source=s["position_source"], position_est=p["position_est"],
                       position_est_source=p["position_est_source"], height_lean=p["height_lean"],
                       weight_lean=p["weight_lean"], role=role_leans(p), position_est_v1=p["position_est_v1"],
                       position_conflict=None if p["position_conflict"] is None else bool(p["position_conflict"]),
                       physical_source=s["physical_source"],
                       age_source=s["age_source"], competition_level=s["competition_level"]),
        tournament_split=TournamentSplit(
            final_season=s["final_season"], postseason_games=s["postseason_games"],
            small_postseason_sample=None if s["small_postseason_sample"] is None else bool(s["small_postseason_sample"]),
            regular_pts_per40=s["regular_pts_per40"], postseason_pts_per40=s["postseason_pts_per40"],
            regular_ts_pct=s["regular_ts_pct"], postseason_ts_pct=s["postseason_ts_pct"]),
    )


@app.get("/v1/drafts/{year}/picks", response_model=Page[DraftPick], tags=["Drafts"],
         summary="Draft picks next to PSI", responses={404: {"description": "No draft for that year"}},
         description="Every pick of one draft, in order, with the player's PSI and his rank within the class. "
                     "To compare like with like, `pick_rank` re-ranks the picks among the players PSI could "
                     "score (1 = the earliest of them), so it sits on the same scale as `psi_rank`.\n\n"
                     "`rank_gap` = `pick_rank` - `psi_rank`. Positive: PSI liked him more than the draft did. "
                     "Negative: less. International and other picks with no Division I season have no PSI, "
                     "so their ranks and gap are empty.")
def draft_picks(
    year: int = Path(ge=2000, le=2100, description="Draft year, e.g. 2017"),
    limit: int = Query(60, ge=1, le=100, description="Results per page, 1 to 100. The default, 60, fits a full draft"),
    offset: int = OFFSET,
    db: sqlite3.Connection = Depends(get_db),
):
    total = db.execute("SELECT COUNT(*) FROM prospects WHERE draft_year = ? AND draft_pick IS NOT NULL",
                       (year,)).fetchone()[0]
    if total == 0:
        raise HTTPException(status_code=404, detail="No draft for that year")
    rows = db.execute(
        """WITH picks AS (
               SELECT p.draft_pick AS pick, p.draft_round AS round, p.id AS prospect_id, p.name, p.school,
                      p.conference, s.psi, s.psi_rank,
                      CASE WHEN s.psi IS NOT NULL
                           THEN RANK() OVER (PARTITION BY s.psi IS NOT NULL ORDER BY p.draft_pick) END AS pick_rank
               FROM prospects p LEFT JOIN prospect_scores s ON s.prospect_id = p.id
               WHERE p.draft_year = :year AND p.draft_pick IS NOT NULL)
           SELECT *, pick_rank - psi_rank AS rank_gap FROM picks
           ORDER BY pick LIMIT :limit OFFSET :offset""",
        {"year": year, "limit": limit, "offset": offset}).fetchall()
    return Page(items=[DraftPick(**dict(r)) for r in rows], total=total, limit=limit, offset=offset)


HOLDOUT_YEARS = frozenset({2022, 2023})  # PSI v2 holdout (docs/PSI_V2_PREREG.md): outcomes never served


def require_outcomes_table(db: sqlite3.Connection = Depends(get_db)) -> sqlite3.Connection:
    """The public snapshot has no player_outcomes table. Say so instead of failing with a 500."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'player_outcomes'").fetchone() is None:
        raise HTTPException(status_code=503, detail="Player outcomes are not available in this deployment")
    return db


@app.get("/v1/drafts/{year}/outcomes", response_model=Page[DraftOutcome], dependencies=RAW_ACCESS,
         tags=[RAW_TAG], summary="How one draft's picks turned out in the NBA",
         responses={403: {"description": "PSI v2 holdout class"}, 404: {"description": "No outcomes for that year"}},
         description="Every pick of one draft class, in order, with his NBA minutes in Years 1-3, years in the "
                     "league and value over slot (Year-3 minutes against what his pick usually gets, from a fit "
                     "on the other classes). Built for 2012-2021 by `python -m scoring.build_outcomes`. 2010 and 2011 "
                     "rows exist from the pre-registered volume test, with value over slot left empty. The 2022 "
                     "and 2023 classes are the PSI v2 holdout and are never served.")
def draft_outcomes(
    year: int = Path(ge=2000, le=2100, description="Draft year, e.g. 2017"),
    limit: int = Query(60, ge=1, le=100, description="Results per page, 1 to 100. The default, 60, fits a full draft"),
    offset: int = OFFSET,
    db: sqlite3.Connection = Depends(require_outcomes_table),
):
    if year in HOLDOUT_YEARS:
        raise HTTPException(status_code=403, detail="Outcomes for the PSI v2 holdout classes are not served")
    total = db.execute("SELECT COUNT(*) FROM player_outcomes WHERE draft_year = ?", (year,)).fetchone()[0]
    if total == 0:
        raise HTTPException(status_code=404, detail="No outcomes for that year")
    rows = db.execute(
        """SELECT o.pick, o.player_id, o.prospect_id, p.name, o.in_prereg_population, o.y1_min, o.y2_min,
                  o.y3_min, o.y1_3_min, o.years_in_league, o.in_league_y5, o.best_season_quality, o.quality_stat,
                  o.quality_small_sample, o.seasons_observed, o.outcomes_as_of, o.y3_expected_min,
                  o.value_over_slot, o.value_over_slot_min
           FROM player_outcomes o JOIN prospects p ON p.id = o.prospect_id
           WHERE o.draft_year = ? ORDER BY o.pick LIMIT ? OFFSET ?""",
        (year, limit, offset)).fetchall()
    return Page(items=[DraftOutcome(**dict(r)) for r in rows], total=total, limit=limit, offset=offset)


AVAILABILITY_TABLES = ("player_absences", "player_absence_seasons", "injury_history")


def require_availability_tables(db: sqlite3.Connection = Depends(get_db)) -> sqlite3.Connection:
    """The public snapshot has no injury or absence tables. Say so instead of failing with a 500."""
    found = {r[0] for r in db.execute(
        f"SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ({placeholders(AVAILABILITY_TABLES)})",
        AVAILABILITY_TABLES)}
    if found != set(AVAILABILITY_TABLES):
        raise HTTPException(status_code=503, detail="Availability data is not available in this deployment")
    return db


def is_private_prospect(db: sqlite3.Connection, p: sqlite3.Row) -> bool:
    """Players from excluded programs stay private. With no exclusions file, or one that lists no program, we
    can't tell who they are, so fail closed. Same checks as the public snapshot, plus absence seasons."""
    path = exclusions_path()
    teams = read_excluded_teams(path) if path.exists() else set()
    if not teams:
        raise HTTPException(status_code=503, detail="Privacy exclusions are not configured")
    if p["id"] in excluded_prospect_ids(db, teams) or normalize_name(p["name"]) in excluded_names(db, teams):
        return True
    college_id = p["cbbd_athlete_id"]
    if college_id is None:
        return False
    # Also any absence season with an excluded program, in case the college seasons table lags.
    t = tuple(teams)
    return db.execute(f"SELECT 1 FROM player_absence_seasons WHERE player_id = ? AND team IN ({placeholders(t)})",
                      (college_id, *t)).fetchone() is not None


@app.get("/v1/prospects/{prospect_id}/availability", response_model=ProspectAvailability,
         dependencies=RAW_ACCESS, tags=[RAW_TAG], summary="One prospect's absences, injuries and reinjury flags",
         responses=NOT_FOUND,
         description="Runs of straight team games he missed in college (from box scores), the seasons checked, "
                     "publicly reported injuries with their sources, and a reinjury flag per body part. "
                     "`absences` is paged with `limit` and `offset`.\n\n"
                     "**An absence is not an injury.** `reason` stays `unknown` unless a sourced injury explains "
                     "the run. Only sourced injuries feed the reinjury flags. A body part with no flag is "
                     "`none_known`: nothing is recorded, which does not mean he is healthy. None of this feeds "
                     "PSI or any talent score. Private: locked on the public service, and players from "
                     "excluded programs are never served.")
def prospect_availability(
    prospect_id: int = Path(description="Prospect id from List prospects, e.g. 543"),
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: sqlite3.Connection = Depends(require_availability_tables),
):
    p = db.execute("SELECT id, name, draft_year, cbbd_athlete_id, nba_person_id FROM prospects WHERE id = ?",
                   (prospect_id,)).fetchone()
    # A private player gets the same 404 as an unknown id, so the response doesn't say he exists.
    if p is None or is_private_prospect(db, p):
        raise HTTPException(status_code=404, detail="Prospect not found")
    college_id = p["cbbd_athlete_id"]
    total = db.execute("SELECT COUNT(*) FROM player_absences WHERE level = 'college' AND player_id = ?",
                       (college_id,)).fetchone()[0]
    runs = db.execute(
        """SELECT season, team, start_date, end_date, team_games_missed, short, reason FROM player_absences
           WHERE level = 'college' AND player_id = ? ORDER BY season, start_date, team LIMIT ? OFFSET ?""",
        (college_id, limit, offset)).fetchall()
    seasons = db.execute(
        """SELECT season, team, team_games, games_played, first_game, last_game, games_after_last, ended_early
           FROM player_absence_seasons WHERE level = 'college' AND player_id = ? ORDER BY season, team""",
        (college_id,)).fetchall()
    injuries = db.execute(
        """SELECT level, date, season, body_part, injury_type, side, surgery, games_missed, source, notes,
                  absence_season, absence_start_date FROM injury_history
           WHERE (level = 'college' AND player_id = ?) OR (level = 'nba' AND player_id = ?)
           ORDER BY COALESCE(date, CAST(season AS TEXT)), id""",
        (college_id, p["nba_person_id"])).fetchall()
    # Flags from the injuries listed here, with the same rules as the stored reinjury_flags. Two prospect rows
    # can share a college id, and the stored flags sit under only one of them.
    injury_dicts = [dict(r) for r in injuries]
    part_flags = reinjury.flags(injury_dicts)
    highest, _ = reinjury.summary(part_flags)
    return ProspectAvailability(
        prospect_id=p["id"], name=p["name"], draft_year=p["draft_year"], college_id=college_id,
        absences=Page(items=[AbsenceRun(**dict(r)) for r in runs], total=total, limit=limit, offset=offset),
        seasons=[AbsenceSeason(**dict(r)) for r in seasons],
        injuries=[Injury(**i) for i in injury_dicts],
        reinjury_highest=highest,
        reinjury_flags=[ReinjuryFlag(body_part=bp, flag=f, injuries=sum(i["body_part"] == bp for i in injury_dicts))
                        for bp, f in part_flags.items()],
    )


@app.get("/v1/players/{player_id}", response_model=PlayerProfile, dependencies=RAW_ACCESS, tags=[RAW_TAG],
         summary="One player's career summary", responses=NOT_FOUND)
def get_player(
    player_id: int = Path(description="NBA.com player id"),
    db: sqlite3.Connection = Depends(require_raw_tables),
):
    row = db.execute(
        """
        SELECT p.id, p.name,
               (SELECT t.abbreviation FROM player_season_stats s2
                  JOIN teams t ON t.id = s2.team_id
                 WHERE s2.player_id = p.id
                 ORDER BY s2.season_id DESC LIMIT 1) AS team,
               MIN(s.season_id) AS first_season,
               MAX(s.season_id) AS last_season,
               COUNT(*) AS seasons_played
        FROM players p
        JOIN player_season_stats s ON s.player_id = p.id
        WHERE p.id = ?
        GROUP BY p.id
        """,
        (player_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Player not found")
    return PlayerProfile(**dict(row), **position_estimate(db, player_id))
