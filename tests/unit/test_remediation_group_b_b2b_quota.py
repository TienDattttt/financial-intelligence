"""Unit tests for Group B B2B Open Stress-Test (B4), api_call Fair-Use Quota (B10), and Webhook Lifecycle (B11)."""

from __future__ import annotations

from datetime import UTC, date, datetime
import json
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import polars as pl
import pytest

from finintel.alerts.dispatcher import WebhookDeliveryResult
from finintel.analytics.comparisons import benchmark_ratios
from finintel.analytics.dupont import add_dupont
from finintel.analytics.intermediates import prepare_periods
from finintel.analytics.ratios import calculate_ratios
from finintel.analytics.red_flags import detect_red_flags
from finintel.api_gateway import generate_api_key
from finintel.api_gateway._memory_store import InMemoryApiGatewayStore
from finintel.auth._store import ConsentDbRecord, InMemoryAppStore
from finintel.auth.dependencies import UserRole
from finintel.auth.passwords import hash_password, sha256_hex
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION, ConsentPurpose
from finintel.quota.guard import InMemoryQuotaStore, QuotaGuard
from finintel.serving.api import create_app
from finintel.storage.schemas import (
    BENCHMARKS_TABLE,
    FILINGS_MANIFEST_SCHEMA,
    FILINGS_MANIFEST_TABLE,
    FINANCIAL_RATIOS_SCHEMA,
    ML_SCORES_SCHEMA,
    ML_SCORES_TABLE,
    RATIO_INTERMEDIATES,
    RATIO_KEY,
    RATIOS_TABLE,
    RED_FLAGS_TABLE,
)


def _seed_shockable_snapshot(data_root: Path, snapshot_id: str = "snap_b4_001") -> None:
    """Seed a highly levered issuer crossing into newly_distressed_under_shock under +400 bps shock (zero A18 imports)."""
    snap_dir = data_root / "published" / "snapshots" / snapshot_id
    snap_dir.mkdir(parents=True, exist_ok=True)
    issuers = pl.DataFrame(
        {
            "issuer_id": ["ISS_LEV"],
            "ticker": ["LEV"],
            "exchange": ["HOSE"],
            "company_name_vn": ["CTCP Đòn Bẩy Cao"],
            "accounting_regime": ["CORPORATE"],
            "icb_code_level2": ["2300"],
            "icb_name_level2": ["Xây dựng"],
            "icb_code_level3": ["2350"],
            "icb_name_level3": ["Vật liệu"],
            "industry_snapshot_date": [date(2025, 1, 1)],
            "delisted_date": [None],
        },
        schema_overrides={"delisted_date": pl.Date},
    )
    issuers.write_parquet(snap_dir / "issuers.parquet")
    metrics = {
        "BS_CURRENT_ASSETS": 35e12,
        "BS_CASH_AND_EQUIVALENTS": 2e12,
        "BS_SHORT_TERM_INVESTMENTS": 0.0,
        "BS_SHORT_TERM_RECEIVABLES": 15e12,
        "BS_TRADE_RECEIVABLES_ST": 14e12,
        "BS_BAD_DEBT_PROVISION_ST": 0.0,
        "BS_INVENTORIES": 18e12,
        "BS_TOTAL_ASSETS": 100e12,
        "BS_TOTAL_LIABILITIES": 78e12,
        "BS_CURRENT_LIABILITIES": 48e12,
        "BS_SHORT_TERM_BORROWINGS": 40e12,
        "BS_TRADE_PAYABLES_ST": 8e12,
        "BS_LONG_TERM_BORROWINGS": 30e12,
        "BS_CONVERTIBLE_BONDS": 0.0,
        "BS_TOTAL_EQUITY": 22e12,
        "BS_ORDINARY_SHARES_CAPITAL": 15e12,
        "BS_TREASURY_SHARES": 0.0,
        "BS_MINORITY_INTEREST": 0.0,
        "IS_NET_REVENUE": 40e12,
        "IS_COST_OF_GOODS_SOLD": -33e12,
        "IS_GROSS_PROFIT": 7e12,
        "IS_SELLING_EXPENSES": -1e12,
        "IS_ADMINISTRATIVE_EXPENSES": -1e12,
        "IS_INTEREST_EXPENSE": -3.1e12,
        "IS_OPERATING_PROFIT": 5e12,
        "IS_PROFIT_BEFORE_TAX": 1.9e12,
        "IS_CURRENT_INCOME_TAX": -0.38e12,
        "IS_DEFERRED_INCOME_TAX": 0.0,
        "IS_NET_INCOME": 1.52e12,
        "IS_NET_INCOME_PARENT": 1.52e12,
        "IS_EPS_BASIC_REPORTED": 500.0,
        "CF_DEPRECIATION_AMORTIZATION": 0.5e12,
        "CF_OPERATING_CASH_FLOW": 1.2e12,
        "CF_CAPITAL_EXPENDITURE": -1.0e12,
    }
    facts = pl.DataFrame(
        [
            {
                "issuer_id": "ISS_LEV",
                "statement_scope": "CONSOLIDATED",
                "period_type": "ANNUAL",
                "fiscal_year_start_date": date(2025, 1, 1),
                "period_end_date": date(2025, 12, 31),
                "metric_id": mid,
                "taxonomy_version": "VAS_TT200_2014",
                "revision_no": 1,
                "filing_id": "FIL_LEV_2025",
                "fiscal_year": 2025,
                "fiscal_quarter": None,
                "period_start_date": date(2025, 1, 1),
                "published_at": date(2026, 2, 10),
                "published_at_basis": "EXACT_FILING",
                "effective_available_at": date(2026, 2, 10),
                "revision_reason": "ORIGINAL",
                "derivation_method": "REPORTED_DIRECTLY",
                "audit_status": "AUDITED",
                "audit_opinion": "UNMODIFIED",
                "value": val,
                "unit": "VND" if mid != "IS_EPS_BASIC_REPORTED" else "VND_PER_SHARE",
                "sign_convention_applied": True,
                "source_line_label_vn": mid,
            }
            for mid, val in metrics.items()
        ],
        schema_overrides={"fiscal_quarter": pl.Int32},
    )
    facts.write_parquet(snap_dir / "financial_facts.parquet")
    facts.write_parquet(snap_dir / "latest_facts.parquet")

    periods = prepare_periods(facts, issuers, as_of=date(2026, 2, 11))
    ratios = add_dupont(calculate_ratios(periods))
    ratios_df = (
        ratios.with_columns(pl.col("_period_available_at").alias("available_at"))
        .with_columns(
            pl.when(pl.col(name).is_finite()).then(pl.col(name)).alias(name)
            for name in (*RATIO_INTERMEDIATES, "net_debt_pure_cash")
        )
        .select(FINANCIAL_RATIOS_SCHEMA.names())
        .sort(RATIO_KEY)
    )
    ratios_df.write_parquet(snap_dir / RATIOS_TABLE)
    benchmark_ratios(ratios).write_parquet(snap_dir / BENCHMARKS_TABLE)
    detect_red_flags(ratios).write_parquet(snap_dir / RED_FLAGS_TABLE)
    pl.DataFrame(schema=ML_SCORES_SCHEMA).write_parquet(snap_dir / ML_SCORES_TABLE)
    pl.DataFrame(schema=FILINGS_MANIFEST_SCHEMA).write_parquet(
        snap_dir / FILINGS_MANIFEST_TABLE
    )
    (snap_dir / "snapshot_metadata.json").write_text(
        json.dumps(
            {
                "snapshot_id": snapshot_id,
                "published_at": "2026-02-11T00:00:00Z",
                "issuer_count": 1,
                "status": "PUBLISHED",
            }
        ),
        encoding="utf-8",
    )
    (data_root / "published" / "active_snapshot.json").write_text(
        json.dumps({"snapshot_id": snapshot_id}),
        encoding="utf-8",
    )


def test_b4_b10_open_stress_test_counts_newly_distressed_rotates_fx_token_and_meters_api_call(
    tmp_path: Path,
) -> None:
    """B4 + B10: /api/v3/open/stress-test counts newly_distressed_under_shock > 0 and increments api_call quota."""
    data_root = tmp_path / "data"
    _seed_shockable_snapshot(data_root)
    app_store = InMemoryAppStore()
    gw_store = InMemoryApiGatewayStore(app_store=app_store)
    quota_guard = QuotaGuard(InMemoryQuotaStore())

    uid = uuid4()
    app_store.create_user(
        user_id=uid,
        email="res_b4@finintel.vn",
        email_sha256=sha256_hex("res_b4@finintel.vn"),
        display_name="Researcher B4",
        password_hash=hash_password("StrongPass!2026"),
        role=UserRole.RESEARCHER,
        consents=[],
    )
    plaintext, prefix, khash = generate_api_key(prefix_mode="res")
    gw_store.create_api_key(
        user_id=uid,
        name="Stress Key",
        key_prefix=prefix,
        key_hash=khash,
        scopes=("read:derived_risk", "write:webhooks"),
    )

    app = create_app(data_root=data_root, valkey_url="")
    app.state._app_store = app_store
    app.state._api_gateway_store = gw_store
    app.state._quota_guard = quota_guard

    with TestClient(app) as client:
        res = client.post(
            "/api/v3/open/stress-test",
            headers={"X-API-Key": plaintext},
            json={
                "interest_rate_shock_bps": 400.0,
                "revenue_shock_pct": -0.20,
                "statement_scope": "CONSOLIDATED",
                "period_type": "ANNUAL",
            },
        )
        assert res.status_code == 200, res.text
        payload = res.json()
        assert payload["newly_distressed_count"] >= 1
        etag_before = res.headers["ETag"]

        # Quota meter api_call must now be 1 for uid!
        used = quota_guard.store.get_subject_used(
            subject_key=f"user:{uid}", meter="api_call"
        )
        assert used == 1

        # Writing newer FX rates file rotates composite token & ETag on /api/v3/open/stress-test:
        fx_dir = data_root / "macro_fx"
        fx_dir.mkdir(parents=True, exist_ok=True)
        pl.DataFrame(
            {
                "rate_date": [date(2026, 2, 12)],
                "currency_pair": ["USD/VND"],
                "central_rate": [25450.0],
            }
        ).write_parquet(fx_dir / "sbv_usd_vnd_rates.parquet")
        res_after_fx = client.post(
            "/api/v3/open/stress-test",
            headers={"X-API-Key": plaintext},
            json={
                "interest_rate_shock_bps": 400.0,
                "revenue_shock_pct": -0.20,
                "statement_scope": "CONSOLIDATED",
                "period_type": "ANNUAL",
            },
        )
        assert res_after_fx.status_code == 200
        assert res_after_fx.headers["ETag"] != etag_before


def test_b11_b2b_webhook_api_key_auth_patch_reactivation_and_retry_attempts(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """B11: X-API-Key with write:webhooks can CRUD/PATCH webhooks, test/PATCH resets is_active=True, and dispatcher retries 3x."""
    from finintel.alerts._store import InMemoryAlertStore
    from finintel.alerts.detector import AlertEvent, AlertEventType
    from finintel.alerts.dispatcher import AlertDispatcher

    data_root = tmp_path / "data"
    _seed_shockable_snapshot(data_root)
    app_store = InMemoryAppStore()
    gw_store = InMemoryApiGatewayStore(app_store=app_store)
    uid = uuid4()
    now = datetime.now(UTC)
    app_store.create_user(
        user_id=uid,
        email="wh_b11@finintel.vn",
        email_sha256=sha256_hex("wh_b11@finintel.vn"),
        display_name="Webhook Owner",
        password_hash=hash_password("StrongPass!2026"),
        role=UserRole.RESEARCHER,
        consents=[
            ConsentDbRecord(
                consent_id=uuid4(),
                user_id=uid,
                purpose=ConsentPurpose.ACCOUNT_CORE,
                policy_version=CURRENT_CONSENT_POLICY_VERSION.version,
                granted=True,
                source_channel="WEB",
                recorded_at=now,
                withdrawn_at=None,
            ),
            ConsentDbRecord(
                consent_id=uuid4(),
                user_id=uid,
                purpose=ConsentPurpose.ALERT_NOTIFICATIONS,
                policy_version=CURRENT_CONSENT_POLICY_VERSION.version,
                granted=True,
                source_channel="WEB",
                recorded_at=now,
                withdrawn_at=None,
            ),
        ],
    )
    plaintext, prefix, khash = generate_api_key(prefix_mode="res")
    gw_store.create_api_key(
        user_id=uid,
        name="Webhook Manager Key",
        key_prefix=prefix,
        key_hash=khash,
        scopes=("write:webhooks",),
    )

    from finintel.api_gateway import _webhooks_router as wh_mod

    monkeypatch.setattr(
        wh_mod,
        "validate_webhook_url",
        lambda url, resolver=None: (url, ("93.184.216.34",)),
    )
    monkeypatch.setattr(
        wh_mod,
        "send_signed_webhook",
        lambda **_kw: WebhookDeliveryResult(
            delivered=True,
            http_status=200,
            attempts=1,
            signature_header="t=1,v1=abc",
            error_code=None,
            error_detail=None,
        ),
    )

    app = create_app(data_root=data_root, valkey_url="")
    app.state._app_store = app_store
    app.state._api_gateway_store = gw_store

    with TestClient(app) as client:
        created = client.post(
            "/api/v3/b2b/webhooks",
            headers={"X-API-Key": plaintext},
            json={
                "label": "Primary SIEM",
                "url": "https://hooks.institution.example/finintel",
                "secret_hmac": "super_secret_hmac_key_2026",
                "event_types": ["RISK_TIER_UPGRADE"],
            },
        )
        assert created.status_code == 201, created.text
        ep_uuid = UUID(created.json()["webhook"]["endpoint_id"])

        # Simulate 5 consecutive failures tripping circuit breaker (is_active -> False):
        for _ in range(5):
            gw_store.update_webhook_delivery(
                ep_uuid,
                http_status=502,
                error="HTTP 502",
                delivered_at=None,
            )
        tripped = gw_store.get_webhook(uid, ep_uuid)
        assert tripped is not None and tripped.is_active is False

        # Successful POST /test must restore is_active = True!
        tested = client.post(
            f"/api/v3/b2b/webhooks/{ep_uuid}/test",
            headers={"X-API-Key": plaintext},
        )
        assert tested.status_code == 200, tested.text
        recovered = gw_store.get_webhook(uid, ep_uuid)
        assert recovered is not None
        assert recovered.is_active is True

        # PATCH updates event_types & label cleanly:
        patched = client.patch(
            f"/api/v3/b2b/webhooks/{ep_uuid}",
            headers={"X-API-Key": plaintext},
            json={
                "label": "Updated SIEM",
                "event_types": ["RISK_TIER_UPGRADE", "MERTON_DTD_BREACH"],
            },
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["label"] == "Updated SIEM"
        assert set(patched.json()["event_types"]) == {
            "RISK_TIER_UPGRADE",
            "MERTON_DTD_BREACH",
        }

    # Verify AlertDispatcher retries B2B webhook up to 3 attempts on transient 502:
    from finintel.alerts import dispatcher as disp_mod

    b2b_attempts = [0]

    def _flaky_b2b_send(**_kw: object) -> WebhookDeliveryResult:
        b2b_attempts[0] += 1
        ok = b2b_attempts[0] >= 3
        return WebhookDeliveryResult(
            delivered=ok,
            http_status=200 if ok else 502,
            attempts=1,
            signature_header="t=1,v1=abc",
            error_code=None if ok else "HTTP_502",
            error_detail=None if ok else "HTTP 502",
        )

    monkeypatch.setattr(disp_mod, "send_signed_webhook", _flaky_b2b_send)
    dispatcher = AlertDispatcher(
        alert_store=InMemoryAlertStore(app_store=app_store),
        b2b_webhook_store=gw_store,
        max_webhook_attempts=3,
        backoff_base_seconds=0.0,
    )
    summary = dispatcher.dispatch_events(
        [
            AlertEvent(
                dedup_key="f" * 64,
                snapshot_id="snap_b11",
                ticker="LEV",
                event_type=AlertEventType.RISK_TIER_UPGRADE,
                severity="HIGH",
                title_vi="LEV: Chuyển nhóm rủi ro định lượng R2 -> R4",
                evidence={"previous_tier": "R2", "current_tier": "R4"},
                detected_at=now,
            )
        ],
        now_utc=now,
    )
    assert b2b_attempts[0] == 3
    assert summary.webhooks_sent == 1
