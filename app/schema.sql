-- Upside database schema (SQLite). Safe to run more than once.

CREATE TABLE IF NOT EXISTS teams (
    id            INTEGER PRIMARY KEY,          -- NBA.com team id, stable across relocations
    abbreviation  TEXT    NOT NULL UNIQUE,      -- current abbreviation, e.g. GSW
    name          TEXT    NOT NULL,             -- e.g. Golden State Warriors
    city          TEXT
);

CREATE TABLE IF NOT EXISTS seasons (
    id          TEXT    PRIMARY KEY,            -- e.g. 2025-26
    start_year  INTEGER NOT NULL UNIQUE         -- e.g. 2025
);

CREATE TABLE IF NOT EXISTS players (
    id    INTEGER PRIMARY KEY,                  -- NBA.com player id
    name  TEXT    NOT NULL,
    position_est        TEXT,                   -- copied from his prospect row (scoring/position.py)
    position_est_source TEXT
);

-- One row per player per regular season. Stats are per game.
-- A player traded mid-season has one combined row, listed under his last team (team_count > 1).
CREATE TABLE IF NOT EXISTS player_season_stats (
    player_id   INTEGER NOT NULL REFERENCES players(id),
    season_id   TEXT    NOT NULL REFERENCES seasons(id),
    team_id     INTEGER NOT NULL REFERENCES teams(id),
    team_count  INTEGER NOT NULL DEFAULT 1,
    age         REAL,
    gp          INTEGER NOT NULL,
    min         REAL,
    pts         REAL,
    reb         REAL,
    oreb        REAL,
    dreb        REAL,
    ast         REAL,
    stl         REAL,
    blk         REAL,
    tov         REAL,
    pf          REAL,
    fgm         REAL,
    fga         REAL,
    fg3m        REAL,
    fg3a        REAL,
    ftm         REAL,
    fta         REAL,
    plus_minus  REAL,
    PRIMARY KEY (player_id, season_id)
);

CREATE INDEX IF NOT EXISTS idx_pss_season_team ON player_season_stats (season_id, team_id);

-- Draft prospects: everyone drafted, plus every combine invitee who wasn't.
-- nba_person_id is NBA.com's id for the person. It equals players.id once he plays an NBA game,
-- but many prospects never do, so it is not a foreign key. Join with players ON players.id = nba_person_id.
CREATE TABLE IF NOT EXISTS prospects (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    nba_person_id   INTEGER NOT NULL UNIQUE,
    name            TEXT    NOT NULL,
    position        TEXT,                       -- from his latest combine
    school          TEXT,                       -- college, club or high school he was drafted from
    school_type     TEXT,                       -- e.g. College/University, Other Team/Club
    conference      TEXT,                       -- filled from college data later
    birth_date      TEXT,                       -- YYYY-MM-DD, filled from college data later
    draft_year      INTEGER,                    -- NULL if never drafted
    draft_round     INTEGER,
    draft_pick      INTEGER,                    -- overall pick
    draft_team_id   INTEGER REFERENCES teams(id),
    cbbd_athlete_id INTEGER,                    -- his college player id (college_player_seasons.athlete_id)
    college_link    TEXT,                       -- how that id was matched; see ingest/load_cbbd.py
    missing_box_share REAL,                     -- share of his teams' pre-draft games with no box score
                                                -- in the confirmed-gap seasons; NULL if not computable
    missing_box_flag  INTEGER,                  -- 1 when missing_box_share > 0.10 (pre-registered Nov 22 2026; docs/PHASE2_RESULT.md)
    -- Estimated SF/PF for a bare "F" label (scoring/position.py). The raw position is never changed.
    position_est        TEXT,                   -- current version (v2): 'SF', 'PF', 'F-ambiguous'; NULL if not a bare F
    position_est_source TEXT,                   -- the rule, e.g. 'height_weight_role_v2'
    height_lean         TEXT,                   -- 'SF', 'PF', 'neutral'; NULL with no height
    weight_lean         TEXT,
    position_est_v1     TEXT,               -- v1 result (height_weight_v1), kept for comparison
    role_season         INTEGER,            -- college season the role stats come from
    role_games          INTEGER,            -- box-score games in that season
    role_minutes        REAL,               -- box-score minutes in that season
    orb_per40           REAL,
    blk_per40           REAL,
    three_rate          REAL,               -- 3PA / FGA
    ast_per40           REAL,
    orb_lean            TEXT,               -- 'SF', 'PF', 'neutral'
    blk_lean            TEXT,
    three_lean          TEXT,
    ast_lean            TEXT,
    role_lean           TEXT,               -- majority of the four, by 2+ votes
    role_small_sample   INTEGER,            -- 1: under 300 minutes or 10 games; role leans neutral
    role_conf           TEXT,               -- conference that season: the mid-major caveat
    position_conflict   INTEGER             -- 1: height and role lean opposite ways; NULL: can't check
);

-- Division I player seasons from CollegeBasketballData.com. Stats are season TOTALS, not per game.
-- Only D1 teams are kept: non-D1 rows cover just their games against D1 opponents.
-- A player who changed teams mid-season has one row per team.
CREATE TABLE IF NOT EXISTS college_player_seasons (
    athlete_id   INTEGER NOT NULL,              -- CBBD athlete id
    season       INTEGER NOT NULL,              -- ending year: 2026 = 2025-26
    team_id      INTEGER NOT NULL,
    team         TEXT    NOT NULL,
    conference   TEXT    NOT NULL,
    name         TEXT    NOT NULL,
    position     TEXT,
    games        INTEGER,
    starts       INTEGER,
    minutes      REAL,
    points       INTEGER,
    fgm          INTEGER,
    fga          INTEGER,
    fg3m         INTEGER,
    fg3a         INTEGER,
    ftm          INTEGER,
    fta          INTEGER,
    oreb         INTEGER,
    dreb         INTEGER,
    reb          INTEGER,
    ast          INTEGER,
    stl          INTEGER,
    blk          INTEGER,
    tov          INTEGER,
    pf           INTEGER,
    usage        REAL,
    ortg         REAL,                          -- offensive rating
    drtg         REAL,                          -- defensive rating
    porpag       REAL,                          -- points over replacement per adjusted game
    ts_pct       REAL,
    efg_pct      REAL,
    win_shares   REAL,
    PRIMARY KEY (athlete_id, season, team_id)
);

CREATE INDEX IF NOT EXISTS idx_cps_season_team ON college_player_seasons (season, team);

-- One row per game, for every pre-NBA league we track. Season stats are built from these,
-- so postseason can be included or left out with one filter (see app/game_stats.py).
CREATE TABLE IF NOT EXISTS games (
    league      TEXT    NOT NULL CHECK (league IN ('ncaa_d1', 'g_league')),  -- OTE, international later
    game_id     TEXT    NOT NULL,               -- the source's own game id
    season      INTEGER NOT NULL,               -- ending year: 2026 = 2025-26
    start_date  TEXT    NOT NULL,               -- YYYY-MM-DD
    game_type   TEXT    NOT NULL CHECK (game_type IN (
                    'regular_season', 'conference_tournament',
                    'ncaa_tournament', 'nit', 'other_postseason',  -- other: CBI, CIT and similar
                    'g_league_playoffs')),
    tournament  TEXT,                           -- source label, e.g. NCAA, NIT, CBI
    notes       TEXT,                           -- e.g. "ACC TOURNAMENT - SEMIFINAL"
    has_box_score INTEGER NOT NULL DEFAULT 1,   -- 0: the source lists the game but has no player stats
                                                -- (a cancelled game, or a gap in the source; see verify_games)
    PRIMARY KEY (league, game_id)
);

-- One row per player per game. player_id is the CBBD athlete id for ncaa_d1
-- and the NBA.com person id for g_league (the same id as prospects.nba_person_id).
CREATE TABLE IF NOT EXISTS player_game_stats (
    league       TEXT    NOT NULL,
    game_id      TEXT    NOT NULL,
    player_id    INTEGER NOT NULL,
    name         TEXT    NOT NULL,
    team         TEXT    NOT NULL,
    opponent     TEXT,
    starter      INTEGER,                       -- 1/0, NULL if the source doesn't say
    minutes      REAL,
    pts          INTEGER,
    fgm          INTEGER,
    fga          INTEGER,
    fg3m         INTEGER,
    fg3a         INTEGER,
    ftm          INTEGER,
    fta          INTEGER,
    oreb         INTEGER,
    dreb         INTEGER,
    reb          INTEGER,
    ast          INTEGER,
    stl          INTEGER,
    blk          INTEGER,
    tov          INTEGER,
    pf           INTEGER,
    stats_as_of  TEXT    NOT NULL,              -- UTC time this row's data was pulled from the source
    source       TEXT,                          -- cbbd, nba_stats, or manual (ingest/manual/*.json)
    PRIMARY KEY (league, game_id, player_id),
    FOREIGN KEY (league, game_id) REFERENCES games (league, game_id)
);

-- Earlier versions of box-score rows that a later pull changed. Filled by the trigger below only when a
-- re-pull (a new stats_as_of) changes a number, so it stays small. Rows marked 'corrected' are left out:
-- their changes are recorded in ingest/corrections/*.json and re-applied after every load.
CREATE TABLE IF NOT EXISTS player_game_stats_history (
    league       TEXT    NOT NULL,
    game_id      TEXT    NOT NULL,
    player_id    INTEGER NOT NULL,
    name         TEXT,
    team         TEXT,
    minutes      REAL,
    pts          INTEGER,
    fgm          INTEGER,
    fga          INTEGER,
    fg3m         INTEGER,
    fg3a         INTEGER,
    ftm          INTEGER,
    fta          INTEGER,
    oreb         INTEGER,
    dreb         INTEGER,
    reb          INTEGER,
    ast          INTEGER,
    stl          INTEGER,
    blk          INTEGER,
    tov          INTEGER,
    pf           INTEGER,
    stats_as_of  TEXT    NOT NULL,              -- when the old version was pulled
    source       TEXT,
    replaced_by  TEXT    NOT NULL,              -- stats_as_of of the pull that replaced it
    PRIMARY KEY (league, game_id, player_id, stats_as_of)
);

CREATE TRIGGER IF NOT EXISTS keep_replaced_box_score
BEFORE UPDATE ON player_game_stats
FOR EACH ROW
WHEN NEW.stats_as_of IS NOT OLD.stats_as_of
       AND OLD.source IS NOT 'corrected'
       AND (NEW.name IS NOT OLD.name OR NEW.team IS NOT OLD.team OR NEW.minutes IS NOT OLD.minutes OR
            NEW.pts IS NOT OLD.pts OR NEW.fgm IS NOT OLD.fgm OR NEW.fga IS NOT OLD.fga OR
            NEW.fg3m IS NOT OLD.fg3m OR NEW.fg3a IS NOT OLD.fg3a OR NEW.ftm IS NOT OLD.ftm OR
            NEW.fta IS NOT OLD.fta OR NEW.oreb IS NOT OLD.oreb OR NEW.dreb IS NOT OLD.dreb OR
            NEW.reb IS NOT OLD.reb OR NEW.ast IS NOT OLD.ast OR NEW.stl IS NOT OLD.stl OR
            NEW.blk IS NOT OLD.blk OR NEW.tov IS NOT OLD.tov OR NEW.pf IS NOT OLD.pf)
BEGIN
    INSERT OR IGNORE INTO player_game_stats_history
        (league, game_id, player_id, name, team, minutes, pts, fgm, fga, fg3m, fg3a, ftm, fta,
         oreb, dreb, reb, ast, stl, blk, tov, pf, stats_as_of, source, replaced_by)
    VALUES (OLD.league, OLD.game_id, OLD.player_id, OLD.name, OLD.team, OLD.minutes, OLD.pts, OLD.fgm, OLD.fga,
            OLD.fg3m, OLD.fg3a, OLD.ftm, OLD.fta, OLD.oreb, OLD.dreb, OLD.reb, OLD.ast, OLD.stl, OLD.blk,
            OLD.tov, OLD.pf, OLD.stats_as_of, OLD.source, NEW.stats_as_of);
END;

-- Which teams played in each game. Needed for games with no box score, which have no player rows
-- to say who played. Only D1 teams are listed for ncaa_d1.
CREATE TABLE IF NOT EXISTS game_teams (
    league      TEXT NOT NULL,
    game_id     TEXT NOT NULL,
    team        TEXT NOT NULL,
    conference  TEXT,
    PRIMARY KEY (league, game_id, team),
    FOREIGN KEY (league, game_id) REFERENCES games (league, game_id)
);

CREATE INDEX IF NOT EXISTS idx_game_teams_team ON game_teams (league, team);

-- Derived tables: what the public endpoints serve. Built by scoring/derived.py; no raw stat lines.

-- One row per scored prospect. Same rules as the Phase 2 backtest (docs/PHASE2_RESULT.md).
CREATE TABLE IF NOT EXISTS prospect_scores (
    prospect_id        INTEGER PRIMARY KEY REFERENCES prospects(id),
    psi_version        TEXT    NOT NULL,         -- e.g. v1-neutral-hand-inputs
    psi                REAL    NOT NULL,
    psi_rank           INTEGER NOT NULL,         -- 1 = highest PSI in his draft class
    class_size         INTEGER NOT NULL,         -- scored prospects in that class
    production         REAL    NOT NULL,
    skills             REAL    NOT NULL,
    intangibles        REAL    NOT NULL,         -- 50: hand-entered, not scored
    physical           REAL    NOT NULL,
    team_fit           REAL    NOT NULL,         -- 50: hand-entered, not scored
    risk               REAL    NOT NULL,
    skill_dimensions   TEXT    NOT NULL,         -- JSON: the six skill scores
    missing_inputs     TEXT    NOT NULL,         -- JSON list
    notes              TEXT    NOT NULL,         -- JSON list, e.g. a rating treated as missing
    position           TEXT    NOT NULL,
    position_source    TEXT    NOT NULL,         -- combine or cbbd
    physical_source    TEXT    NOT NULL,         -- combine or none
    age_source         TEXT    NOT NULL,         -- nba or none
    competition_level  TEXT    NOT NULL,
    final_season       INTEGER NOT NULL,
    postseason_games   INTEGER,                  -- NULL when no per-game data for that season
    small_postseason_sample INTEGER,             -- 1 when postseason_games < 5; NULL as above
    regular_pts_per40  REAL,                     -- tournament split, kept apart from PSI
    postseason_pts_per40 REAL,
    regular_ts_pct     REAL,
    postseason_ts_pct  REAL,
    scored_at          TEXT    NOT NULL
);

-- Year-over-year change between a player's NBA seasons. Per-game differences only.
CREATE TABLE IF NOT EXISTS player_progression (
    player_id        INTEGER NOT NULL,
    season           TEXT    NOT NULL,
    previous_season  TEXT    NOT NULL,
    seasons_apart    INTEGER NOT NULL,           -- more than 1 when he missed a season in between
    games_change     INTEGER,
    minutes_change   REAL,
    pts_change       REAL,
    reb_change       REAL,
    ast_change       REAL,
    traded           INTEGER NOT NULL,           -- 1 if he was traded in either season
    small_sample     INTEGER NOT NULL,           -- 1 if either season had fewer than 20 games
    PRIMARY KEY (player_id, season)
);
-- How each drafted player's NBA career turned out (scoring/build_outcomes.py). Private: not in the public
-- snapshot. Built for the 2012-2021 classes only; the 2022-2023 PSI v2 holdout is refused unless the frozen
-- v2 run asks for it. Minutes are regular-season totals (games x minutes per game, summed across teams).
CREATE TABLE IF NOT EXISTS player_outcomes (
    player_id             INTEGER NOT NULL PRIMARY KEY,   -- NBA person id (prospects.nba_person_id)
    prospect_id           INTEGER NOT NULL REFERENCES prospects(id),
    draft_year            INTEGER NOT NULL,
    pick                  INTEGER NOT NULL,
    in_prereg_population  INTEGER NOT NULL,   -- 1: linked to a D1 college career with a final pre-draft season
    y1_min                REAL,               -- season starting in the draft year; 0 if he didn't play,
    y2_min                REAL,               -- NULL if that season isn't finished
    y3_min                REAL,
    y1_3_min              REAL,
    years_in_league       INTEGER NOT NULL,   -- seasons with >= 1 game, through outcomes_as_of
    in_league_y5          INTEGER,            -- played in season draft_year + 4; NULL if not finished
    best_season_quality   REAL,               -- best quality_stat over seasons with >= 500 minutes
    quality_stat          TEXT    NOT NULL,
    quality_small_sample  INTEGER NOT NULL,   -- 1: never had a 500-minute season
    seasons_observed      INTEGER NOT NULL,   -- finished seasons since the draft, so short careers show
    outcomes_as_of        TEXT    NOT NULL,   -- latest finished season used, e.g. 2025-26
    y3_expected_log       REAL,               -- M0 prediction of log(1 + y3_min), leave-one-class-out
    y3_expected_min       REAL,               -- the same in minutes: e^prediction - 1
    value_over_slot       REAL,               -- log(1 + y3_min) - y3_expected_log
    value_over_slot_min   REAL,               -- y3_min - y3_expected_min (the prereg's reporting scale)
    built_at              TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pgs_player ON player_game_stats (league, player_id);
CREATE INDEX IF NOT EXISTS idx_games_season_type ON games (league, season, game_type);

-- Official NBA Draft Combine measurements and testing. One row per prospect per combine
-- (some players attend twice). NULL means he skipped that test, not a zero.
CREATE TABLE IF NOT EXISTS combine (
    prospect_id          INTEGER NOT NULL REFERENCES prospects(id),
    combine_year         INTEGER NOT NULL,
    height_in            REAL,                  -- without shoes
    height_shoes_in      REAL,
    weight_lb            REAL,
    wingspan_in          REAL,
    standing_reach_in    REAL,
    body_fat_pct         REAL,
    hand_length_in       REAL,
    hand_width_in        REAL,
    standing_vert_in     REAL,
    max_vert_in          REAL,
    lane_agility_s       REAL,
    modified_lane_agility_s REAL,
    sprint_s             REAL,                  -- three-quarter court sprint
    bench_press_reps     INTEGER,
    PRIMARY KEY (prospect_id, combine_year)
);

-- Pre-draft features for v3 exploration (scoring/features/, scoring/feature_eval.py). Long format: one row per
-- prospect per feature, so a new family needs no schema change. Private: not in the public snapshot.
-- Only information available before his draft goes in; each family's builder checks that.
CREATE TABLE IF NOT EXISTS prospect_features (
    prospect_id   INTEGER NOT NULL REFERENCES prospects(id),
    draft_year    INTEGER NOT NULL,
    family        TEXT    NOT NULL,             -- builder module under scoring/features/, e.g. 'shooting'
    feature       TEXT    NOT NULL,
    value         REAL,                         -- NULL: couldn't be computed (missing, not zero)
    small_sample  INTEGER NOT NULL DEFAULT 0,   -- 1: computed from too little data to trust (family's own rule)
    source        TEXT    NOT NULL,             -- what it was built from, e.g. 'player_game_stats'
    built_as_of   TEXT    NOT NULL,             -- UTC time the family was built
    PRIMARY KEY (prospect_id, family, feature)
);

-- Injury and availability tables. Private: none is in the public snapshot (app/db.SNAPSHOT_TABLES), and none
-- feeds PSI or any talent score. Rules in docs/PROJECT_LOG.md (Dec 19, 2026).

-- Runs of team games a player missed between his first and last appearance of a season (scoring/absences.py).
-- An absence is not an injury: he may have sat for coaching, discipline, illness or personal reasons.
CREATE TABLE IF NOT EXISTS player_absences (
    player_id          INTEGER NOT NULL,        -- CBBD athlete id (level 'college')
    season             INTEGER NOT NULL,        -- ending year
    level              TEXT    NOT NULL CHECK (level IN ('college')),
    team               TEXT    NOT NULL,
    start_date         TEXT    NOT NULL,        -- first team game he missed in the run
    end_date           TEXT    NOT NULL,        -- last team game he missed in the run
    team_games_missed  INTEGER NOT NULL,        -- team games with box scores in the run
    short              INTEGER NOT NULL,        -- 1: a run of 1-2 games
    reason             TEXT    NOT NULL DEFAULT 'unknown' CHECK (reason IN ('unknown', 'injury')),
    built_at           TEXT    NOT NULL,
    PRIMARY KEY (player_id, season, level, team, start_date)
);

-- One row per player per season per team checked for absences, so seasons with none still show.
CREATE TABLE IF NOT EXISTS player_absence_seasons (
    player_id          INTEGER NOT NULL,
    season             INTEGER NOT NULL,
    level              TEXT    NOT NULL CHECK (level IN ('college')),
    team               TEXT    NOT NULL,
    team_games         INTEGER NOT NULL,        -- team games with box scores that season
    games_played       INTEGER NOT NULL,
    first_game         TEXT    NOT NULL,
    last_game          TEXT    NOT NULL,
    games_after_last   INTEGER NOT NULL,        -- team games after his last appearance: NOT counted as absences
    ended_early        INTEGER NOT NULL,        -- 1: games_after_last > 5
    built_at           TEXT    NOT NULL,
    PRIMARY KEY (player_id, season, level, team)
);

-- Publicly reported injuries, entered by hand from ingest/manual/injuries/*.json (ingest/injuries.py).
-- Every row has a source. player_id is the CBBD athlete id for 'college' and the NBA person id for 'nba'.
CREATE TABLE IF NOT EXISTS injury_history (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id          INTEGER NOT NULL,
    level              TEXT    NOT NULL CHECK (level IN ('college', 'nba')),
    name               TEXT    NOT NULL,
    date               TEXT,                    -- YYYY-MM-DD; NULL when only the season is known
    season             INTEGER,                 -- ending year; required when date is NULL
    body_part          TEXT    NOT NULL,
    injury_type        TEXT    NOT NULL,
    side               TEXT    NOT NULL CHECK (side IN ('L', 'R', 'unknown')),
    surgery            TEXT    NOT NULL CHECK (surgery IN ('yes', 'no', 'unknown')),
    games_missed       INTEGER,                 -- NULL if not reported
    source             TEXT    NOT NULL,        -- URL, or publication and date
    notes              TEXT,
    absence_season     INTEGER,                 -- optional link to the player_absences run it explains
    absence_start_date TEXT,
    source_file        TEXT    NOT NULL,
    loaded_at          TEXT    NOT NULL,
    CHECK (date IS NOT NULL OR season IS NOT NULL),
    UNIQUE (player_id, level, body_part, injury_type, date, season)
);

-- Reinjury flag per person and body part (scoring/reinjury.py). Only body parts with a recorded injury get a
-- row; every other body part is 'none_known', which means nothing is recorded, NOT that he is healthy.
-- subject: 'prospect:<id>' when the player links to a prospect, else 'college:<id>' or 'nba:<id>'.
CREATE TABLE IF NOT EXISTS reinjury_flags (
    subject            TEXT    NOT NULL,
    body_part          TEXT    NOT NULL,
    flag               TEXT    NOT NULL CHECK (flag IN ('major_prior', 'prior')),
    injuries           INTEGER NOT NULL,        -- recorded injuries to that body part
    built_at           TEXT    NOT NULL,
    PRIMARY KEY (subject, body_part)
);

-- One row per subject with any recorded injury: the highest flag and the body parts. No blended number.
CREATE TABLE IF NOT EXISTS reinjury_summary (
    subject            TEXT    NOT NULL PRIMARY KEY,
    highest_flag       TEXT    NOT NULL CHECK (highest_flag IN ('major_prior', 'prior')),
    body_parts         TEXT    NOT NULL,        -- JSON list, sorted
    built_at           TEXT    NOT NULL
);
