"""SQLite storage shared by the CLI and the desktop daemon."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import bedtime
import config

DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Remind"
DB_PATH = DATA_DIR / "reminders.db"
ANNUAL_LIMIT = config.OVERRIDES_PER_YEAR

SCHEMA = f"""
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY,
    message TEXT NOT NULL,
    due_at TEXT NOT NULL,
    recurrence TEXT CHECK (recurrence IN ('daily', 'weekly')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reminders_due ON reminders(status, due_at);
CREATE TABLE IF NOT EXISTS overrides (
    id INTEGER PRIMARY KEY,
    year INTEGER NOT NULL,
    used_at TEXT NOT NULL,
    reason TEXT NOT NULL,
    night_date TEXT NOT NULL,
    lock_at TEXT
);
CREATE INDEX IF NOT EXISTS overrides_year ON overrides(year);
CREATE INDEX IF NOT EXISTS overrides_night ON overrides(night_date);
DROP TRIGGER IF EXISTS override_budget;
DROP TRIGGER IF EXISTS override_budget_v2;
DROP TRIGGER IF EXISTS override_budget_v3;
CREATE TRIGGER override_budget_v3 BEFORE INSERT ON overrides
WHEN (SELECT count(*) FROM overrides WHERE year = NEW.year) >= {ANNUAL_LIMIT}
BEGIN
    SELECT RAISE(ABORT, 'Annual override limit reached');
END;
CREATE TABLE IF NOT EXISTS bedtime_state (
    night_date TEXT PRIMARY KEY,
    toast_sent INTEGER NOT NULL DEFAULT 0,
    grayscale_applied INTEGER NOT NULL DEFAULT 0,
    overlay_shown INTEGER NOT NULL DEFAULT 0
);
COMMIT;
"""


@contextmanager
def connect(path=None):
    path = Path(path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def initialize():
    with connect() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(overrides)")}
        if columns and "lock_at" not in columns:
            # Older overrides covered the whole night, so they lock at 7 AM.
            conn.executescript("""
                BEGIN IMMEDIATE;
                ALTER TABLE overrides ADD COLUMN lock_at TEXT;
                UPDATE overrides SET lock_at = date(night_date, '+1 day') || 'T07:00:00';
                COMMIT;
            """)
        table = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'overrides'").fetchone()
        if table and "UNIQUE" in table["sql"]:
            # Older databases allowed one override per night; a night now allows a last extension.
            conn.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE overrides_new (
                    id INTEGER PRIMARY KEY,
                    year INTEGER NOT NULL,
                    used_at TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    night_date TEXT NOT NULL,
                    lock_at TEXT
                );
                INSERT INTO overrides_new SELECT id, year, used_at, reason, night_date, lock_at
                    FROM overrides;
                DROP TABLE overrides;
                ALTER TABLE overrides_new RENAME TO overrides;
                COMMIT;
            """)
        conn.executescript(SCHEMA)


def tonight(conn, night):
    """Overrides used for a night, as a bedtime.Tonight."""
    rows = conn.execute("SELECT lock_at FROM overrides WHERE night_date = ? ORDER BY id",
                        (night,)).fetchall()
    if not rows:
        return bedtime.Tonight()
    latest = rows[-1]["lock_at"]
    lock_at = datetime.fromisoformat(latest) if latest else bedtime.wake_time(night)
    return bedtime.Tonight(lock_at, len(rows))


def stamp(value):
    return value.isoformat(timespec="seconds")


def add_reminder(message, due_at, recurrence=None):
    with connect() as conn:
        return conn.execute(
            "INSERT INTO reminders(message, due_at, recurrence, created_at) VALUES (?, ?, ?, ?)",
            (message, stamp(due_at), recurrence, stamp(datetime.now())),
        ).lastrowid


def pending(now=None):
    query = "SELECT * FROM reminders WHERE status = 'pending'"
    args = ()
    if now is not None:
        query += " AND due_at <= ?"
        args = (stamp(now),)
    with connect() as conn:
        return conn.execute(query + " ORDER BY due_at, id", args).fetchall()


def done(reminder_id):
    with connect() as conn:
        return bool(conn.execute(
            "UPDATE reminders SET status = 'done' WHERE id = ? AND status = 'pending'",
            (reminder_id,),
        ).rowcount)


def delete(reminder_id):
    with connect() as conn:
        return bool(conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,)).rowcount)


LATE_AFTER = timedelta(minutes=config.LATE_REMINDER_MINUTES)


def deliver(now, notify, present=True):
    """Send due reminders. notify(message, late_due) gets the original due time when the
    reminder is late, else None. Late reminders wait until the user is present."""
    for reminder in pending(now):
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder["id"],)).fetchone()
            if current is None or current["status"] != "pending" or current["due_at"] > stamp(now):
                continue
            due = datetime.fromisoformat(current["due_at"])
            late = now - due > LATE_AFTER
            if late and not present:
                continue
            notify(current["message"], due if late else None)
            recurrence = current["recurrence"]
            if recurrence:
                interval = timedelta(days=1 if recurrence == "daily" else 7)
                next_due = due + interval * ((now - due) // interval + 1)
                conn.execute("UPDATE reminders SET due_at = ? WHERE id = ?",
                             (stamp(next_due), current["id"]))
            else:
                conn.execute("UPDATE reminders SET status = 'done' WHERE id = ?", (current["id"],))


def remaining(conn, year):
    count = conn.execute("SELECT count(*) FROM overrides WHERE year = ?", (year,)).fetchone()[0]
    return ANNUAL_LIMIT - count


def use_override(now, night, reason, lock_at):
    reason = reason.strip()
    if not reason:
        raise ValueError("Enter a brief reason.")
    if lock_at <= now:
        raise ValueError("The lock time has already passed. Pick a later time.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        available = remaining(conn, now.year)
        if not available:
            raise ValueError(f"0 overrides remaining for {now.year}")
        bedtime.check_extension(now, tonight(conn, night))
        conn.execute("INSERT INTO overrides(year, used_at, reason, night_date, lock_at) "
                     "VALUES (?, ?, ?, ?, ?)",
                     (now.year, stamp(now), reason, night, stamp(lock_at)))
        return available - 1


def night_status(night, year):
    """(bedtime flags, bedtime.Tonight, overrides remaining this year)."""
    with connect() as conn:
        state = conn.execute("SELECT * FROM bedtime_state WHERE night_date = ?", (night,)).fetchone()
        return (
            dict(state) if state else dict(toast_sent=0, grayscale_applied=0, overlay_shown=0),
            tonight(conn, night),
            remaining(conn, year),
        )


def mark(night, flag):
    if flag not in {"toast_sent", "grayscale_applied", "overlay_shown"}:
        raise ValueError(flag)
    with connect() as conn:
        conn.execute(f"""
            INSERT INTO bedtime_state(night_date, {flag}) VALUES (?, 1)
            ON CONFLICT(night_date) DO UPDATE SET {flag} = 1
        """, (night,))
