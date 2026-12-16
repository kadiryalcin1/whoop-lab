"""SQLite önbellek: WHOOP kayıtları ve deneyler."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    kind TEXT NOT NULL,          -- sleep | recovery | cycle | workout
    id TEXT NOT NULL,
    start TEXT,
    json TEXT NOT NULL,
    PRIMARY KEY (kind, id)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS experiment_logs (
    experiment_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    done INTEGER NOT NULL,
    note TEXT,
    PRIMARY KEY (experiment_id, date)
);
"""


@contextmanager
def connect(path: Path | None = None):
    conn = sqlite3.connect(path or config.db_path())
    conn.executescript(SCHEMA)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def upsert(kind: str, records: list[dict]) -> int:
    with connect() as c:
        for r in records:
            rid = str(r.get("id") or r.get("sleep_id") or r.get("cycle_id"))
            c.execute(
                "INSERT OR REPLACE INTO records(kind,id,start,json) VALUES (?,?,?,?)",
                (kind, rid, r.get("start") or r.get("created_at"), json.dumps(r)),
            )
    return len(records)


def load(kind: str) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT json FROM records WHERE kind=? ORDER BY start", (kind,)).fetchall()
    return [json.loads(r[0]) for r in rows]


def count(kind: str) -> int:
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM records WHERE kind=?", (kind,)).fetchone()[0]


def get_meta(key: str) -> str | None:
    with connect() as c:
        row = c.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def set_meta(key: str, value: str) -> None:
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)", (key, value))
