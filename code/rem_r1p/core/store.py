"""Rem v2 raw-event store: durable, owner-scoped, incremental, and model-free.

FTS5 stores lexical terms derived from each incoming event only. Han runs use
overlapping bigrams (a one-character run uses that character); other scripts use
Unicode words. This is lexical retrieval, not semantic recall or fact extraction.
An assistant event remains an assistant event. Callers must preserve its role.

``source_sha256`` binds all six immutable event fields using canonical UTF-8 JSON.
Withdrawal retains an inaccessible raw-event tombstone, removes its FTS entry,
and advances the owner's revision. It is not forensic disk erasure. Read packets
are valid only at their exact owner sequence/revision, including empty packets.
Call ``validate`` again immediately before consuming a previously built packet;
validation is a point-in-time check, not a lease against future appends.

No query loads all raw history or falls back to a raw-text scan. FTS SQL first
returns only bounded row IDs, then primary-key reads fetch at most
min(max_candidates, limit) raw events. FTS may internally traverse or rank more
postings; this module does not claim a bound on SQLite's CPU/I/O work.
"""

import hashlib
import json
import os
import re
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Mapping


_APP_ID = 0x524D5632  # RMV2; refuse to initialize an unrelated database.
_SCHEMA_VERSION = 1
_EVENT_FIELDS = ("id", "owner_id", "session_id", "role", "text", "occurred_at")
_ROLES = frozenset(("user", "assistant", "system", "developer", "tool"))
_COLUMNS = "event_id AS id, owner_id, session_id, role, text, occurred_at, sequence, source_sha256"
_HAN = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002fa1f\U00030000-\U000323af"
_PARTS = re.compile("[" + _HAN + "]+|[^\\W_" + _HAN + "]+", re.UNICODE)
_HAN_CHAR = re.compile("[" + _HAN + "]")
_MAX_QUERY_TERMS = 128


class EventConflictError(ValueError):
    """The owner already ingested this ID with different immutable fields."""


class EventUnavailableError(KeyError):
    """Missing, foreign-owner, and withdrawn IDs share the same public error."""


def _terms(text: str) -> List[str]:
    """Tokenize only the supplied text; never access history or external tools."""
    result = []
    for part in _PARTS.findall(unicodedata.normalize("NFKC", text).casefold()):
        if _HAN_CHAR.fullmatch(part[0]) and len(part) > 1:
            result.extend(part[index:index + 2] for index in range(len(part) - 1))
        else:
            result.append(part)
    return result


def _canonical_sha(event: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        {field: event[field] for field in _EVENT_FIELDS},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _positive_limit(value: int, name: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError("%s must be a positive integer" % name)
    return value


class MemoryStore:
    """A trusted owner-scoped handle, not an authentication service.

    The embedding service must derive owner_id from authenticated identity; a
    caller with unrestricted DB access can of course read the database directly.
    Multiple handles/processes may share one Rem v2 database. Sequence and
    revision are local to an owner; other owners cannot invalidate its packets.
    """

    def __init__(self, path: Any, owner_id: str):
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("owner_id must be a non-empty string")
        owner_id.encode("utf-8")
        self.path = os.fspath(path)
        self._owner_id = owner_id
        self._owner_key = hashlib.sha256(owner_id.encode("utf-8")).hexdigest()
        # A per-owner posting index also isolates BM25 corpus statistics. The
        # only interpolated SQL identifier is a locally generated hex digest.
        self._fts_table = "rem2_fts_" + self._owner_key
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            self.path, timeout=5, isolation_level=None, check_same_thread=False,
        )
        self._connection.row_factory = sqlite3.Row
        try:
            self._initialize()
        except BaseException:
            self._connection.close()
            raise

    @property
    def owner_id(self) -> str:
        return self._owner_id

    def _initialize(self) -> None:
        db = self._connection
        app_id = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if (app_id, version) not in ((0, 0), (_APP_ID, _SCHEMA_VERSION)):
            raise ValueError("not a supported Rem v2 database")
        if app_id == 0 and db.execute(
            "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
        ).fetchone():
            raise ValueError("refusing to initialize a non-empty foreign database")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        with self._transaction(write=True):
            if app_id == _APP_ID:
                schema_members = db.execute(
                    "SELECT name FROM sqlite_master WHERE name IN ('rem2_owners', 'rem2_events', 'rem2_recent')"
                ).fetchall()
                if len(schema_members) != 3:
                    raise ValueError("incomplete Rem v2 schema; explicit recovery is required")
                owner_exists = db.execute(
                    "SELECT 1 FROM rem2_owners WHERE owner_id=?", (self.owner_id,),
                ).fetchone()
                if owner_exists and not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name=? AND type='table'", (self._fts_table,),
                ).fetchone():
                    raise ValueError("missing owner index; explicit recovery is required")
            db.execute("""CREATE TABLE IF NOT EXISTS rem2_owners (
                owner_id TEXT PRIMARY KEY,
                sequence INTEGER NOT NULL DEFAULT 0,
                revision INTEGER NOT NULL DEFAULT 0
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS rem2_events (
                row_id INTEGER PRIMARY KEY,
                event_id TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                text TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                source_sha256 TEXT NOT NULL,
                withdrawn INTEGER NOT NULL DEFAULT 0 CHECK (withdrawn IN (0, 1)),
                UNIQUE(owner_id, event_id),
                UNIQUE(owner_id, sequence)
            )""")
            db.execute("""CREATE INDEX IF NOT EXISTS rem2_recent
                ON rem2_events(owner_id, withdrawn, sequence DESC)""")
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS " + self._fts_table +
                       " USING fts5(terms, tokenize='unicode61 remove_diacritics 2')")
            db.execute("PRAGMA application_id=%d" % _APP_ID)
            db.execute("PRAGMA user_version=%d" % _SCHEMA_VERSION)
            db.execute("INSERT OR IGNORE INTO rem2_owners(owner_id) VALUES (?)", (self.owner_id,))

    @contextmanager
    def _transaction(self, write: bool = False) -> Iterator[None]:
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield
                self._connection.execute("COMMIT")
            except BaseException:
                if self._connection.in_transaction:
                    self._connection.execute("ROLLBACK")
                raise

    def _snapshot(self) -> Dict[str, Any]:
        row = self._connection.execute(
            "SELECT sequence, revision FROM rem2_owners WHERE owner_id=?", (self.owner_id,),
        ).fetchone()
        return {"owner_id": self.owner_id, "sequence": row["sequence"], "revision": row["revision"]}

    def snapshot(self) -> Dict[str, Any]:
        with self._transaction():
            return self._snapshot()

    def append(self, event: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(event, dict) or set(event) != set(_EVENT_FIELDS):
            raise ValueError("event must contain exactly: " + ", ".join(_EVENT_FIELDS))
        event = dict(event)
        for field in _EVENT_FIELDS:
            if not isinstance(event[field], str):
                raise ValueError("event.%s must be a string" % field)
            event[field].encode("utf-8")
            if field != "text" and not event[field].strip():
                raise ValueError("event.%s must not be empty" % field)
        if event["owner_id"] != self.owner_id:
            raise PermissionError("event owner does not match this store")
        if event["role"] not in _ROLES:
            raise ValueError("unsupported event role")
        source_sha = _canonical_sha(event)
        # Tokenization happens once for this incoming event, not for prior rows.
        terms = " ".join(_terms(event["text"]))
        with self._lock:
            before = self._connection.total_changes
            with self._transaction(write=True):
                previous = self._connection.execute(
                    "SELECT row_id, withdrawn, " + _COLUMNS +
                    " FROM rem2_events WHERE owner_id=? AND event_id=?",
                    (self.owner_id, event["id"]),
                ).fetchone()
                if previous is not None:
                    if any(previous[field] != event[field] for field in _EVENT_FIELDS):
                        raise EventConflictError("event ID already has different immutable fields")
                    status = "withdrawn" if previous["withdrawn"] else "idempotent"
                    sequence = previous["sequence"]
                else:
                    self._connection.execute(
                        "UPDATE rem2_owners SET sequence=sequence+1, revision=revision+1 WHERE owner_id=?",
                        (self.owner_id,),
                    )
                    sequence = self._snapshot()["sequence"]
                    cursor = self._connection.execute(
                        """INSERT INTO rem2_events(event_id, owner_id, session_id, role,
                           text, occurred_at, sequence, source_sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        tuple(event[field] for field in _EVENT_FIELDS) + (sequence, source_sha),
                    )
                    self._connection.execute(
                        "INSERT INTO " + self._fts_table + "(rowid, terms) VALUES (?, ?)",
                        (cursor.lastrowid, terms),
                    )
                    status = "appended"
                snapshot = self._snapshot()
            return {
                "id": event["id"], "owner_id": self.owner_id, "status": status,
                "sequence": sequence, "revision": snapshot["revision"],
                "source_sha256": source_sha, "snapshot": snapshot,
                "total_changes_delta": self._connection.total_changes - before,
            }

    def search(self, query: str, *, max_candidates: int = 64, limit: int = 16) -> List[Dict[str, Any]]:
        max_candidates = _positive_limit(max_candidates, "max_candidates")
        limit = _positive_limit(limit, "limit")
        if not isinstance(query, str):
            raise ValueError("query must be a string")
        terms = list(dict.fromkeys(_terms(query)))
        if not terms:
            return []
        if len(terms) > _MAX_QUERY_TERMS:
            raise ValueError("query exceeds the 128 unique lexical-term budget")
        # Quoting lexical tokens prevents FTS operators supplied as user text.
        expression = " OR ".join('"%s"' % term.replace('"', '""') for term in terms)
        fts = self._fts_table
        with self._transaction():
            # Never include raw text in a ranked JOIN: a SQL LIMIT on that JOIN
            # could still make SQLite load raw payloads before its final sort.
            candidates = self._connection.execute(
                "SELECT rowid FROM " + fts + " WHERE " + fts + " MATCH ? ORDER BY rank LIMIT ?",
                (expression, max_candidates),
            ).fetchall()
            results = []
            for candidate in candidates[:limit]:
                row = self._connection.execute(
                    "SELECT " + _COLUMNS +
                    " FROM rem2_events WHERE row_id=? AND owner_id=? AND withdrawn=0",
                    (candidate["rowid"], self.owner_id),
                ).fetchone()
                if row is not None:
                    results.append(dict(row))
            return results

    def recent(self, limit: int = 8) -> List[Dict[str, Any]]:
        limit = _positive_limit(limit, "limit")
        with self._transaction():
            rows = self._connection.execute(
                "SELECT " + _COLUMNS +
                " FROM rem2_events WHERE owner_id=? AND withdrawn=0 ORDER BY sequence DESC LIMIT ?",
                (self.owner_id, limit),
            ).fetchall()
            return [dict(row) for row in reversed(rows)]

    def read(self, event_id: str) -> Dict[str, Any]:
        with self._transaction():
            row = self._connection.execute(
                "SELECT " + _COLUMNS + " FROM rem2_events WHERE owner_id=? AND event_id=? AND withdrawn=0",
                (self.owner_id, event_id),
            ).fetchone()
            if row is None:
                raise EventUnavailableError("event unavailable")
            return dict(row)

    def context(self, event_id: str, *, radius: int = 2) -> List[Dict[str, Any]]:
        """Bounded same-session slice in owner sequence, including the anchor.

        This is adjacency, not inferred correction/adoption. Each position is
        a unique (owner_id, sequence) point lookup; gaps, other sessions, and
        withdrawn events are skipped without scanning farther to fill them.
        At radius 2 this performs six indexed lookups and returns <=5 events.
        """
        if type(radius) is not int or not 0 <= radius <= 2:
            raise ValueError("context radius must be an integer from 0 to 2")
        with self._transaction():
            anchor = self._connection.execute(
                "SELECT session_id, sequence FROM rem2_events"
                " WHERE owner_id=? AND event_id=? AND withdrawn=0",
                (self.owner_id, event_id),
            ).fetchone()
            if anchor is None:
                raise EventUnavailableError("event unavailable")
            result = []
            for sequence in range(max(1, anchor["sequence"] - radius), anchor["sequence"] + radius + 1):
                row = self._connection.execute(
                    "SELECT " + _COLUMNS + " FROM rem2_events"
                    " WHERE owner_id=? AND sequence=? AND session_id=? AND withdrawn=0 LIMIT 1",
                    (self.owner_id, sequence, anchor["session_id"]),
                ).fetchone()
                if row is not None:
                    result.append(dict(row))
            return result

    def withdraw(self, event_id: str) -> Dict[str, Any]:
        with self._lock:
            before = self._connection.total_changes
            with self._transaction(write=True):
                row = self._connection.execute(
                    "SELECT row_id, sequence, withdrawn FROM rem2_events WHERE owner_id=? AND event_id=?",
                    (self.owner_id, event_id),
                ).fetchone()
                if row is None:
                    raise EventUnavailableError("event unavailable")
                status = "already_withdrawn"
                if not row["withdrawn"]:
                    self._connection.execute("DELETE FROM " + self._fts_table + " WHERE rowid=?", (row["row_id"],))
                    self._connection.execute(
                        "UPDATE rem2_events SET withdrawn=1 WHERE owner_id=? AND event_id=?",
                        (self.owner_id, event_id),
                    )
                    self._connection.execute(
                        "UPDATE rem2_owners SET revision=revision+1 WHERE owner_id=?", (self.owner_id,),
                    )
                    status = "withdrawn"
                snapshot = self._snapshot()
            return {
                "id": event_id, "owner_id": self.owner_id, "status": status,
                "sequence": row["sequence"], "revision": snapshot["revision"], "snapshot": snapshot,
                "total_changes_delta": self._connection.total_changes - before,
            }

    def count(self) -> int:
        """Number ever ingested by this owner, including withdrawn tombstones."""
        return self.snapshot()["sequence"]

    def validate(self, packet: Dict[str, Any]) -> bool:
        """Check the whole selected source set inside one consistent read transaction."""
        if not isinstance(packet, dict):
            return False
        snapshot = packet.get("snapshot")
        sources = packet.get("selected_sources")
        if not isinstance(snapshot, dict) or set(snapshot) != {"owner_id", "sequence", "revision"}:
            return False
        if snapshot["owner_id"] != self.owner_id or any(
            type(snapshot[field]) is not int or snapshot[field] < 0 for field in ("sequence", "revision")
        ):
            return False
        if not isinstance(sources, list):
            return False
        with self._transaction():
            if snapshot != self._snapshot():
                return False
            seen = set()
            for source in sources:
                if not isinstance(source, dict):
                    return False
                event_id, sha = source.get("id"), source.get("source_sha256")
                if not isinstance(event_id, str) or not isinstance(sha, str) or event_id in seen:
                    return False
                seen.add(event_id)
                row = self._connection.execute(
                    "SELECT " + _COLUMNS +
                    " FROM rem2_events WHERE owner_id=? AND event_id=? AND withdrawn=0",
                    (self.owner_id, event_id),
                ).fetchone()
                if row is None or sha != row["source_sha256"] or sha != _canonical_sha(row):
                    return False
            return True

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self) -> "MemoryStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()
