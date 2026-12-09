"""Extracted offline in-memory workspace mixin and domain records for ``InMemoryAppStore``."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID, uuid4


class DuplicateResourceError(ValueError):
    """Raised when a unique constraint (email, watchlist name, screen name) collides."""


@dataclass(frozen=True)
class WatchlistRecord:
    watchlist_id: UUID
    user_id: UUID
    name: str
    is_default: bool
    created_at: datetime
    updated_at: datetime
    items: tuple[str, ...] = ()


@dataclass(frozen=True)
class AnalystNoteRecord:
    note_id: UUID
    user_id: UUID
    ticker: str
    period_end_date: date | None
    title: str
    content: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class SavedScreenRecord:
    screen_id: UUID
    user_id: UUID
    name: str
    filters_json: dict[str, object]
    created_at: datetime
    updated_at: datetime


HandoffSourceDevice = Literal["web", "mobile"]


@dataclass(frozen=True)
class WorkspaceHandoffRecord:
    user_id: UUID
    route: str
    ticker: str | None
    tab: str | None
    period: str | None
    scope: str | None
    source_device: HandoffSourceDevice
    updated_at: datetime


class InMemoryWorkspaceMixin:
    """Thread-safe in-memory Watchlist, Analyst Notes, Saved Screens, and Handoff operations."""

    _lock: threading.RLock
    _watchlists: dict[UUID, WatchlistRecord]
    _watchlist_items: dict[UUID, list[str]]
    _notes: dict[UUID, AnalystNoteRecord]
    _saved_screens: dict[UUID, SavedScreenRecord]
    _handoffs: dict[UUID, WorkspaceHandoffRecord]

    def list_watchlists(self, user_id: UUID) -> list[WatchlistRecord]:
        with self._lock:
            rows = [w for w in self._watchlists.values() if w.user_id == user_id]
            rows.sort(key=lambda w: (not w.is_default, w.created_at))
            return [
                WatchlistRecord(
                    watchlist_id=w.watchlist_id,
                    user_id=w.user_id,
                    name=w.name,
                    is_default=w.is_default,
                    created_at=w.created_at,
                    updated_at=w.updated_at,
                    items=tuple(self._watchlist_items.get(w.watchlist_id, [])),
                )
                for w in rows
            ]

    def create_watchlist(
        self, *, user_id: UUID, name: str, is_default: bool = False
    ) -> WatchlistRecord:
        now = datetime.now(UTC)
        with self._lock:
            for existing in self._watchlists.values():
                if (
                    existing.user_id == user_id
                    and existing.name.lower() == name.lower()
                ):
                    raise DuplicateResourceError("Watchlist name already exists.")
            wl = WatchlistRecord(
                watchlist_id=uuid4(),
                user_id=user_id,
                name=name,
                is_default=is_default,
                created_at=now,
                updated_at=now,
                items=(),
            )
            self._watchlists[wl.watchlist_id] = wl
            self._watchlist_items[wl.watchlist_id] = []
            return wl

    def update_watchlist(
        self, *, user_id: UUID, watchlist_id: UUID, name: str
    ) -> WatchlistRecord | None:
        with self._lock:
            wl = self._watchlists.get(watchlist_id)
            if wl is None or wl.user_id != user_id:
                return None
            for existing in self._watchlists.values():
                if (
                    existing.user_id == user_id
                    and existing.watchlist_id != watchlist_id
                    and existing.name.lower() == name.lower()
                ):
                    raise DuplicateResourceError("Watchlist name already exists.")
            updated = WatchlistRecord(
                watchlist_id=wl.watchlist_id,
                user_id=wl.user_id,
                name=name,
                is_default=wl.is_default,
                created_at=wl.created_at,
                updated_at=datetime.now(UTC),
                items=tuple(self._watchlist_items.get(watchlist_id, [])),
            )
            self._watchlists[watchlist_id] = updated
            return updated

    def delete_watchlist(self, *, user_id: UUID, watchlist_id: UUID) -> bool:
        with self._lock:
            wl = self._watchlists.get(watchlist_id)
            if wl is None or wl.user_id != user_id:
                return False
            self._watchlists.pop(watchlist_id, None)
            self._watchlist_items.pop(watchlist_id, None)
            return True

    def add_watchlist_item(
        self, *, user_id: UUID, watchlist_id: UUID, ticker: str
    ) -> bool:
        with self._lock:
            wl = self._watchlists.get(watchlist_id)
            if wl is None or wl.user_id != user_id:
                return False
            items = self._watchlist_items.setdefault(watchlist_id, [])
            if ticker in items:
                return False
            items.append(ticker)
            return True

    def remove_watchlist_item(
        self, *, user_id: UUID, watchlist_id: UUID, ticker: str
    ) -> bool:
        with self._lock:
            wl = self._watchlists.get(watchlist_id)
            if wl is None or wl.user_id != user_id:
                return False
            items = self._watchlist_items.get(watchlist_id, [])
            if ticker not in items:
                return False
            items.remove(ticker)
            return True

    def list_notes(
        self, *, user_id: UUID, ticker: str, limit: int, offset: int
    ) -> list[AnalystNoteRecord]:
        with self._lock:
            rows = [
                n
                for n in self._notes.values()
                if n.user_id == user_id and n.ticker == ticker
            ]
            rows.sort(key=lambda n: n.updated_at, reverse=True)
            return rows[offset : offset + limit]

    def list_all_notes_for_user(self, user_id: UUID) -> list[AnalystNoteRecord]:
        with self._lock:
            rows = [n for n in self._notes.values() if n.user_id == user_id]
            rows.sort(key=lambda n: n.updated_at, reverse=True)
            return rows

    def count_notes(self, *, user_id: UUID) -> int:
        with self._lock:
            return sum(1 for n in self._notes.values() if n.user_id == user_id)

    def create_note(
        self,
        *,
        user_id: UUID,
        ticker: str,
        period_end_date: date | None,
        title: str,
        content: str,
    ) -> AnalystNoteRecord:
        now = datetime.now(UTC)
        with self._lock:
            note = AnalystNoteRecord(
                note_id=uuid4(),
                user_id=user_id,
                ticker=ticker,
                period_end_date=period_end_date,
                title=title,
                content=content,
                created_at=now,
                updated_at=now,
            )
            self._notes[note.note_id] = note
            return note

    def update_note(
        self,
        *,
        user_id: UUID,
        ticker: str,
        note_id: UUID,
        title: str | None,
        content: str | None,
        period_end_date: date | None,
        clear_period_end_date: bool = False,
    ) -> AnalystNoteRecord | None:
        with self._lock:
            note = self._notes.get(note_id)
            if note is None or note.user_id != user_id or note.ticker != ticker:
                return None
            next_period = (
                None
                if clear_period_end_date
                else (
                    period_end_date
                    if period_end_date is not None
                    else note.period_end_date
                )
            )
            updated = AnalystNoteRecord(
                note_id=note.note_id,
                user_id=note.user_id,
                ticker=note.ticker,
                period_end_date=next_period,
                title=title if title is not None else note.title,
                content=content if content is not None else note.content,
                created_at=note.created_at,
                updated_at=datetime.now(UTC),
            )
            self._notes[note_id] = updated
            return updated

    def delete_note(self, *, user_id: UUID, ticker: str, note_id: UUID) -> bool:
        with self._lock:
            note = self._notes.get(note_id)
            if note is None or note.user_id != user_id or note.ticker != ticker:
                return False
            self._notes.pop(note_id, None)
            return True

    def list_saved_screens(self, user_id: UUID) -> list[SavedScreenRecord]:
        with self._lock:
            rows = [s for s in self._saved_screens.values() if s.user_id == user_id]
            rows.sort(key=lambda s: s.updated_at, reverse=True)
            return rows

    def create_saved_screen(
        self, *, user_id: UUID, name: str, filters_json: dict[str, object]
    ) -> SavedScreenRecord:
        now = datetime.now(UTC)
        with self._lock:
            for existing in self._saved_screens.values():
                if (
                    existing.user_id == user_id
                    and existing.name.lower() == name.lower()
                ):
                    updated = SavedScreenRecord(
                        screen_id=existing.screen_id,
                        user_id=user_id,
                        name=name,
                        filters_json=dict(filters_json),
                        created_at=existing.created_at,
                        updated_at=now,
                    )
                    self._saved_screens[existing.screen_id] = updated
                    return updated
            screen = SavedScreenRecord(
                screen_id=uuid4(),
                user_id=user_id,
                name=name,
                filters_json=dict(filters_json),
                created_at=now,
                updated_at=now,
            )
            self._saved_screens[screen.screen_id] = screen
            return screen

    def delete_saved_screen(self, *, user_id: UUID, screen_id: UUID) -> bool:
        with self._lock:
            screen = self._saved_screens.get(screen_id)
            if screen is None or screen.user_id != user_id:
                return False
            self._saved_screens.pop(screen_id, None)
            return True

    def get_handoff_state(self, user_id: UUID) -> WorkspaceHandoffRecord | None:
        with self._lock:
            return self._handoffs.get(user_id)

    def upsert_handoff_state(
        self, record: WorkspaceHandoffRecord
    ) -> WorkspaceHandoffRecord:
        with self._lock:
            self._handoffs[record.user_id] = record
            return record


__all__ = [
    "AnalystNoteRecord",
    "DuplicateResourceError",
    "HandoffSourceDevice",
    "InMemoryWorkspaceMixin",
    "SavedScreenRecord",
    "WatchlistRecord",
    "WorkspaceHandoffRecord",
]
