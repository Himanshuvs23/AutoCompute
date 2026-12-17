"""Memory entries store: habits/facts/corrections/preferences per user.

Entries are the user-visible memory layer (Settings → Memory & habits):
- **explicit** entries the user adds/confirms (confidence 1.0, confirmed)
- **learned** candidates extracted from turns and takeovers (unconfirmed,
  lower confidence) — the planner only consumes confirmed entries and
  high-confidence (>= 0.7) candidates; everything is editable/deletable.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db.models import MemoryEntryRow
from app.db.session import make_sync_engine

log = logging.getLogger("autocompute.memory_entries")

NAMESPACES = {"fact", "habit", "preference", "correction"}


@dataclass
class MemoryEntry:
    entry_id: str
    user_id: str
    namespace: str
    key: str
    value: str
    confidence: float = 0.7
    source: str = "user"
    confirmed: bool = False
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict:
        return {
            "entry_id": self.entry_id, "user_id": self.user_id,
            "namespace": self.namespace, "key": self.key, "value": self.value,
            "confidence": self.confidence, "source": self.source,
            "confirmed": self.confirmed,
            "created_at": self.created_at, "updated_at": self.updated_at,
        }


def _slug(text: str, words: int = 3) -> str:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return "_".join(tokens[:words]) or "memory"


def extract_habit_candidates(text: str) -> list[dict]:
    """Rule-based habit/fact extraction from one user turn.

    Returns dicts ready for `add()` (namespace/key/value/confidence/confirmed).
    Explicit "remember …" statements are confirmed; everything else is a
    candidate the user can review in Settings → Memory.
    """
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return []
    out: list[dict] = []

    m = re.match(r"(?i)remember(?:\s+that)?\s+(.+)$", cleaned)
    if m:
        value = m.group(1).strip()
        return [{"namespace": "habit", "key": _slug(value), "value": value,
                 "confidence": 1.0, "confirmed": True, "source": "explicit"}]

    m = re.search(r"\b(always|never)\s+(.+)$", cleaned, re.IGNORECASE)
    if m:
        value = f"{m.group(1).lower()} {m.group(2).strip()}"
        out.append({"namespace": "habit", "key": _slug(value), "value": value,
                    "confidence": 0.8, "confirmed": False, "source": "turn"})

    m = re.search(r"\bsave\s+(?:\w+\s+){0,3}(?:to|in)\s+([~./\w-]+)", cleaned, re.IGNORECASE)
    if m:
        out.append({"namespace": "preference", "key": "save_location", "value": m.group(1),
                    "confidence": 0.85, "confirmed": False, "source": "turn"})

    m = re.search(r"\bopen\s+([A-Z][A-Za-z0-9 ]+?)\s+first\b", cleaned)
    if m:
        out.append({"namespace": "habit", "key": "open_first", "value": f"open {m.group(1).strip()} first",
                    "confidence": 0.8, "confirmed": False, "source": "turn"})

    m = re.search(r"\bi (?:prefer|like)\s+(.+)$", cleaned, re.IGNORECASE)
    if m:
        value = m.group(1).strip()
        out.append({"namespace": "preference", "key": _slug(value), "value": value,
                    "confidence": 0.8, "confirmed": False, "source": "turn"})

    m = re.search(r"\bmy name is\s+([A-Za-z][A-Za-z\s'-]{0,40})", cleaned, re.IGNORECASE)
    if m:
        out.append({"namespace": "fact", "key": "name", "value": m.group(1).strip(),
                    "confidence": 0.85, "confirmed": False, "source": "turn"})

    return out


class InMemoryMemoryEntriesStore:
    def __init__(self) -> None:
        self._rows: dict[str, MemoryEntry] = {}

    def add(self, user_id: str, *, namespace: str, key: str, value: str,
            confidence: float = 0.7, source: str = "user", confirmed: bool = False) -> MemoryEntry:
        now = time.time()
        entry = MemoryEntry(
            entry_id=str(uuid.uuid4()), user_id=user_id,
            namespace=namespace if namespace in NAMESPACES else "habit",
            key=key[:128], value=value[:1000],
            confidence=max(0.0, min(1.0, confidence)), source=source,
            confirmed=confirmed, created_at=now, updated_at=now,
        )
        self._rows[entry.entry_id] = entry
        return entry

    def list_for_user(self, user_id: str, *, include_unconfirmed: bool = True) -> list[MemoryEntry]:
        rows = [e for e in self._rows.values() if e.user_id == user_id]
        if not include_unconfirmed:
            rows = [e for e in rows if e.confirmed]
        return sorted(rows, key=lambda e: e.created_at)

    def get(self, entry_id: str, *, user_id: str) -> MemoryEntry | None:
        entry = self._rows.get(entry_id)
        return entry if entry and entry.user_id == user_id else None

    def update(self, entry_id: str, *, user_id: str, value: str | None = None,
               confidence: float | None = None, confirmed: bool | None = None) -> MemoryEntry | None:
        entry = self.get(entry_id, user_id=user_id)
        if entry is None:
            return None
        if value is not None:
            entry.value = value[:1000]
        if confidence is not None:
            entry.confidence = max(0.0, min(1.0, confidence))
        if confirmed is not None:
            entry.confirmed = confirmed
        entry.updated_at = time.time()
        return entry

    def confirm(self, entry_id: str, *, user_id: str) -> MemoryEntry | None:
        return self.update(entry_id, user_id=user_id, confirmed=True, confidence=1.0)

    def delete(self, entry_id: str, *, user_id: str) -> bool:
        if self.get(entry_id, user_id=user_id) is None:
            return False
        del self._rows[entry_id]
        return True

    def learn_from_turn(self, user_id: str, text: str) -> list[MemoryEntry]:
        created = []
        for cand in extract_habit_candidates(text):
            created.append(self.add(user_id, namespace=cand["namespace"], key=cand["key"],
                                    value=cand["value"], confidence=cand["confidence"],
                                    source=cand["source"], confirmed=cand["confirmed"]))
        return created

    def record_takeover(self, user_id: str, goal: str) -> MemoryEntry:
        return self.add(
            user_id, namespace="correction", key=f"takeover:{_slug(goal, 4)}",
            value=f"User took over while the agent was working on: {(goal or '')[:160]}",
            confidence=0.5, source="takeover", confirmed=False,
        )


class PostgresMemoryEntriesStore(InMemoryMemoryEntriesStore):
    def __init__(self, database_url: str) -> None:
        super().__init__()
        self._engine = make_sync_engine(database_url)

    def _to_entry(self, row: MemoryEntryRow) -> MemoryEntry:
        return MemoryEntry(
            entry_id=row.entry_id, user_id=row.user_id, namespace=row.namespace,
            key=row.key, value=row.value, confidence=row.confidence,
            source=row.source, confirmed=bool(row.confirmed),
            created_at=row.created_at.timestamp() if row.created_at else 0.0,
            updated_at=row.updated_at.timestamp() if row.updated_at else 0.0,
        )

    def add(self, user_id: str, *, namespace: str, key: str, value: str,
            confidence: float = 0.7, source: str = "user", confirmed: bool = False) -> MemoryEntry:
        row = MemoryEntryRow(
            entry_id=str(uuid.uuid4()), user_id=user_id,
            namespace=namespace if namespace in NAMESPACES else "habit",
            key=key[:128], value=value[:1000],
            confidence=max(0.0, min(1.0, confidence)), source=source, confirmed=confirmed,
        )
        with Session(self._engine) as s:
            s.add(row)
            s.commit()
            s.refresh(row)
            return self._to_entry(row)

    def list_for_user(self, user_id: str, *, include_unconfirmed: bool = True) -> list[MemoryEntry]:
        from sqlalchemy import select

        stmt = select(MemoryEntryRow).where(MemoryEntryRow.user_id == user_id).order_by(MemoryEntryRow.created_at)
        if not include_unconfirmed:
            stmt = stmt.where(MemoryEntryRow.confirmed.is_(True))
        with Session(self._engine) as s:
            return [self._to_entry(r) for r in s.execute(stmt).scalars().all()]

    def get(self, entry_id: str, *, user_id: str) -> MemoryEntry | None:
        with Session(self._engine) as s:
            row = s.get(MemoryEntryRow, entry_id)
            if row is None or row.user_id != user_id:
                return None
            return self._to_entry(row)

    def update(self, entry_id: str, *, user_id: str, value: str | None = None,
               confidence: float | None = None, confirmed: bool | None = None) -> MemoryEntry | None:
        with Session(self._engine) as s:
            row = s.get(MemoryEntryRow, entry_id)
            if row is None or row.user_id != user_id:
                return None
            if value is not None:
                row.value = value[:1000]
            if confidence is not None:
                row.confidence = max(0.0, min(1.0, confidence))
            if confirmed is not None:
                row.confirmed = confirmed
            s.commit()
            s.refresh(row)
            return self._to_entry(row)

    def delete(self, entry_id: str, *, user_id: str) -> bool:
        with Session(self._engine) as s:
            row = s.get(MemoryEntryRow, entry_id)
            if row is None or row.user_id != user_id:
                return False
            s.delete(row)
            s.commit()
            return True


_store_cache = None


def get_memory_entries_store():
    global _store_cache
    if _store_cache is not None:
        return _store_cache
    from app.config import get_settings
    from app.db.session import init_db_sync

    settings = get_settings()
    if settings.use_in_memory_stores:
        _store_cache = InMemoryMemoryEntriesStore()
    else:
        init_db_sync(settings.database_url)
        _store_cache = PostgresMemoryEntriesStore(settings.database_url)
    return _store_cache
