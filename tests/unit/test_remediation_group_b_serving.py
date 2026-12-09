"""Unit tests for Group B Serving, Valkey Rate-Limiter, Disclosures A1, and B16 fixes."""

from __future__ import annotations

from datetime import date
import json
import os
from pathlib import Path
import time

import polars as pl
import pytest

from finintel.auth.rate_limit import AuthRateLimiter
from finintel.serving._api_helpers import _get_statements_guard_limiter
from finintel.serving.cache import ValkeyResponseCache
from finintel.serving.queries import DashboardQueryService
from finintel.serving.queries.disclosures import LEADING_DISCLOSURE_EVENTS_SCHEMA
from finintel.storage.repository import ParquetRepository


def test_b3_auth_rate_limiter_env_resolution_preserves_empty_string_local_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B3: AuthRateLimiter reads FININTEL_VALKEY_URL when valkey_url is None, but honors explicit '' override."""
    monkeypatch.setenv("FININTEL_VALKEY_URL", "redis://valkey-internal:6379/0")
    auto_limiter = AuthRateLimiter()
    assert auto_limiter._valkey_url == "redis://valkey-internal:6379/0"

    local_override = AuthRateLimiter(valkey_url="")
    assert local_override._valkey_url is None


def test_b3_v2_statements_guard_reads_valkey_response_cache_public_url_property() -> (
    None
):
    """B3: _get_statements_guard_limiter resolves cache.url from ValkeyResponseCache (not non-existent _valkey_url)."""

    class _FakeState:
        response_cache = ValkeyResponseCache(url="redis://valkey-prod:6379/0")

    class _FakeApp:
        state = _FakeState()

    class _FakeRequest:
        app = _FakeApp()

    limiter = _get_statements_guard_limiter(_FakeRequest())
    assert limiter._valkey_url == "redis://valkey-prod:6379/0"


def test_a1_disclosures_query_prefers_fresher_live_parquet_and_falls_back_to_685(
    tmp_path: Path,
) -> None:
    """A1: DisclosuresQueryMixin.get_leading_disclosure_events reads live leading_disclosure_events.parquet and falls back to _685.parquet."""
    snap_id = "snap_a1_001"
    snap_dir = tmp_path / "published" / "snapshots" / snap_id
    snap_dir.mkdir(parents=True)
    pl.DataFrame(
        {
            "issuer_id": ["ISS_HPG"],
            "ticker": ["HPG"],
            "exchange": ["HOSE"],
            "company_name_vn": ["Hòa Phát"],
            "accounting_regime": ["CORPORATE"],
        }
    ).write_parquet(snap_dir / "issuers.parquet")
    (snap_dir / "snapshot_metadata.json").write_text(
        json.dumps(
            {
                "snapshot_id": snap_id,
                "published_at": "2026-12-01T00:00:00Z",
                "issuer_count": 1,
                "status": "PUBLISHED",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "published" / "active_snapshot.json").write_text(
        json.dumps({"snapshot_id": snap_id}),
        encoding="utf-8",
    )

    reg_dir = tmp_path / "regulatory_ledger"
    reg_dir.mkdir(parents=True)
    legacy_path = reg_dir / "leading_disclosure_events_685.parquet"
    live_path = reg_dir / "leading_disclosure_events.parquet"

    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_HPG",
                "ticker": "HPG",
                "event_date": date(2026, 3, 1),
                "signal_type": "AUDITOR_CHANGE",
                "source_provider": "legacy_685",
                "source_url": "https://example.com/685",
                "raw_headline": "Legacy 685 event",
                "payload_sha256": "1" * 64,
            }
        ],
        schema=LEADING_DISCLOSURE_EVENTS_SCHEMA,
    ).write_parquet(legacy_path)

    svc = DashboardQueryService(ParquetRepository(data_root=tmp_path))

    # Fallback works when only _685.parquet exists:
    df_fallback = svc.get_leading_disclosure_events("HPG")
    assert df_fallback.height == 1
    assert df_fallback["source_provider"][0] == "legacy_685"

    # When live leading_disclosure_events.parquet is written more recently, it takes precedence:
    time.sleep(0.02)
    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_HPG",
                "ticker": "HPG",
                "event_date": date(2026, 11, 15),
                "signal_type": "LATE_FILING_EXPLANATION",
                "source_provider": "live_dagster",
                "source_url": "https://example.com/live",
                "raw_headline": "Live Dagster disclosure event",
                "payload_sha256": "2" * 64,
            }
        ],
        schema=LEADING_DISCLOSURE_EVENTS_SCHEMA,
    ).write_parquet(live_path)
    os.utime(live_path, None)

    df_live = svc.get_leading_disclosure_events("HPG")
    assert df_live.height == 1
    assert df_live["source_provider"][0] == "live_dagster"


def test_b16_bonds_router_uses_dynamic_public_cache_control_and_exports_openapi_accurate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B16: bonds_v3 honors FININTEL_PUBLIC_EDGE_CACHE_SECONDS and exports router OpenAPI states 3-sheet default."""
    from finintel.serving.exports.router import create_exports_router
    from finintel.serving.routers import bonds_v3

    monkeypatch.setenv("FININTEL_PUBLIC_EDGE_CACHE_SECONDS", "900")
    assert "s-maxage=900" in bonds_v3._resolve_bonds_cache_control()

    exports_router = create_exports_router()
    company_route = next(
        r
        for r in exports_router.routes
        if getattr(r, "path", "").endswith("{ticker}.xlsx")
    )
    desc = company_route.responses[200]["description"]
    assert "3-sheet" in desc
    assert "FININTEL_ENABLE_RAW_REDISTRIBUTION" in desc
