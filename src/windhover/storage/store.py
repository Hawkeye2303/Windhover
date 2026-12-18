"""SQLite storage for sessions, runs, sub-areas, own deaths and level-ups.

`save_session()` is idempotent and merges: the live app re-replays the log tail at
every start, so the same runs arrive more than once and must not duplicate.
Identity:
- runs: same instance (area_id, seed) AND overlapping time range. The same instance
  can be revisited as a separate run (portal back after another run, hubs that keep
  their seed), so (area_id, seed) alone is not unique; a partial replay of a run
  always overlaps the stored run.
- sub-areas: (run, area_id, seed). Deaths: (time, character). Level-ups: (time, character, level).
- sessions: start time; a session whose start wasn't seen joins the stored session
  whose time range it continues (open or closed).
- session time (per area category or Activity): replaced on every save; it covers the
  session from its start up to that save.
- follow-ups: runs.follows_run_id links a +1 level run to its setup run (same session).
- league: set when a run is first stored, never by later saves (so a league fixed on the
  Runs page stays fixed); NULL = unknown ("Older").

History import (Settings → History) goes through Rebuild's plan since 1.0.1.38
(`apply_rebuild`: adds and widens, never deletes, never changes a league or run type).
Sessions stored by the old import (until 1.0.1.37: it replaced earlier imported sessions,
which reset leagues set by hand and dropped runs a trimmed Client.txt no longer held) keep
source='import'.

Never stored: chat, IP addresses, other players' names (CLAUDE.md 4b).
"""
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from ..logparser.areas import AreaCategory
from ..tracker.models import (
    Death, EndReason, LevelUpRecord, Run, Session, SubArea, time_bucket,
)

SCHEMA_VERSION = 3
BACKUPS_KEPT = 5

ATTACH_GAP = timedelta(minutes=15)
"""A partial session joins a stored session whose last event is at most this much earlier."""

_SCHEMA = """
CREATE TABLE sessions (
    id            INTEGER PRIMARY KEY,
    started_at    TEXT NOT NULL,
    partial_start INTEGER NOT NULL,
    last_event_at TEXT,
    ended_at      TEXT,
    end_reason    TEXT
);
CREATE INDEX sessions_started ON sessions (started_at);

CREATE TABLE session_time (
    session_id INTEGER NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    category   TEXT NOT NULL,
    seconds    REAL NOT NULL,
    PRIMARY KEY (session_id, category)
);

CREATE TABLE runs (
    id         INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    area_id    TEXT NOT NULL,
    seed       INTEGER NOT NULL,
    run_type   TEXT NOT NULL,
    category   TEXT NOT NULL,
    area_level INTEGER NOT NULL,
    area_name  TEXT,
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    end_reason TEXT,
    seconds    REAL NOT NULL
);
CREATE INDEX runs_instance ON runs (area_id, seed);
CREATE INDEX runs_session ON runs (session_id);
CREATE INDEX runs_type_started ON runs (run_type, started_at);

CREATE TABLE sub_areas (
    id         INTEGER PRIMARY KEY,
    run_id     INTEGER NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    area_id    TEXT NOT NULL,
    seed       INTEGER NOT NULL,
    run_type   TEXT NOT NULL,
    area_level INTEGER NOT NULL,
    area_name  TEXT,
    seconds    REAL NOT NULL,
    UNIQUE (run_id, area_id, seed)
);

CREATE TABLE deaths (
    id         INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    run_id     INTEGER REFERENCES runs (id) ON DELETE SET NULL,
    time       TEXT NOT NULL,
    character  TEXT NOT NULL,
    suicide    INTEGER NOT NULL,
    UNIQUE (time, character)
);

CREATE TABLE level_ups (
    id         INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    run_id     INTEGER REFERENCES runs (id) ON DELETE SET NULL,
    time       TEXT NOT NULL,
    character  TEXT NOT NULL,
    char_class TEXT NOT NULL,
    level      INTEGER NOT NULL,
    UNIQUE (time, character, level)
);
"""


# Schema changes after version 1, applied in order (index 0 takes version 1 to 2).
_MIGRATIONS = (
    """
    ALTER TABLE runs ADD COLUMN follows_run_id INTEGER REFERENCES runs (id) ON DELETE SET NULL;
    CREATE INDEX runs_follows ON runs (follows_run_id);
    ALTER TABLE sessions ADD COLUMN source TEXT NOT NULL DEFAULT 'live';
    """,
    """
    ALTER TABLE runs ADD COLUMN league TEXT;
    CREATE INDEX runs_league ON runs (league, started_at);
    """,
)


_LOOT_SCHEMA = """
CREATE TABLE IF NOT EXISTS loot_items (
    id          INTEGER PRIMARY KEY,
    run_id      INTEGER NOT NULL,
    run_area    TEXT NOT NULL,
    run_seed    INTEGER NOT NULL,
    run_started TEXT NOT NULL,
    added_at    TEXT NOT NULL,
    kind        TEXT NOT NULL,
    name        TEXT NOT NULL,
    base_type   TEXT,
    rarity      TEXT,
    item_text   TEXT,
    amount      REAL NOT NULL,
    price       REAL,
    currency    TEXT,
    rates       TEXT,
    rate_hour   INTEGER,
    value_div   REAL,
    source      TEXT
);
CREATE INDEX IF NOT EXISTS loot_items_run ON loot_items (run_id);
CREATE TABLE IF NOT EXISTS run_costs (
    run_id      INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    run_area    TEXT NOT NULL,
    run_seed    INTEGER NOT NULL,
    run_started TEXT NOT NULL,
    amount      REAL NOT NULL,
    currency    TEXT NOT NULL,
    rates       TEXT,
    rate_hour   INTEGER,
    value_div   REAL,
    set_at      TEXT NOT NULL,
    PRIMARY KEY (run_id, kind)
);
"""
"""Loot per map (v0.51.0, docs/loot.md): the items added in loot mode and each run's
waystone and tablet costs. **Not a schema step** (the maintainer's rule: main must still open the
database): the tables are created on opening, user_version stays 3, and the app on main
(schema 3) ignores tables it doesn't know. No foreign key on purpose: main's history import
deletes its own imported sessions' runs, and a foreign key would make that fail (NO ACTION)
or delete the loot (CASCADE); instead each row keeps its run's area, seed and start, and
`_reattach_loot` puts loot back on its run when the run's id no longer matches (on opening
and after an import). Item text is the game's own copy of the item (no chat, no player
names: a copied item has neither)."""
LOOT_TABLES = ("loot_items", "run_costs")

_CHARACTER_SCHEMA = """
CREATE TABLE IF NOT EXISTS character_levels (
    name_key    TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    char_class  TEXT,
    level       INTEGER,
    level_time  TEXT,
    named_at    TEXT
);
CREATE TABLE IF NOT EXISTS log_scan (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    path        TEXT NOT NULL,
    offset      INTEGER NOT NULL,
    head        TEXT NOT NULL,
    names       TEXT NOT NULL,
    scanned_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS level_chains (
    name_key     TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    char_class   TEXT NOT NULL,
    levels       TEXT NOT NULL,
    sessions     INTEGER NOT NULL,
    last_session TEXT NOT NULL,
    first_at     TEXT NOT NULL,
    last_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS level_chain_point (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    offset      INTEGER NOT NULL,
    session     TEXT NOT NULL
);
"""
"""The character scan (feature/discord-presence, character_scan.py,
docs/discord-presence.md "The character"): each of My characters' latest level and class
from the whole Client.txt and the last time a line named it, and where the scan stopped
(`character_levels`: only My characters). Since feature/char-suggestions also every
level-up name's level chain (`level_chains`: name, class, the levels reached, the game starts
it levelled in, first and last level-up; never chat) and where the chains end
(`level_chain_point`), for Settings → Tracking's "Seen in your log" (the user's decision of
2026-12-18; a name the user hides is deleted from it). Never in an export, the trade log or
a diagnostics copy. Like the loot tables **not a schema step**: created on opening after a
backup of an existing file, user_version stays 3, and the app on main ignores tables it
doesn't know."""
CHARACTER_TABLES = ("character_levels", "log_scan", "level_chains", "level_chain_point")
LOOT_FIELDS = ("kind", "name", "base_type", "rarity", "item_text", "amount", "price",
               "currency", "rates", "rate_hour", "value_div", "source")


RETAGS = (
    ("MapVoidReliquary", "reliquary_vault", "league"),
    ("MapUniqueMerchant03_Raft", "special_area", "league"),     # Moment of Zen
    ("Map_HildaCampsite", "special_area", "league"),            # Hilda's Campsite
    ("MapHideout*_Claimable", "special_area", "league"),        # the claimable hideouts
)
"""Stored runs whose area rule changed (area id as an SQLite GLOB pattern, new run type, new
category), fixed once on opening (v0.38.0, the maintainer's request: the Reliquary Vault was a map,
Map.*; now its own run type in the league category, data/areas.json; v0.39.0, the same for
the "Special area" run type). Not a schema step: the main branch's app
(schema 3) must still open the file; if it stores such a run as a map again, the next start
of this version fixes it again."""

_RETAG_SCRIPT = """
CREATE TEMP TABLE retag_time AS
    SELECT r.session_id AS sid,
           min(sum(r.seconds), coalesce((SELECT t.seconds FROM session_time t
               WHERE t.session_id = r.session_id AND t.category = 'map'), 0)) AS v
    FROM runs r WHERE r.area_id GLOB :area AND r.category = 'map'
    GROUP BY r.session_id;
UPDATE session_time SET seconds = seconds - (SELECT v FROM retag_time WHERE sid = session_id)
    WHERE category = 'map' AND session_id IN (SELECT sid FROM retag_time);
INSERT INTO session_time (session_id, category, seconds)
    SELECT sid, :category, v FROM retag_time WHERE v > 0
    ON CONFLICT (session_id, category) DO UPDATE SET seconds = seconds + excluded.seconds;
DELETE FROM session_time WHERE seconds <= 0;
UPDATE runs SET run_type = :run_type, category = :category
    WHERE area_id GLOB :area AND category = 'map';
DROP TABLE retag_time;
"""
"""A map run's time moves from the session's "map" time to its new category (at most the
session's map time; a run's seconds include its loading and away time, so this is close,
not exact). The session's total stays the same."""


class NewerDatabase(RuntimeError):
    """The database was written by a newer version of this app. It is refused before
    anything opens it for writing, so the file stays exactly as it was (v0.46.4, review
    C-2): only reported, never changed."""

    def __init__(self, path, version: int):
        self.path, self.version = path, version
        super().__init__(
            f"The database {Path(str(path)).name} was written by a newer version of this app "
            f"(database schema {version}; this version knows up to {SCHEMA_VERSION}). "
            "It was not changed. Start the newer version again.")


def _refuse_newer(path: Path) -> None:
    """Raise NewerDatabase if the file's schema is newer. Reads the file's 100-byte header
    directly (SQLite keeps user_version at bytes 60-63): no connection, so no WAL switch, no
    -wal or -shm file, no checkpoint. A schema step still only in the -wal file is caught
    by `_migrate`'s check. Anything else is left to the normal open."""
    try:
        with path.open("rb") as fh:
            header = fh.read(100)
    except OSError:
        return
    if len(header) == 100 and header.startswith(b"SQLite format 3\x00"):
        version = int.from_bytes(header[60:64], "big", signed=True)
        if version > SCHEMA_VERSION:
            raise NewerDatabase(path, version)


class Store:
    def __init__(self, path: Path | str = ":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            if Path(path).is_file():
                _refuse_newer(Path(path))   # before anything could write to it
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys = ON")
            self.db.execute("PRAGMA journal_mode = WAL")
            self._migrate(None if str(path) == ":memory:" else Path(path))
            self.retagged = self._retag(None if str(path) == ":memory:" else Path(path))
            self.loot_tables_added = self._ensure_loot(
                None if str(path) == ":memory:" else Path(path))
            self.loot_reattached = self._reattach_loot()
            self.character_tables_added = self._ensure_character_tables(
                None if str(path) == ":memory:" else Path(path))
        except Exception:
            self.db.close()  # don't leave the file locked (Windows)
            raise
        # Sessions saved through this Store -> db id. Holding the object keeps id() unique.
        self._session_ids: dict[int, tuple[Session, int]] = {}
        self._run_ids: dict[int, tuple[Run, int]] = {}
        self.edits = 0
        """Changes made by the user's actions (Set league, a history import, Rebuild's
        Apply), counted so the start's catch-up offers Undo only while there were none
        since (v0.50.0)."""

    def close(self) -> None:
        self.db.close()

    def restore(self, backup: Path) -> None:
        """Put the whole database back to a backup (Store.backup's copy), in place through
        SQLite's online backup, so this connection stays open and WAL stays consistent.
        The caller makes a backup of the current state first and restarts live tracking
        afterwards (its tracker still holds the replaced data)."""
        source = sqlite3.connect(f"file:{Path(backup).as_posix()}?mode=ro", uri=True)
        try:
            source.backup(self.db)
        finally:
            source.close()
        self._session_ids.clear()
        self._run_ids.clear()

    def _migrate(self, path: Path | None) -> None:
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        self._was_new = version == 0
        if version > SCHEMA_VERSION:
            raise NewerDatabase(":memory:" if path is None else path, version)
        self._backed_up = False
        if path is not None and 0 < version < SCHEMA_VERSION:
            self.backup(path.parent / "backups")   # before changing an existing database
            self._backed_up = True
        if version == 0:
            self.db.executescript(f"BEGIN; {_SCHEMA} PRAGMA user_version = 1; COMMIT;")
            version = 1
        for to_version, script in enumerate(_MIGRATIONS[version - 1:], start=version + 1):
            self.db.executescript(f"BEGIN; {script} PRAGMA user_version = {to_version}; COMMIT;")

    def _retag(self, path: Path | None) -> int:
        """RETAGS on stored runs still filed as maps; backs the file up first if any are.
        Returns how many runs changed (0 on every later start: one quick indexed count)."""
        todo = [(area, run_type, category) for area, run_type, category in RETAGS
                if self.db.execute("SELECT count(*) FROM runs WHERE area_id GLOB ? AND "
                                   "category = 'map'", (area,)).fetchone()[0]]
        if not todo:
            return 0
        if path is not None:
            self.backup(path.parent / "backups")   # before changing stored history
            self._backed_up = True
        n = 0
        with self.db:
            for area, run_type, category in todo:
                n += self.db.execute("SELECT count(*) FROM runs WHERE area_id GLOB ? AND "
                                     "category = 'map'", (area,)).fetchone()[0]
                for statement in filter(str.strip, _RETAG_SCRIPT.split(";")):
                    self.db.execute(statement, {"area": area, "run_type": run_type,
                                                "category": category})
        return n

    def _ensure_loot(self, path: Path | None) -> bool:
        """The loot tables (v0.51.0), created once; an existing database file is backed up
        first (the data-format rule of 2026-12-09). Not a schema step: user_version stays
        SCHEMA_VERSION, so the app on main still opens the file. True if they were made now."""
        have = {r[0] for r in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN (?, ?)",
            LOOT_TABLES)}
        if have == set(LOOT_TABLES):
            return False
        if path is not None and not self._was_new and not self._backed_up:
            self.backup(path.parent / "backups")   # before the first loot table is added
            self._backed_up = True   # one backup for this opening (the character tables)
        self.db.executescript(f"BEGIN; {_LOOT_SCHEMA} COMMIT;")
        return True

    def _ensure_character_tables(self, path: Path | None) -> bool:
        """The character scan's tables, created once (the level chains' two later, on a file
        that has the first two); an existing database file is backed up first. Not a schema
        step (main still opens the file). True if made now."""
        have = {r[0] for r in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN (?, ?, ?, ?)",
            CHARACTER_TABLES)}
        if have == set(CHARACTER_TABLES):
            return False
        if path is not None and not self._was_new and not self._backed_up:
            self.backup(path.parent / "backups")   # before the first character table
            self._backed_up = True
        self.db.executescript(f"BEGIN; {_CHARACTER_SCHEMA} COMMIT;")
        return True

    def _reattach_loot(self) -> int:
        """Loot and costs whose run id no longer names their run (main's history import
        deleted and re-inserted imported runs, and SQLite may give a new run an old id):
        put back on the stored run of the same area and seed that holds their run's start.
        Rows whose run is gone for good are kept as they are. Returns how many moved; on a
        normal start one quick query that finds nothing."""
        moved = 0
        for table, key in (("loot_items", "id"), ("run_costs", "rowid")):
            lost = self.db.execute(
                f"SELECT l.{key} AS k, l.run_area, l.run_seed, l.run_started FROM {table} l"
                " LEFT JOIN runs r ON r.id = l.run_id"
                " WHERE r.id IS NULL OR r.area_id != l.run_area OR r.seed != l.run_seed"
            ).fetchall()
            for row in lost:
                run = self.db.execute(
                    "SELECT id, started_at FROM runs WHERE area_id = :area AND seed = :seed"
                    " AND started_at <= :start AND coalesce(ended_at, '9999') >= :start "
                    "ORDER BY started_at DESC LIMIT 1",
                    {"area": row["run_area"], "seed": row["run_seed"],
                     "start": row["run_started"]}).fetchone()
                if run is None:
                    continue
                try:
                    with self.db:
                        self.db.execute(f"UPDATE {table} SET run_id = ? WHERE {key} = ?",
                                        (run["id"], row["k"]))
                except sqlite3.IntegrityError:   # that run already has this cost: keep both apart
                    continue
                moved += 1
        return moved

    def backup(self, folder: Path, prefix: str = "windhover") -> Path:
        """Copy the whole database to folder/<prefix>-<time>.db (SQLite's online backup,
        consistent even while in use). Keeps the newest BACKUPS_KEPT copies of that prefix
        (Undo's "before-undo" copies are a prefix of their own, v0.50.0)."""
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{prefix}-{datetime.now():%Y%m%d-%H%M%S}.db"
        n = 1
        while target.exists():
            n += 1
            target = folder / f"{prefix}-{datetime.now():%Y%m%d-%H%M%S}-{n}.db"
        copy = sqlite3.connect(str(target))
        try:
            self.db.backup(copy)
        finally:
            copy.close()
        for old in sorted(folder.glob(f"{prefix}-*.db"))[:-BACKUPS_KEPT]:
            old.unlink()
        return target

    # ---- writing ----

    def save_session(self, session: Session, seconds_by_category: Mapping | None = None) -> int:
        """Insert or merge a session and everything in it. Returns its database id.

        `seconds_by_category` (default: the session's own) replaces the stored time per
        bucket: pass the live totals including the ongoing visit, so the stored time always
        covers the session up to the save.
        """
        times = session.seconds_by_category if seconds_by_category is None else seconds_by_category
        with self.db:
            sid = self._upsert_session(session)
            self.db.execute("DELETE FROM session_time WHERE session_id = ?", (sid,))
            self.db.executemany(
                "INSERT INTO session_time (session_id, category, seconds) VALUES (?, ?, ?)",
                [(sid, str(bucket), seconds) for bucket, seconds in times.items() if seconds > 0])
            run_ids = {run.run_id: self._upsert_run(sid, run) for run in session.runs}
            self._link_follow_ups(session.runs, run_ids)
            for d in session.deaths:
                self.db.execute(
                    "INSERT OR IGNORE INTO deaths (session_id, run_id, time, character, suicide) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (sid, run_ids.get(d.run_id), _ts(d.time), d.name, int(d.suicide)))
            for lv in session.level_ups:
                self.db.execute(
                    "INSERT OR IGNORE INTO level_ups "
                    "(session_id, run_id, time, character, char_class, level) VALUES (?, ?, ?, ?, ?, ?)",
                    (sid, run_ids.get(lv.run_id), _ts(lv.time), lv.name, lv.char_class, lv.level))
        return sid

    def split_session(self, old: Session, new: Session,
                      new_times: Mapping | None = None) -> tuple[int, int]:
        """Restart session (v0.78.0, Tracker.restart_session): store the ended `old` session
        as it is now, add `new` as its own session and move into it the runs it took over (a
        map in progress) with their deaths and level-ups, and the old session's deaths and
        level-ups from the new one's start on. Rows are moved, never copied or deleted (the
        loot and costs of a moved run go with it: they hang on the run's id). No format
        change: the same tables and columns. Returns (old id, new id)."""
        moved = [i for r in new.runs if (i := self._find_run(r)) is not None]
        old_id = self.save_session(old)
        with self.db:
            new_id = self.db.execute(
                "INSERT INTO sessions (started_at, partial_start) VALUES (?, ?)",
                (_ts(new.started_at), int(new.partial_start))).lastrowid
            self._session_ids[id(new)] = (new, new_id)
            for run_id in moved:
                self.db.execute("UPDATE runs SET session_id = ? WHERE id = ?", (new_id, run_id))
            for table in ("deaths", "level_ups"):
                self.db.executemany(f"UPDATE {table} SET session_id = ? WHERE run_id = ?",
                                    [(new_id, run_id) for run_id in moved])
                self.db.execute(f"UPDATE {table} SET session_id = ? WHERE session_id = ?"
                                " AND time >= ?", (new_id, old_id, _ts(new.started_at)))
        self.save_session(new, new_times)
        return old_id, new_id

    def _link_follow_ups(self, runs: Iterable[Run], run_ids: Mapping[int, int]) -> None:
        """Store each follow-up's link to its setup run (only if the setup is stored too)."""
        self.db.executemany(
            "UPDATE runs SET follows_run_id = ? WHERE id = ?",
            [(run_ids[r.follows_run_id], run_ids[r.run_id]) for r in runs
             if r.follows_run_id in run_ids])

    def _upsert_session(self, s: Session) -> int:
        cached = self._session_ids.get(id(s))
        sid = cached[1] if cached and cached[0] is s else self._find_session(s)
        if sid is None:
            sid = self.db.execute(
                "INSERT INTO sessions (started_at, partial_start) VALUES (?, ?)",
                (_ts(s.started_at), int(s.partial_start))).lastrowid
            self._close_stale_sessions(except_id=sid)
        self.db.execute(
            "UPDATE sessions SET started_at = min(started_at, :started), "
            "partial_start = min(partial_start, :partial), "
            "last_event_at = max(coalesce(last_event_at, :last), coalesce(:last, last_event_at)), "
            "ended_at = :ended, end_reason = :reason,"
            " source = 'live' WHERE id = :id",   # tracked live
            {"started": _ts(s.started_at), "partial": int(s.partial_start),
             "last": _ts(s.last_event_at), "ended": _ts(s.ended_at),
             "reason": _str(s.end_reason), "id": sid})
        self._session_ids[id(s)] = (s, sid)
        return sid

    def _find_session(self, s: Session) -> int | None:
        if not s.partial_start:
            row = self.db.execute("SELECT id FROM sessions WHERE started_at = ? AND partial_start = 0",
                                  (_ts(s.started_at),)).fetchone()
            return row["id"] if row else None
        # Start not seen: join the latest stored session this one continues.
        row = self.db.execute(
            "SELECT id FROM sessions WHERE started_at <= :start"
            " AND coalesce(last_event_at, started_at) >= :earliest "
            "ORDER BY started_at DESC LIMIT 1",
            {"start": _ts(s.started_at), "earliest": _ts(s.started_at - ATTACH_GAP)}).fetchone()
        return row["id"] if row else None

    def _close_stale_sessions(self, except_id: int) -> None:
        """Older sessions still open never saw their end: close them at their last event."""
        self.db.execute(
            "UPDATE sessions SET ended_at = coalesce(last_event_at, started_at), end_reason = ? "
            "WHERE ended_at IS NULL AND id != ?", (str(EndReason.UNKNOWN), except_id))
        self.db.execute(
            "UPDATE runs SET end_reason = ?, ended_at = coalesce(ended_at,"
            " (SELECT coalesce(last_event_at, started_at) FROM sessions WHERE id = runs.session_id)) "
            "WHERE end_reason IS NULL AND session_id != ?", (str(EndReason.UNKNOWN), except_id))

    def _find_run(self, r: Run) -> int | None:
        cached = self._run_ids.get(id(r))
        if cached and cached[0] is r:
            return cached[1]
        row = self.db.execute(
            "SELECT id FROM runs WHERE area_id = :area AND seed = :seed"
            " AND started_at <= coalesce(:end, '9999') AND coalesce(ended_at, '9999') >= :start "
            "ORDER BY started_at DESC LIMIT 1",
            {"area": r.area_id, "seed": r.seed, "start": _ts(r.started_at),
             "end": _ts(r.ended_at)}).fetchone()
        return row["id"] if row else None

    def _upsert_run(self, sid: int, r: Run) -> int:
        values = {"sid": sid, "area": r.area_id, "seed": r.seed, "type": r.run_type,
                  "cat": str(r.category), "level": r.area_level, "name": r.area_name,
                  "start": _ts(r.started_at), "end": _ts(r.ended_at),
                  "reason": _str(r.end_reason), "secs": r.seconds, "league": r.league}
        run_id = self._find_run(r)
        if run_id is None:
            run_id = self.db.execute(
                "INSERT INTO runs (session_id, area_id, seed, run_type, category, area_level,"
                " area_name, started_at, ended_at, end_reason, seconds, league) VALUES"
                " (:sid, :area, :seed, :type, :cat, :level, :name, :start, :end, :reason, :secs,"
                " :league)",
                values).lastrowid
        else:
            self.db.execute(
                "UPDATE runs SET run_type = :type, category = :cat, area_level = :level,"
                " area_name = coalesce(:name, area_name), started_at = min(started_at, :start),"
                # a stored End map is never overwritten (review C-3, v0.76.4): SQLite reads
                # the old row on the right, so all three keep the manual end together
                " ended_at = CASE WHEN end_reason = :manual THEN ended_at ELSE :end END,"
                " seconds = CASE WHEN end_reason = :manual THEN seconds"
                " ELSE max(seconds, :secs) END,"
                " end_reason = CASE WHEN end_reason = :manual THEN end_reason ELSE :reason END "
                "WHERE id = :id", values | {"id": run_id, "manual": str(EndReason.MANUAL)})
        self._run_ids[id(r)] = (r, run_id)
        for sub in r.sub_areas.values():
            self.db.execute(
                "INSERT INTO sub_areas (run_id, area_id, seed, run_type, area_level, area_name, seconds)"
                " VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (run_id, area_id, seed) DO UPDATE SET"
                " area_name = coalesce(excluded.area_name, area_name),"
                " seconds = max(seconds, excluded.seconds)",
                (run_id, sub.area_id, sub.seed, sub.run_type, sub.area_level, sub.area_name,
                 sub.seconds))
        return run_id

    # ---- rebuild from Client.txt (the Runs page, v0.49.0; rebuild.py) ----

    def rebuild_view(self, start: datetime, end: datetime):
        """What is stored around start..end for the rebuild's plan: the sessions overlapping
        it (with their counted time), the runs overlapping it or in those sessions (with
        their league areas' time) and the own deaths in it. Reads only; a few indexed
        queries."""
        from ..rebuild import Stored, StoredRun, StoredSession
        lo, hi = _ts(start), _ts(end)
        sessions = [StoredSession(
            r["id"], _dt(r["started_at"]), _dt(r["ended_at"]), _dt(r["last_event_at"]),
            r["end_reason"], bool(r["partial_start"]), r["counted"])
            for r in self.db.execute(
                "SELECT s.*, (SELECT coalesce(sum(seconds), 0) FROM session_time"
                " WHERE session_id = s.id) AS counted FROM sessions s"
                " WHERE s.started_at <= :hi"
                " AND (s.ended_at IS NULL OR coalesce(s.ended_at, s.last_event_at) >= :lo)"
                " ORDER BY s.started_at", {"lo": lo, "hi": hi})]
        ids = [s.id for s in sessions]
        marks = ",".join("?" * len(ids)) or "NULL"
        rows = self.db.execute(
            "SELECT * FROM runs WHERE (started_at <= ? AND coalesce(ended_at, '9999') >= ?)"
            f" OR session_id IN ({marks}) ORDER BY started_at", (hi, lo, *ids)).fetchall()
        runs = []
        for r in rows:
            run = StoredRun(r["id"], r["session_id"], r["area_id"], r["seed"], r["run_type"],
                            r["area_level"], r["area_name"], _dt(r["started_at"]),
                            _dt(r["ended_at"]), r["end_reason"], r["seconds"],
                            r["follows_run_id"], r["league"])
            for sub in self.sub_areas(r["id"]):
                run.sub_areas[(sub["area_id"], sub["seed"])] = sub["seconds"]
                run.sub_types.append(sub["run_type"])
            runs.append(run)
        deaths = frozenset((_dt(d["time"]), d["character"]) for d in self.db.execute(
            "SELECT time, character FROM deaths WHERE time >= ? AND time <= ?",
            (_ts(start - timedelta(days=2)), _ts(end + timedelta(days=2)))))
        return Stored(sessions, runs, deaths)

    def apply_rebuild(self, plan) -> tuple[int, int]:
        """Write a rebuild plan (rebuild.make_plan) in one transaction: new sessions, stored
        sessions widened (their time added to), runs added, runs corrected (only widened:
        an earlier start, more time, the end found, league areas, the name, setup links,
        deaths); never a deletion, a league or a run type. New sessions are marked 'live',
        so a later history import never replaces them. Returns (runs added, corrected)."""
        unknown = str(EndReason.UNKNOWN)
        self.edits += 1
        with self.db:
            sids: dict[int, int] = {}            # id(SessionChange) -> session id
            for change in plan.sessions:
                if change.stored_id is None:
                    sid = self.db.execute(
                        "INSERT INTO sessions (started_at, partial_start, last_event_at, ended_at,"
                        " end_reason, source) VALUES (?, ?, ?, ?, ?, 'live')",
                        (_ts(change.started_at), int(change.partial_start),
                         _ts(change.last_event_at), _ts(change.ended_at),
                         change.end_reason or unknown)).lastrowid
                else:
                    sid = change.stored_id
                    self.db.execute(
                        "UPDATE sessions SET started_at = min(started_at, :start),"
                        " partial_start = min(partial_start, :partial),"
                        " last_event_at = max(coalesce(last_event_at, :last), coalesce(:last,"
                        " last_event_at)), ended_at = coalesce(:ended, ended_at),"
                        " end_reason = coalesce(:reason, end_reason) WHERE id = :id",
                        {"start": _ts(change.started_at), "partial": int(change.partial_start),
                         "last": _ts(change.last_event_at), "ended": _ts(change.ended_at),
                         "reason": change.end_reason, "id": sid})
                self.db.executemany(
                    "INSERT INTO session_time (session_id, category, seconds) VALUES (?, ?, ?)"
                    " ON CONFLICT (session_id, category) DO UPDATE SET"
                    " seconds = seconds + excluded.seconds",
                    [(sid, str(b), s) for b, s in change.seconds.items() if s > 0])
                sids[id(change)] = sid
            ids: dict[int, int] = {c.run.run_id: c.stored.id for c in plan.same + plan.correct}
            for c in sorted(plan.add, key=lambda c: c.run.started_at):
                r = c.run
                sid = sids[id(c.session)] if not isinstance(c.session, int) else c.session
                ids[r.run_id] = self.db.execute(
                    "INSERT INTO runs (session_id, area_id, seed, run_type, category, area_level,"
                    " area_name, started_at, ended_at, end_reason, seconds, league)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (sid, r.area_id, r.seed, r.run_type, str(r.category), r.area_level,
                     r.area_name, _ts(r.started_at), _ts(r.ended_at or r.last_seen),
                     _str(r.end_reason) or unknown, r.seconds, r.league)).lastrowid
                self._rebuild_sub_areas(ids[r.run_id], r)
            for c in plan.correct:
                r, s = c.run, c.stored
                fixes = set(c.fixes)
                self.db.execute(
                    "UPDATE runs SET"
                    " started_at = CASE WHEN :start_fix THEN min(started_at, :start)"
                    "   ELSE started_at END,"
                    " seconds = CASE WHEN :time THEN max(seconds, :secs) ELSE seconds END,"
                    " area_name = coalesce(area_name, :name),"
                    " ended_at = CASE WHEN :widen THEN max(coalesce(ended_at, :end), :end)"
                    "   ELSE ended_at END,"
                    " end_reason = CASE WHEN :found THEN :reason ELSE end_reason END"
                    " WHERE id = :id",
                    {"start_fix": "start" in fixes, "start": _ts(r.started_at),
                     "time": "time" in fixes, "secs": r.seconds, "name": r.area_name,
                     "widen": bool({"time", "end", "start"} & fixes),
                     "end": _ts(r.ended_at or r.last_seen), "found": "end" in fixes,
                     "reason": _str(r.end_reason), "id": s.id})
                if "league areas" in fixes:
                    self._rebuild_sub_areas(s.id, r)
            self.db.executemany(
                "UPDATE runs SET follows_run_id = ? WHERE id = ? AND follows_run_id IS NULL",
                [(ids[setup], ids[follow]) for follow, setup in plan.links
                 if setup in ids and follow in ids])
            # own deaths and level-ups (the tracker keeps only "My characters"): never others'
            events = [(c.stored.session_id if c.stored else
                       (c.session if isinstance(c.session, int) else sids[id(c.session)]),
                       c.deaths, c.level_ups) for c in plan.add + plan.correct]
            events += [(sids[id(s)], s.deaths, s.level_ups) for s in plan.sessions]
            for sid, deaths, level_ups in events:
                self.db.executemany(
                    "INSERT OR IGNORE INTO deaths (session_id, run_id, time, character, suicide)"
                    " VALUES (?, ?, ?, ?, ?)",
                    [(sid, ids.get(d.run_id), _ts(d.time), d.name, int(d.suicide)) for d in deaths])
                self.db.executemany(
                    "INSERT OR IGNORE INTO level_ups (session_id, run_id, time, character,"
                    " char_class, level) VALUES (?, ?, ?, ?, ?, ?)",
                    [(sid, ids.get(lv.run_id), _ts(lv.time), lv.name, lv.char_class, lv.level)
                     for lv in level_ups])
        return len(plan.add), len(plan.correct)

    def _rebuild_sub_areas(self, run_id: int, r: Run) -> None:
        self.db.executemany(
            "INSERT INTO sub_areas (run_id, area_id, seed, run_type, area_level, area_name, seconds)"
            " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (run_id, area_id, seed) DO UPDATE SET"
            " area_name = coalesce(area_name, excluded.area_name),"
            " seconds = max(seconds, excluded.seconds)",
            [(run_id, sub.area_id, sub.seed, sub.run_type, sub.area_level, sub.area_name,
              sub.seconds) for sub in r.sub_areas.values()])

    # ---- continuing a stored session (overlay restarted mid-session) ----

    def find_session_id(self, session: Session) -> int | None:
        """The stored session this one would be saved into, without saving anything."""
        cached = self._session_ids.get(id(session))
        return cached[1] if cached and cached[0] is session else self._find_session(session)

    def load_session(self, session_id: int) -> Session:
        """A stored session as tracker objects (run ids are database ids)."""
        row = self.db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        session = Session(started_at=_dt(row["started_at"]), partial_start=bool(row["partial_start"]),
                          last_event_at=_dt(row["last_event_at"]))
        for r in self.db.execute("SELECT * FROM runs WHERE session_id = ? ORDER BY started_at",
                                 (session_id,)):
            run = Run(r["id"], r["run_type"], AreaCategory(r["category"]), r["area_id"],
                      r["area_level"], r["seed"], _dt(r["started_at"]), area_name=r["area_name"],
                      ended_at=_dt(r["ended_at"]),
                      end_reason=EndReason(r["end_reason"]) if r["end_reason"] else None,
                      seconds=r["seconds"], follows_run_id=r["follows_run_id"],
                      league=r["league"])
            run.last_seen = run.ended_at
            for sub in self.sub_areas(r["id"]):
                run.sub_areas[(sub["area_id"], sub["seed"])] = SubArea(
                    sub["area_id"], sub["seed"], sub["area_level"], sub["run_type"],
                    sub["area_name"], sub["seconds"])
            session.runs.append(run)
        for d in self.deaths(session_id):
            session.deaths.append(Death(_dt(d["time"]), d["character"], bool(d["suicide"]), d["run_id"]))
        for lv in self.level_ups(session_id):
            session.level_ups.append(LevelUpRecord(_dt(lv["time"]), lv["character"],
                                                   lv["char_class"], lv["level"], lv["run_id"]))
        runs_by_id = {run.run_id: run for run in session.runs}
        for d in session.deaths:
            if d.run_id in runs_by_id:
                runs_by_id[d.run_id].deaths += 1
        for bucket, seconds in self.session_time(session_id).items():
            session.seconds_by_category[time_bucket(bucket)] = seconds
        return session

    # ---- reading ----

    def sessions(self, limit: int = 50) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM sessions ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()

    def latest_session(self) -> sqlite3.Row | None:
        """The most recent stored session with its number of maps (one small query)."""
        return self.db.execute(
            "SELECT s.*, (SELECT count(*) FROM runs WHERE session_id = s.id AND run_type = 'map')"
            " AS maps FROM sessions s ORDER BY s.started_at DESC LIMIT 1").fetchone()

    def session_time(self, session_id: int) -> dict[str, float]:
        rows = self.db.execute("SELECT category, seconds FROM session_time WHERE session_id = ?",
                               (session_id,))
        return {r["category"]: r["seconds"] for r in rows}

    def map_ids(self) -> set[str]:
        """Every area id stored as a map run (the Diagnostics list's "new map", v0.71.1)."""
        return {r[0] for r in self.db.execute(
            "SELECT DISTINCT area_id FROM runs WHERE run_type = 'map'")}

    def runs(self, session_id: int) -> list[sqlite3.Row]:
        """Runs of a session in start order, with sub-area time and own deaths per run."""
        return self.db.execute(
            "SELECT r.*,"
            " (SELECT coalesce(sum(seconds), 0) FROM sub_areas WHERE run_id = r.id) AS sub_area_seconds,"
            " (SELECT count(*) FROM deaths WHERE run_id = r.id) AS deaths "
            "FROM runs r WHERE session_id = ? ORDER BY started_at", (session_id,)).fetchall()

    def recent_runs(self, limit: int = 500, offset: int = 0, run_type: str | None = None, *,
                    session_id: int | None = None, exclude_session: int | None = None,
                    league: str | None = None) -> list[sqlite3.Row]:
        """Runs newest first, with sub-area count/time/types and own deaths.

        Optionally only one run type, only one session's runs, or all but one session's,
        and only one league (league="" = runs without a league; None = all leagues).
        limit=-1: no limit.
        """
        conditions = [c for c, on in (("r.run_type = :type", run_type),
                                      ("r.session_id = :sid", session_id is not None),
                                      ("r.session_id != :exclude", exclude_session is not None),
                                      (_LEAGUE_IS, league is not None))
                      if on]
        where = f"WHERE {' AND '.join(conditions)} " if conditions else ""
        return self.db.execute(
            "SELECT r.*,"
            " (SELECT count(*) FROM sub_areas WHERE run_id = r.id) AS sub_area_count,"
            " (SELECT coalesce(sum(seconds), 0) FROM sub_areas WHERE run_id = r.id) AS sub_area_seconds,"
            " (SELECT group_concat(run_type) FROM sub_areas WHERE run_id = r.id) AS sub_area_types,"
            " (SELECT count(*) FROM deaths WHERE run_id = r.id) AS deaths,"
            " (SELECT id FROM runs f WHERE f.follows_run_id = r.id LIMIT 1) AS follow_up_id "
            f"FROM runs r {where}ORDER BY r.started_at DESC, r.id DESC LIMIT :limit OFFSET :offset",
            {"type": run_type, "sid": session_id, "exclude": exclude_session,
             "league": league, "limit": limit, "offset": offset}).fetchall()

    def run_types(self, league: str | None = None) -> list[tuple[str, int]]:
        """(run_type, number of runs), most common first; optionally within one league
        (as in recent_runs)."""
        where = f"WHERE {_LEAGUE_IS.replace('r.', '')} " if league is not None else ""
        rows = self.db.execute(f"SELECT run_type, count(*) AS n FROM runs {where}"
                               "GROUP BY run_type ORDER BY n DESC, run_type", {"league": league})
        return [(r["run_type"], r["n"]) for r in rows]

    def run_leagues(self) -> list[tuple[str | None, int]]:
        """(league, number of runs) for every league runs are tagged with; None = untagged."""
        rows = self.db.execute("SELECT league, count(*) AS n FROM runs GROUP BY league "
                               "ORDER BY max(started_at) DESC")
        return [(r["league"], r["n"]) for r in rows]

    def set_league(self, run_ids: Iterable[int], league: str | None) -> int:
        """Re-tag runs (the Runs page's right-click "Set league"); None = no league. Returns how many."""
        ids = [(league, int(i)) for i in run_ids]
        self.edits += 1
        with self.db:
            self.db.executemany("UPDATE runs SET league = ? WHERE id = ?", ids)
        return len(ids)

    # ---- loot per map (v0.51.0, docs/loot.md) ----

    def run_id_of(self, run: Run) -> int | None:
        """The stored id of a run the tracker holds (after a save), else None."""
        return self._find_run(run)

    def run_row(self, run_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM runs WHERE id = ?", (int(run_id),)).fetchone()

    def _run_key(self, run_id: int) -> dict:
        row = self.run_row(run_id)
        if row is None:
            raise KeyError(f"no stored run {run_id}")
        return {"run_id": int(run_id), "run_area": row["area_id"], "run_seed": row["seed"],
                "run_started": row["started_at"]}

    def add_loot(self, run_id: int, **values) -> int:
        """Store one loot item on a run (values: LOOT_FIELDS; kind, name and amount are
        needed). Returns its id."""
        row = self._run_key(run_id) | {k: values.get(k) for k in LOOT_FIELDS}
        row["added_at"] = _ts(values.get("added_at") or datetime.now().replace(microsecond=0))
        self.edits += 1
        with self.db:
            return self.db.execute(
                f"INSERT INTO loot_items (run_id, run_area, run_seed, run_started, added_at, "
                f"{', '.join(LOOT_FIELDS)}) VALUES (:run_id, :run_area, :run_seed, "
                f":run_started, :added_at, {', '.join(':' + f for f in LOOT_FIELDS)})",
                row).lastrowid

    def loot(self, run_id: int) -> list[sqlite3.Row]:
        """A run's loot in the order it was added."""
        return self.db.execute("SELECT * FROM loot_items WHERE run_id = ? ORDER BY id",
                               (int(run_id),)).fetchall()

    def loot_item(self, item_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM loot_items WHERE id = ?",
                               (int(item_id),)).fetchone()

    def update_loot(self, item_id: int, **changes) -> None:
        """Change stored fields of one item (amount, price, currency, value_div, rates…)."""
        bad = set(changes) - set(LOOT_FIELDS)
        if bad:
            raise ValueError(f"not a loot field: {sorted(bad)}")
        if not changes:
            return
        self.edits += 1
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        with self.db:
            self.db.execute(f"UPDATE loot_items SET {sets} WHERE id = :id",
                            changes | {"id": int(item_id)})

    def remove_loot(self, ids: Iterable[int]) -> list[dict]:
        """Delete loot items; returns them whole, so Undo can put them back as they were."""
        ids = [int(i) for i in ids]
        rows = [dict(r) for r in self.db.execute(
            f"SELECT * FROM loot_items WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id",
            ids)] if ids else []
        if rows:
            self.edits += 1
            with self.db:
                self.db.executemany("DELETE FROM loot_items WHERE id = ?", [(r["id"],) for r in rows])
        return rows

    def restore_loot(self, rows: Iterable[Mapping]) -> int:
        """Put removed items back with their own ids and values (Undo)."""
        rows = [dict(r) for r in rows]
        if not rows:
            return 0
        self.edits += 1
        columns = list(rows[0])
        with self.db:
            self.db.executemany(
                f"INSERT OR REPLACE INTO loot_items ({', '.join(columns)}) VALUES "
                f"({', '.join(':' + c for c in columns)})", rows)
        self._reattach_loot()   # their run may have a new id since (it never has today)
        return len(rows)

    def move_loot(self, ids: Iterable[int], run_id: int) -> int:
        """Move loot items to another stored run (their values stay as they are)."""
        key = self._run_key(run_id)
        ids = [int(i) for i in ids]
        self.edits += 1
        with self.db:
            self.db.executemany(
                "UPDATE loot_items SET run_id = :run_id, run_area = :run_area, "
                "run_seed = :run_seed, run_started = :run_started WHERE id = :id",
                [key | {"id": i} for i in ids])
        return len(ids)

    def set_cost(self, run_id: int, kind: str, *, amount: float, currency: str,
                 rates: str | None, rate_hour: int | None, value_div: float | None) -> None:
        """A run's waystone, tablets or other cost (replaces the one stored)."""
        row = self._run_key(run_id) | {"kind": kind, "amount": amount, "currency": currency,
                                       "rates": rates, "rate_hour": rate_hour,
                                       "value_div": value_div,
                                       "set_at": _ts(datetime.now().replace(microsecond=0))}
        self.edits += 1
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO run_costs (run_id, kind, run_area, run_seed, "
                "run_started, amount, currency, rates, rate_hour, value_div, set_at) VALUES "
                "(:run_id, :kind, :run_area, :run_seed, :run_started, :amount, :currency, "
                ":rates, :rate_hour, :value_div, :set_at)", row)

    def clear_cost(self, run_id: int, kind: str) -> dict | None:
        old = self.db.execute("SELECT * FROM run_costs WHERE run_id = ? AND kind = ?",
                              (int(run_id), kind)).fetchone()
        if old is None:
            return None
        self.edits += 1
        with self.db:
            self.db.execute("DELETE FROM run_costs WHERE run_id = ? AND kind = ?",
                            (int(run_id), kind))
        return dict(old)

    def last_costs(self, other_than: int) -> tuple[sqlite3.Row, dict] | None:
        """The latest other run with costs (by its start): (its run row, its costs), for
        the overlay's Costs window (v0.54.0); None without one."""
        found = self.db.execute(
            "SELECT c.run_id FROM run_costs c JOIN runs r ON r.id = c.run_id "
            "WHERE c.run_id != ? ORDER BY r.started_at DESC, r.id DESC LIMIT 1",
            (int(other_than),)).fetchone()
        if found is None:
            return None
        return self.run_row(found[0]), self.costs(found[0])

    def costs(self, run_id: int) -> dict[str, sqlite3.Row]:
        return {r["kind"]: r for r in self.db.execute(
            "SELECT * FROM run_costs WHERE run_id = ?", (int(run_id),))}

    def loot_totals(self, *, run_ids: Iterable[int] | None = None,
                    league: str | None = None, session_id: int | None = None,
                    run_type: str | None = None) -> dict[int, tuple[float, int, int, float | None]]:
        """Per run with loot or costs: (sum of the items' stored values, None without
        items; items; items without a value; sum of its costs' stored values or None).
        Optionally only some runs, one league ("" = none), one session or one run type (as
        in recent_runs). v0.52.0: a run with costs and no loot counts too."""
        conditions = ["(li.run_id IS NOT NULL OR rc.run_id IS NOT NULL)"]
        conditions += [c for c, on in (("r.run_type = :type", run_type),
                                       ("r.session_id = :sid", session_id is not None),
                                       (_LEAGUE_IS, league is not None)) if on]
        ids = None if run_ids is None else [int(i) for i in run_ids]
        if ids is not None:
            if not ids:
                return {}
            conditions.append(f"r.id IN ({','.join(str(i) for i in ids)})")
        params = {"type": run_type, "sid": session_id, "league": league}
        rows = self.db.execute(
            "SELECT r.id AS run_id, li.loot, coalesce(li.n, 0) AS n,"
            " coalesce(li.unpriced, 0) AS unpriced, rc.costs FROM runs r"
            " LEFT JOIN (SELECT run_id, coalesce(sum(value_div), 0) AS loot, count(*) AS n,"
            "  sum(value_div IS NULL) AS unpriced FROM loot_items GROUP BY run_id) li"
            "  ON li.run_id = r.id"
            " LEFT JOIN (SELECT run_id, sum(value_div) AS costs FROM run_costs"
            "  GROUP BY run_id) rc ON rc.run_id = r.id"
            f" WHERE {' AND '.join(conditions)}", params)
        return {r["run_id"]: (r["loot"], r["n"], r["unpriced"], r["costs"]) for r in rows}

    def sub_areas(self, run_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM sub_areas WHERE run_id = ? ORDER BY id",
                               (run_id,)).fetchall()

    def deaths(self, session_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM deaths WHERE session_id = ? ORDER BY time",
                               (session_id,)).fetchall()

    def level_ups(self, session_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM level_ups WHERE session_id = ? ORDER BY time",
                               (session_id,)).fetchall()

    def last_level_ups(self, characters: Iterable[str]) -> dict[str, LevelUpRecord]:
        """Each of `characters`' latest stored level-up (names as in My characters, any case),
        keyed by the casefolded name; a character without one is left out. Discord Rich
        Presence's level and class per character (docs/discord-presence.md): history imported
        or rebuilt from Client.txt counts too. Read-only."""
        names = {name.casefold() for name in characters}
        found: dict[str, LevelUpRecord] = {}
        if not names:
            return found
        for row in self.db.execute("SELECT time, character, char_class, level FROM level_ups "
                                   "ORDER BY time DESC, id DESC"):
            key = row["character"].casefold()
            if key in names and key not in found:
                found[key] = LevelUpRecord(_dt(row["time"]), row["character"],
                                           row["char_class"], row["level"], None)
                if len(found) == len(names):
                    break
        return found

    def known_characters(self, characters: Iterable[str]) -> dict:
        """The character scan's stored result for `characters` (casefolded name →
        character_scan.Known): each one's latest level-up anywhere in Client.txt and the
        last time a line named it. Read-only."""
        from ..character_scan import Known
        names = {name.casefold() for name in characters}
        out: dict = {}
        for row in self.db.execute("SELECT * FROM character_levels"):
            if row["name_key"] not in names:
                continue
            record = (LevelUpRecord(_dt(row["level_time"]), row["name"], row["char_class"],
                                    row["level"], None) if row["level"] is not None else None)
            out[row["name_key"]] = Known(row["name"], record, _dt(row["named_at"]))
        return out

    def scan_point(self):
        """Where the last character scan stopped (character_scan.ScanPoint), or None."""
        from ..character_scan import ScanPoint
        row = self.db.execute("SELECT * FROM log_scan WHERE id = 1").fetchone()
        if row is None:
            return None
        return ScanPoint(row["path"], row["offset"], row["head"],
                         tuple(n for n in row["names"].split("\n") if n))

    def level_chains(self) -> dict:
        """Every stored level chain (casefolded name → character_scan.LevelChain). Read-only."""
        from ..character_scan import LevelChain
        out: dict = {}
        for row in self.db.execute("SELECT * FROM level_chains"):
            out[row["name_key"]] = LevelChain(
                row["name"], row["char_class"],
                {int(n) for n in row["levels"].split(",") if n}, row["sessions"],
                row["last_session"], _dt(row["first_at"]), _dt(row["last_at"]))
        return out

    def chain_point(self):
        """Where the stored chains end (character_scan.ChainPoint), or None."""
        from ..character_scan import ChainPoint
        row = self.db.execute("SELECT * FROM level_chain_point WHERE id = 1").fetchone()
        return ChainPoint(row["offset"], row["session"]) if row is not None else None

    def _put_chain(self, key: str, chain) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO level_chains (name_key, name, char_class, levels, sessions,"
            " last_session, first_at, last_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (key, chain.name, chain.char_class, ",".join(map(str, sorted(chain.levels))),
             chain.sessions, chain.last_session, _ts(chain.first_at), _ts(chain.last_at)))

    def replace_level_chains(self, chains: dict) -> None:
        """Whole-log chains of some names (a name shown again after "Not me"): each replaces
        the stored one."""
        with self.db:
            for key, chain in chains.items():
                self._put_chain(key, chain)

    def delete_level_chain(self, name: str) -> None:
        """"Not me": the name's stored chain is deleted (only the hidden name stays, in the
        settings)."""
        with self.db:
            self.db.execute("DELETE FROM level_chains WHERE name_key = ?", (name.casefold(),))

    def save_character_scan(self, known: dict, point, result=None) -> None:
        """Keep a scan's result: per character the newer level-up and naming of the stored
        and the found ones, and the point where it stopped; with `result`
        (character_scan.ScanResult) also its level chains: all of them in place of the
        stored ones when it read the whole log, a fresh name's in place of its stored one,
        the others merged. One transaction; only My characters reach `known`."""
        with self.db:
            if result is not None and result.point is not None:
                stored = {} if result.start == 0 else self.level_chains()
                if result.start == 0:
                    self.db.execute("DELETE FROM level_chains")
                for key, chain in result.chains.items():
                    old = stored.get(key)
                    if old is not None and key not in result.fresh:
                        old.merge(chain)
                        chain = old
                    self._put_chain(key, chain)
                self.db.execute(
                    "INSERT OR REPLACE INTO level_chain_point (id, offset, session)"
                    " VALUES (1, ?, ?)", (result.point.offset, result.session))
            for key, k in known.items():
                old = self.known_characters([key]).get(key)
                if old is not None:
                    old.merge(k)
                    k = old
                up = k.level_up
                self.db.execute(
                    "INSERT OR REPLACE INTO character_levels (name_key, name, char_class, level,"
                    " level_time, named_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (key, up.name if up else k.name, up.char_class if up else None,
                     up.level if up else None, _ts(up.time) if up else None, _ts(k.named_at)))
            if point is not None:
                self.db.execute(
                    "INSERT OR REPLACE INTO log_scan (id, path, offset, head, names, scanned_at)"
                    " VALUES (1, ?, ?, ?, ?, ?)",
                    (point.path, point.offset, point.head, "\n".join(point.names),
                     _ts(datetime.now().replace(microsecond=0))))


# league filter: "" matches runs without a league
_LEAGUE_IS = "coalesce(r.league, '') = :league"


def _ts(t: datetime | None) -> str | None:
    """Local wall-clock time as sortable text, as in Client.txt."""
    return t.isoformat(sep=" ") if t is not None else None


def _dt(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text is not None else None


def _str(value) -> str | None:
    return str(value) if value is not None else None
