"""SQLite storage: users, events (with full-text search), processed emails, usage log."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import Event, ParsedRequest, Preferences, StoredEvent

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    email TEXT,
    preferences TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'event',
    title TEXT NOT NULL,
    brand TEXT,
    start_date TEXT NOT NULL,
    start_time TEXT, end_date TEXT, end_time TEXT,
    venue TEXT, neighborhood TEXT, address TEXT, city TEXT,
    price_min REAL, price_max REAL, is_free INTEGER,
    categories TEXT NOT NULL DEFAULT '[]',
    url TEXT, description TEXT,
    source_type TEXT NOT NULL,
    source_name TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_user_date ON events(user_id, start_date);
CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
    id UNINDEXED, user_id UNINDEXED, title, brand, kind, venue, neighborhood, categories, description,
    tokenize = 'porter unicode61'
);
CREATE TABLE IF NOT EXISTS processed_messages (
    user_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    sender TEXT,
    status TEXT NOT NULL,          -- events | skipped | error
    n_events INTEGER NOT NULL DEFAULT 0,
    processed_at TEXT NOT NULL,
    PRIMARY KEY (user_id, message_id)
);
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    user_id TEXT NOT NULL,
    surface TEXT NOT NULL,         -- mcp | extension | cli
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS web_cache (
    key TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
"""

_EVENT_COLUMNS = [
    "kind", "title", "brand", "start_date", "start_time", "end_date", "end_time", "venue", "neighborhood",
    "address", "city", "price_min", "price_max", "is_free", "categories", "url", "description",
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def event_id(user_id: str, event: Event) -> str:
    """Same event from two newsletters gets the same id: title + date + venue, normalized."""
    key = f"{user_id}|{_norm(event.title)}|{event.start_date}|{_norm(event.venue)[:24]}"
    return hashlib.sha1(key.encode()).hexdigest()[:16]


def _fts_query(keywords: Iterable[str]) -> str | None:
    tokens: list[str] = []
    for kw in keywords:
        for tok in re.findall(r"[a-z0-9]+", kw.lower()):
            if len(tok) > 2 and tok not in tokens:
                tokens.append(tok)
    return " OR ".join(f'"{t}"*' for t in tokens) or None


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self._migrate()
        self.db.executescript(SCHEMA)

    def _migrate(self) -> None:
        """Bring databases made by v0.1 up to date (adds kind and brand)."""
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(events)")}
        if cols and "kind" not in cols:
            self.db.execute("ALTER TABLE events ADD COLUMN kind TEXT NOT NULL DEFAULT 'event'")
            self.db.execute("ALTER TABLE events ADD COLUMN brand TEXT")
            self.db.execute("DROP TABLE IF EXISTS events_fts")
            self.db.executescript(SCHEMA)
            for row in self.db.execute("SELECT * FROM events").fetchall():
                self._index(row)
            self.db.commit()

    def close(self) -> None:
        self.db.close()

    # ---- users -------------------------------------------------------------
    def ensure_user(self, user_id: str, email: str | None = None) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO users(user_id, email, created_at) VALUES (?, ?, ?)",
            (user_id, email, _now()),
        )
        if email:
            self.db.execute("UPDATE users SET email = ? WHERE user_id = ?", (email, user_id))
        self.db.commit()

    def get_preferences(self, user_id: str) -> Preferences:
        self.ensure_user(user_id)
        row = self.db.execute("SELECT preferences FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return Preferences.model_validate(json.loads(row["preferences"]))

    def set_preferences(self, user_id: str, prefs: Preferences) -> None:
        self.ensure_user(user_id)
        self.db.execute(
            "UPDATE users SET preferences = ? WHERE user_id = ?", (prefs.model_dump_json(), user_id)
        )
        self.db.commit()

    # ---- events ------------------------------------------------------------
    def upsert_event(self, user_id: str, event: Event, source_type: str, source_name: str | None) -> str:
        """Insert, or merge into an existing copy: keep known fields, fill in missing ones."""
        eid = event_id(user_id, event)
        data = event.model_dump()
        data["categories"] = json.dumps(sorted({c.lower() for c in event.categories}))
        data["is_free"] = None if event.is_free is None else int(event.is_free)
        existing = self.db.execute("SELECT * FROM events WHERE id = ?", (eid,)).fetchone()
        now = _now()
        if existing is None:
            self.db.execute(
                f"INSERT INTO events(id, user_id, {', '.join(_EVENT_COLUMNS)}, source_type, source_name, first_seen, last_seen) "
                f"VALUES (?, ?, {', '.join('?' for _ in _EVENT_COLUMNS)}, ?, ?, ?, ?)",
                (eid, user_id, *[data[c] for c in _EVENT_COLUMNS], source_type, source_name, now, now),
            )
        else:
            merged = {}
            for col in _EVENT_COLUMNS:
                if col == "categories":
                    cats = set(json.loads(existing["categories"])) | set(json.loads(data["categories"]))
                    merged[col] = json.dumps(sorted(cats))
                else:
                    merged[col] = existing[col] if existing[col] not in (None, "") else data[col]
            self.db.execute(
                f"UPDATE events SET {', '.join(f'{c} = ?' for c in _EVENT_COLUMNS)}, last_seen = ? WHERE id = ?",
                (*[merged[c] for c in _EVENT_COLUMNS], now, eid),
            )
        self._index(self.db.execute("SELECT * FROM events WHERE id = ?", (eid,)).fetchone())
        self.db.commit()
        return eid

    def _index(self, row: sqlite3.Row) -> None:
        self.db.execute("DELETE FROM events_fts WHERE id = ?", (row["id"],))
        self.db.execute(
            "INSERT INTO events_fts(id, user_id, title, brand, kind, venue, neighborhood, categories, description) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row["id"], row["user_id"], row["title"], row["brand"], row["kind"], row["venue"],
             row["neighborhood"], " ".join(json.loads(row["categories"])), row["description"]),
        )

    def get_event(self, user_id: str, eid: str) -> StoredEvent | None:
        row = self.db.execute("SELECT * FROM events WHERE id = ? AND user_id = ?", (eid, user_id)).fetchone()
        return _row_to_event(row) if row else None

    def search(self, user_id: str, parsed: ParsedRequest, limit: int = 40,
               boost: Iterable[str] = ()) -> list[StoredEvent]:
        """Candidates that pass the hard filters. Keyword matches come first, by BM25 score.

        boost: extra words (the user's interests) used only when the request itself has no keywords.
        """
        where = [
            "e.user_id = ?",
            "e.start_date <= ?",
            "COALESCE(e.end_date, e.start_date) >= ?",
        ]
        args: list[Any] = [user_id, parsed.date_to, parsed.date_from]
        if parsed.free_only:
            where.append("(e.is_free = 1 OR e.price_min = 0)")
        elif parsed.max_price is not None:
            where.append("(e.is_free = 1 OR e.price_min IS NULL OR e.price_min <= ?)")
            args.append(parsed.max_price)
        if parsed.kinds:
            where.append(f"e.kind IN ({', '.join('?' for _ in parsed.kinds)})")
            args.extend(parsed.kinds)
        base = " AND ".join(where)

        results: list[StoredEvent] = []
        seen: set[str] = set()
        words = [*parsed.keywords, *parsed.categories, parsed.area or ""]
        fts = _fts_query(words) or _fts_query(boost)
        if fts:
            rows = self.db.execute(
                f"SELECT e.* FROM events_fts f JOIN events e ON e.id = f.id "
                f"WHERE events_fts MATCH ? AND {base} ORDER BY bm25(events_fts) LIMIT ?",
                (fts, *args, limit),
            ).fetchall()
            for r in rows:
                results.append(_row_to_event(r))
                seen.add(r["id"])
        if len(results) < limit:
            rows = self.db.execute(
                f"SELECT e.* FROM events e WHERE {base} ORDER BY e.start_date, e.start_time LIMIT ?",
                (*args, limit * 2),
            ).fetchall()
            for r in rows:
                if r["id"] not in seen and len(results) < limit:
                    results.append(_row_to_event(r))
                    seen.add(r["id"])
        return results

    def count_events(self, user_id: str, upcoming_from: str | None = None) -> int:
        if upcoming_from:
            q = "SELECT COUNT(*) FROM events WHERE user_id = ? AND COALESCE(end_date, start_date) >= ?"
            return self.db.execute(q, (user_id, upcoming_from)).fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM events WHERE user_id = ?", (user_id,)).fetchone()[0]

    # ---- processed emails --------------------------------------------------
    def is_processed(self, user_id: str, message_id: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM processed_messages WHERE user_id = ? AND message_id = ?", (user_id, message_id)
        ).fetchone() is not None

    def mark_processed(self, user_id: str, message_id: str, sender: str | None, status: str, n_events: int = 0) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO processed_messages VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, message_id, sender, status, n_events, _now()),
        )
        self.db.commit()

    def sources(self, user_id: str) -> list[dict]:
        rows = self.db.execute(
            "SELECT sender, COUNT(*) AS emails, SUM(n_events) AS events FROM processed_messages "
            "WHERE user_id = ? AND status = 'events' GROUP BY sender ORDER BY events DESC",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def last_sync(self, user_id: str) -> str | None:
        row = self.db.execute(
            "SELECT MAX(processed_at) FROM processed_messages WHERE user_id = ?", (user_id,)
        ).fetchone()
        return row[0]

    # ---- usage -------------------------------------------------------------
    def log_usage(self, user_id: str, surface: str, action: str, detail: dict | None = None) -> None:
        self.db.execute(
            "INSERT INTO usage(ts, user_id, surface, action, detail) VALUES (?, ?, ?, ?, ?)",
            (_now(), user_id, surface, action, json.dumps(detail or {})),
        )
        self.db.commit()

    def usage_summary(self, user_id: str | None = None) -> list[dict]:
        q = "SELECT user_id, surface, action, COUNT(*) AS n FROM usage"
        args: tuple = ()
        if user_id:
            q += " WHERE user_id = ?"
            args = (user_id,)
        q += " GROUP BY user_id, surface, action ORDER BY user_id, n DESC"
        return [dict(r) for r in self.db.execute(q, args).fetchall()]

    # ---- web cache ---------------------------------------------------------
    def cache_get(self, key: str, max_age_hours: float) -> Any | None:
        row = self.db.execute("SELECT created_at, payload FROM web_cache WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        age = datetime.now(timezone.utc) - datetime.fromisoformat(row["created_at"])
        if age.total_seconds() > max_age_hours * 3600:
            return None
        return json.loads(row["payload"])

    def cache_put(self, key: str, payload: Any) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO web_cache VALUES (?, ?, ?)", (key, _now(), json.dumps(payload))
        )
        self.db.commit()


def _row_to_event(row: sqlite3.Row) -> StoredEvent:
    data = {c: row[c] for c in _EVENT_COLUMNS}
    data["categories"] = json.loads(data["categories"])
    data["is_free"] = None if data["is_free"] is None else bool(data["is_free"])
    return StoredEvent(id=row["id"], source_type=row["source_type"], source_name=row["source_name"], **data)
