"""Tiny SQLite state: what was planned, rendered, approved, uploaded, and how it did."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from .config import DATA

_db = sqlite3.connect(DATA / "agent.db")
_db.row_factory = sqlite3.Row
_db.executescript("""
CREATE TABLE IF NOT EXISTS videos (
  id TEXT PRIMARY KEY, kind TEXT, parent TEXT, topic TEXT, title TEXT, dir TEXT,
  status TEXT,            -- scripted | rendered | approved | uploaded | failed
  publish_at TEXT, youtube_id TEXT, created TEXT, error TEXT, commented INTEGER DEFAULT 0, pillar TEXT);
CREATE TABLE IF NOT EXISTS metrics (youtube_id TEXT, fetched TEXT, data TEXT);
""")
if "pillar" not in [r[1] for r in _db.execute("PRAGMA table_info(videos)")]:
    _db.execute("ALTER TABLE videos ADD COLUMN pillar TEXT")


def add(id, kind, topic, dir, parent=None, title=None, pillar=None):
    _db.execute("INSERT OR REPLACE INTO videos (id,kind,parent,topic,title,dir,status,created,pillar) VALUES (?,?,?,?,?,?,?,?,?)",
                (id, kind, parent, topic, title, str(dir), "scripted", datetime.now().isoformat(), pillar))
    _db.commit()


def update(id, **kw):
    _db.execute(f"UPDATE videos SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), id))
    _db.commit()


def get(id):
    r = _db.execute("SELECT * FROM videos WHERE id=?", (id,)).fetchone()
    return dict(r) if r else None


def list_(status=None, kind=None):
    q, a = "SELECT * FROM videos WHERE 1=1", []
    if status:
        q += " AND status=?"; a.append(status)
    if kind:
        q += " AND kind=?"; a.append(kind)
    return [dict(r) for r in _db.execute(q + " ORDER BY created", a)]


def recent_pillars(n=12):
    return [r[0] for r in _db.execute(
        "SELECT pillar FROM videos WHERE pillar IS NOT NULL AND status != 'failed' ORDER BY created DESC LIMIT ?", (n,))]


def past_topics(n=300):
    return [r[0] for r in _db.execute("SELECT topic FROM videos ORDER BY created DESC LIMIT ?", (n,))]


def booked_slots():
    """[(publish_at_iso, kind)] for everything queued or published."""
    return [(r[0], r[1]) for r in _db.execute(
        "SELECT publish_at, kind FROM videos WHERE publish_at IS NOT NULL AND status IN ('approved','uploaded','rendered')")]


def save_metrics(yid, data):
    _db.execute("INSERT INTO metrics VALUES (?,?,?)", (yid, datetime.now().isoformat(), json.dumps(data)))
    _db.commit()
