"""Lazy-imported Pydantic HTTP response schemas for ``/api/v3/quota/*``."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from finintel.auth.dependencies import UserRole
from finintel.quota.policies import QuotaMeter


def build_quota_schemas() -> tuple[type[Any], type[Any]]:
    """Build Pydantic schemas lazily so core CI without ``pydantic`` stays green."""
    from pydantic import BaseModel

    class QuotaMeterStatus(BaseModel):
        meter: QuotaMeter
        used: int
        limit: int | None = None
        remaining: int | None = None
        unlimited: bool = False
        reset_at: datetime

    class MyQuotaResponse(BaseModel):
        authenticated: bool
        role: UserRole | Literal["ANONYMOUS"]
        quota_date: date
        timezone: Literal["Asia/Ho_Chi_Minh"]
        reset_at: datetime
        meters: list[QuotaMeterStatus]

    return QuotaMeterStatus, MyQuotaResponse


__all__ = ["build_quota_schemas"]
