"""Accès SQLite : une connexion par opération (sûr entre threads)."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS courses(
  id INTEGER PRIMARY KEY,
  shortname TEXT, fullname TEXT, display_name TEXT, code TEXT,
  semester INTEGER, year_start INTEGER, year_end INTEGER,
  auto_download INTEGER NOT NULL DEFAULT 0,
  enrolled INTEGER NOT NULL DEFAULT 1,
  contents_synced INTEGER NOT NULL DEFAULT 0,
  grades_synced INTEGER NOT NULL DEFAULT 0,
  announcements_synced INTEGER NOT NULL DEFAULT 0,
  initial INTEGER NOT NULL DEFAULT 0,
  first_seen REAL, last_seen REAL
);

CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  course_id INTEGER NOT NULL,
  key TEXT NOT NULL,
  section_num INTEGER, section_name TEXT,
  module_id INTEGER, module_name TEXT, module_url TEXT, modname TEXT,
  filename TEXT, filepath TEXT, filesize INTEGER, timemodified INTEGER,
  fileurl TEXT, mimetype TEXT,
  initial INTEGER NOT NULL DEFAULT 0,
  first_seen REAL, last_seen REAL,
  missing_since REAL, missing_notified INTEGER NOT NULL DEFAULT 0,
  local_path TEXT, downloaded_timemodified INTEGER, downloaded_at REAL,
  download_error TEXT,
  UNIQUE(course_id, key)
);
CREATE INDEX IF NOT EXISTS idx_files_course ON files(course_id);

CREATE TABLE IF NOT EXISTS rules(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL, value TEXT NOT NULL, course_id INTEGER, label TEXT, created REAL
);

CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, course_id INTEGER, name TEXT, timesort INTEGER,
  url TEXT, modulename TEXT, action TEXT, last_seen REAL
);
CREATE TABLE IF NOT EXISTS events_done(id INTEGER PRIMARY KEY, done_at REAL);

CREATE TABLE IF NOT EXISTS grades(
  course_id INTEGER NOT NULL, item_id INTEGER NOT NULL,
  itemname TEXT, itemtype TEXT, itemmodule TEXT, iteminstance INTEGER,
  graderaw REAL, gradeformatted TEXT, grademin REAL, grademax REAL,
  percentage TEXT, feedback TEXT, sortorder INTEGER,
  graded_at REAL, updated REAL,
  PRIMARY KEY(course_id, item_id)
);

CREATE TABLE IF NOT EXISTS announcements(
  id INTEGER PRIMARY KEY, course_id INTEGER, forum_id INTEGER, forum_name TEXT,
  subject TEXT, message TEXT, author TEXT, created INTEGER, modified INTEGER,
  first_seen REAL, initial INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS detections(
  file_id INTEGER PRIMARY KEY, timemodified INTEGER, level INTEGER NOT NULL DEFAULT 0,
  findings TEXT, analyzed_at REAL, error TEXT
);

CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, kind TEXT,
  title TEXT, body TEXT, course_id INTEGER, read INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sync_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, started REAL, finished REAL,
  ok INTEGER, trigger TEXT, message TEXT
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()


def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    if value is None:
        conn.execute("DELETE FROM settings WHERE key=?", (key,))
    else:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
