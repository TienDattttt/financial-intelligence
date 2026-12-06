"""Pydantic HTTP schemas for ``/api/v3/workspace/*``, ``/api/v3/audit/*``, and ``/api/v3/ops/audit-logs``."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class WatchlistCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


class WatchlistRenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


class ImportLocalWatchlistRequest(BaseModel):
    tickers: list[str] = Field(..., max_length=200)
    watchlist_name: str | None = Field(default=None, max_length=60)


class WatchlistResponseItem(BaseModel):
    watchlist_id: UUID
    name: str
    is_default: bool
    items: list[str]
    created_at: datetime
    updated_at: datetime


class WatchlistLimitsInfo(BaseModel):
    max_watchlists: int
    max_items_per_watchlist: int
    max_notes: int
    max_saved_screens: int


class WatchlistsListResponse(BaseModel):
    watchlists: list[WatchlistResponseItem]
    limits: WatchlistLimitsInfo


class ImportLocalWatchlistResponse(BaseModel):
    watchlist: WatchlistResponseItem
    added_count: int
    skipped_duplicates: int
    truncated_by_limit: int


class AnalystNoteCreateRequest(BaseModel):
    title: str = Field(default="", max_length=120)
    content: str = Field(..., min_length=1, max_length=4000)
    period_end_date: date | None = None


class AnalystNoteUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    content: str | None = Field(default=None, min_length=1, max_length=4000)
    period_end_date: date | None = None
    clear_period_end_date: bool = False


class AnalystNoteItem(BaseModel):
    note_id: UUID
    ticker: str
    period_end_date: date | None = None
    title: str
    content: str
    created_at: datetime
    updated_at: datetime


class AnalystNotesListResponse(BaseModel):
    ticker: str
    notes: list[AnalystNoteItem]


class SavedScreenCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    filters_json: dict[str, object]


class SavedScreenItem(BaseModel):
    screen_id: UUID
    name: str
    filters_json: dict[str, object]
    created_at: datetime
    updated_at: datetime


class SavedScreensListResponse(BaseModel):
    screens: list[SavedScreenItem]


class WorkspaceDeleteResponse(BaseModel):
    status: Literal["DELETED"]
    id: str


class AuditLogItemResponse(BaseModel):
    audit_id: int
    actor_user_id: UUID | None = None
    actor_subject_hash: str
    actor_role: str
    action: str
    resource_type: str
    resource_id: str
    outcome: str
    ip_hash: str
    metadata_json: dict[str, object]
    created_at: datetime


class AuditLogsPageResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[AuditLogItemResponse]


def _has_control_char(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


class WorkspaceHandoffUpdateRequest(BaseModel):
    route: str = Field(..., min_length=1, max_length=160)
    ticker: str | None = Field(default=None, max_length=16)
    tab: str | None = Field(default=None, max_length=32)
    period: str | None = Field(default=None, max_length=32)
    scope: str | None = Field(default=None, max_length=32)
    source_device: Literal["web", "mobile"]

    @field_validator("route")
    @classmethod
    def _validate_route(cls, value: str) -> str:
        if not value.startswith("/") or value.startswith("//"):
            raise ValueError("Route must be an app-relative path starting with '/'.")
        if "://" in value or "\\" in value:
            raise ValueError("Route must not contain URL schemes or backslashes.")
        if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise ValueError("Route must not contain whitespace or control characters.")
        return value

    @field_validator("ticker")
    @classmethod
    def _normalize_ticker(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if _has_control_char(value):
            raise ValueError("Ticker must not contain control characters.")
        cleaned = value.strip().upper()
        if not cleaned:
            return None
        if any(ch.isspace() for ch in cleaned):
            raise ValueError("Ticker must not contain internal whitespace.")
        return cleaned

    @field_validator("tab", "period", "scope")
    @classmethod
    def _normalize_optional_label(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if _has_control_char(value):
            raise ValueError("Field must not contain control characters.")
        cleaned = value.strip()
        return cleaned or None


class WorkspaceHandoffResponse(BaseModel):
    route: str
    ticker: str | None = None
    tab: str | None = None
    period: str | None = None
    scope: str | None = None
    source_device: Literal["web", "mobile"]
    updated_at: datetime


__all__ = [
    "AnalystNoteCreateRequest",
    "AnalystNoteItem",
    "AnalystNoteUpdateRequest",
    "AnalystNotesListResponse",
    "AuditLogItemResponse",
    "AuditLogsPageResponse",
    "ImportLocalWatchlistRequest",
    "ImportLocalWatchlistResponse",
    "SavedScreenCreateRequest",
    "SavedScreenItem",
    "SavedScreensListResponse",
    "WatchlistCreateRequest",
    "WatchlistLimitsInfo",
    "WatchlistRenameRequest",
    "WatchlistResponseItem",
    "WatchlistsListResponse",
    "WorkspaceDeleteResponse",
    "WorkspaceHandoffResponse",
    "WorkspaceHandoffUpdateRequest",
]
