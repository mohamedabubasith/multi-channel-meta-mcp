"""The local SQLite database: audit log, upload fingerprints (no double posts) and comment replies (no double
replies)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from ..config import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    account TEXT NOT NULL,
    method TEXT NOT NULL,       -- what was done, e.g. ig.media_publish
    target TEXT NOT NULL DEFAULT '',
    ok INTEGER NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    account TEXT NOT NULL,
    platform TEXT NOT NULL,     -- ig | fb
    media_id TEXT NOT NULL,
    caption TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    frames TEXT NOT NULL DEFAULT '',  -- perceptual frame hashes, space separated hex
    duration_s REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS uploads_sha ON uploads(sha256);
CREATE TABLE IF NOT EXISTS replies (
    comment_id TEXT PRIMARY KEY,
    account TEXT NOT NULL,
    reply_id TEXT NOT NULL,
    ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
"""

_conn_lock = threading.Lock()
_write_lock = threading.Lock()
_conns: dict[Path, sqlite3.Connection] = {}


def db() -> sqlite3.Connection:
    """One connection per database path, shared across threads (calls run in worker threads)."""
    path = data_dir() / "state.db"
    with _conn_lock:
        conn = _conns.get(path)
        if conn is None:
            path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            _conns[path] = conn
        return conn


def lock() -> threading.Lock:
    """Serialises check-then-write sequences (quota). Separate from the connection lock, so no deadlock."""
    return _write_lock
