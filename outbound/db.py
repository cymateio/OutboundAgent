from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from outbound.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS brief_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dir_hash TEXT NOT NULL,
    loaded_at TEXT NOT NULL DEFAULT (datetime('now')),
    summary TEXT,
    UNIQUE(dir_hash)
);

CREATE TABLE IF NOT EXISTS icps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    segment TEXT NOT NULL,
    filters_json TEXT NOT NULL,
    pain_hook TEXT,
    brief_rev_id INTEGER REFERENCES brief_revisions(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(name)
);

CREATE TABLE IF NOT EXISTS sequences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    icp_id INTEGER NOT NULL REFERENCES icps(id),
    brief_rev_id INTEGER REFERENCES brief_revisions(id),
    json_body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS inboxes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    smartlead_email_account_id INTEGER NOT NULL UNIQUE,
    email TEXT NOT NULL,
    domain TEXT,
    warmup_enabled INTEGER DEFAULT 0,
    status TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS health_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inbox_id INTEGER NOT NULL REFERENCES inboxes(id),
    score REAL NOT NULL,
    warmup_inbox_rate REAL,
    bounce_rate REAL,
    spam_rate REAL,
    degraded INTEGER DEFAULT 0,
    checked_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    smartlead_campaign_id INTEGER NOT NULL UNIQUE,
    icp_id INTEGER REFERENCES icps(id),
    sequence_id INTEGER REFERENCES sequences(id),
    status TEXT,
    launched_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS lead_imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    path TEXT,
    icp_id INTEGER REFERENCES icps(id),
    count_total INTEGER DEFAULT 0,
    count_deduped INTEGER DEFAULT 0,
    imported_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    first_name TEXT,
    last_name TEXT,
    company TEXT,
    title TEXT,
    custom_json TEXT,
    icp_id INTEGER REFERENCES icps(id),
    import_id INTEGER REFERENCES lead_imports(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS replies_processed (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    smartlead_lead_id INTEGER NOT NULL,
    smartlead_campaign_id INTEGER NOT NULL,
    message_id TEXT,
    category TEXT NOT NULL,
    confidence REAL,
    action TEXT NOT NULL,
    draft_body TEXT,
    sent_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(smartlead_lead_id, message_id)
);

CREATE INDEX IF NOT EXISTS idx_replies_thread
    ON replies_processed(smartlead_lead_id, smartlead_campaign_id);
CREATE INDEX IF NOT EXISTS idx_health_events_inbox
    ON health_events(inbox_id, checked_at);
"""


def init_db(path: Path | None = None) -> Path:
    settings = get_settings()
    db_path = path or settings.db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.commit()
    return db_path


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    settings = get_settings()
    db_path = path or settings.db_path
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
