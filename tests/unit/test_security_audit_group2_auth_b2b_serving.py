"""Regression tests for Group 2 confirmed security audit findings (Auth, PDPL, B2B Gateway & Serving).

Covers 9 confirmed findings from run-1:
1. api-gateway:b2b-keys:owner-tombstone-disable-downgrade-bypass (MEDIUM)
2. finintel:api_gateway:per-key-rate-limit-bypass-via-key-mint-and-rotate (MEDIUM)
3. finintel:api_gateway:raw-statements-gate-bypass-via-v2-endpoint (MEDIUM)
4. finintel:serving:stress-bulkhead-and-cache-bypass-on-open-stress-test (MEDIUM)
5. finintel:api_gateway:unbounded-usage-cardinality-and-unpooled-pg-writes (MEDIUM)
6. finintel:serving:prometheus-unbounded-http-method-label-cardinality (MEDIUM)
7. auth:password-reset:prior-token-retention-non-atomic-confirm (MEDIUM)
8. auth:pdpl-erasure:audit-log-anonymization-linkable-user-id-and-preauth-rows (MEDIUM)
9. finintel:api_gateway:self-minted-raw-statements-scope (LOW)
"""

from __future__ import annotations

import io
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import openpyxl
import polars as pl
import psycopg
import pytest
from fastapi.testclient import TestClient

from finintel.analytics.tables import build_analytics_tables
from finintel.api_gateway._pg_store import PostgresApiGatewayStore
from finintel.api_gateway.keys import generate_api_key
from finintel.auth._pg_store import PostgresAppStore
from finintel.auth._store import ConsentDbRecord
from finintel.auth.dependencies import UserRole
from finintel.auth.email import DeliveryResult
from finintel.auth.passwords import hash_password, sha256_hex, verify_password
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION, ConsentPurpose
from finintel.pipeline.state_store import StateStore
from finintel.serving.api import create_app
from finintel.serving.exports.excel_builder import COMPANY_SHEET_NAMES
from finintel.storage.snapshot_publisher import SnapshotPublisher
from finintel.storage.schemas import (
    ANALYTICS_SCHEMAS,
    AUDIT_QUARANTINE_TABLE,
    FINANCIAL_FACTS_SCHEMA,
    ISSUERS_SCHEMA,
    ML_SCORES_TABLE,
    QUALITY_SUMMARY_TABLE,
)


class _CaptureResetOutbox:
    def __init__(self) -> None:
        self.tokens: list[str] = []

    def send_password_reset_email(
        self, *, to_email: str, reset_token: str, expires_minutes: int
    ) -> DeliveryResult:
        _ = to_email, expires_minutes
        self.tokens.append(reset_token)
        return DeliveryResult(ok=True)


def _publish_hpg_snapshot(data_root: Path) -> Path:
    issuers = pl.DataFrame(
        [
            {
                "issuer_id": "ISS_HPG",
                "ticker": "HPG",
                "exchange": "HOSE",
                "company_name_vn": "Tập đoàn Hòa Phát",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "1700",
                "icb_name_level2": "Tài nguyên Cơ bản",
                "icb_code_level3": "1750",
                "icb_name_level3": "Kim loại",
                "industry_snapshot_date": date(2025, 1, 1),
                "delisted_date": None,
            }
        ],
        schema=ISSUERS_SCHEMA,
    )
    rows = []
    for q_idx in range(1, 13):
        yr = 2023 + (q_idx - 1) // 4
        qtr = ((q_idx - 1) % 4) + 1
        end_month = qtr * 3
        end_day = 31 if end_month in (3, 12) else 30
        p_end = date(yr, end_month, end_day)
        p_start = date(yr, end_month - 2, 1)
        for mid, val in (
            ("BS_TOTAL_ASSETS", 100_000.0 + q_idx * 100),
            ("BS_TOTAL_LIABILITIES", 45_000.0),
            ("BS_TOTAL_EQUITY", 55_000.0 + q_idx * 100),
            ("BS_CURRENT_ASSETS", 50_000.0),
            ("BS_CURRENT_LIABILITIES", 25_000.0),
            ("BS_CASH_AND_EQUIVALENTS", 15_000.0),
            ("BS_SHORT_TERM_DEBT", 10_000.0),
            ("BS_LONG_TERM_DEBT", 15_000.0),
            ("IS_NET_REVENUE", 30_000.0),
            ("IS_GROSS_PROFIT", 6_000.0),
            ("IS_OPERATING_PROFIT", 4_000.0),
            ("IS_INTEREST_EXPENSE", -500.0),
            ("IS_NET_INCOME", 3_000.0),
            ("IS_NET_INCOME_PARENT", 3_000.0),
            ("CF_OPERATING_CASH_FLOW", 3_500.0),
        ):
            rows.append(
                {
                    "issuer_id": "ISS_HPG",
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "QUARTER",
                    "fiscal_year_start_date": date(yr, 1, 1),
                    "period_end_date": p_end,
                    "metric_id": mid,
                    "taxonomy_version": "VAS_TT200_2014",
                    "revision_no": 1,
                    "filing_id": f"FIL_HPG_{yr}_Q{qtr}",
                    "fiscal_year": yr,
                    "fiscal_quarter": qtr,
                    "period_start_date": p_start,
                    "published_at": p_end + timedelta(days=25),
                    "published_at_basis": "EXACT_FILING",
                    "effective_available_at": p_end + timedelta(days=25),
                    "revision_reason": "ORIGINAL",
                    "derivation_method": "REPORTED_DIRECTLY",
                    "audit_status": "AUDITED",
                    "audit_opinion": "UNMODIFIED",
                    "value": val,
                    "ttm_value": val * 4 if not mid.startswith("BS_") else None,
                    "computation_note": None,
                }
            )
    facts = pl.DataFrame(rows, schema=FINANCIAL_FACTS_SCHEMA)
    analytics = build_analytics_tables(facts, issuers, as_of=date(2026, 6, 1))
    state = StateStore(data_root=data_root)
    state.initialize()
    state.start_run("run_g2", "CLI_MANUAL", {}, None)
    SnapshotPublisher(data_root / "published" / "snapshots", state_store=state).publish(
        "snap_g2_001",
        {
            **analytics,
            "issuers.parquet": issuers,
            "financial_facts.parquet": facts,
            ML_SCORES_TABLE: pl.DataFrame(schema=ANALYTICS_SCHEMAS[ML_SCORES_TABLE]),
            QUALITY_SUMMARY_TABLE: pl.DataFrame(
                schema=ANALYTICS_SCHEMAS[QUALITY_SUMMARY_TABLE]
            ),
            AUDIT_QUARANTINE_TABLE: pl.DataFrame(
                schema=ANALYTICS_SCHEMAS[AUDIT_QUARANTINE_TABLE]
            ),
        },
        run_id="run_g2",
    )
    return data_root


def _seed_user(app_store: PostgresAppStore, *, email: str, role: UserRole) -> UUID:
    uid = uuid4()
    app_store.create_user(
        user_id=uid,
        email=email,
        email_sha256=sha256_hex(email),
        display_name=email.split("@")[0],
        password_hash=hash_password("StrongPassword!2026"),
        role=role,
        consents=[
            ConsentDbRecord(
                consent_id=uuid4(),
                user_id=uid,
                purpose=ConsentPurpose.ACCOUNT_CORE,
                policy_version=CURRENT_CONSENT_POLICY_VERSION.version,
                granted=True,
                source_channel="WEB_REGISTER",
                recorded_at=datetime.now(UTC),
                withdrawn_at=None,
            )
        ],
    )
    return uid


def test_c06_b2b_api_key_rejects_disabled_tombstoned_and_downgraded_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-06 (MEDIUM): B2B X-API-Key rejects deactivated, soft-deleted, or downgraded owners."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = _publish_hpg_snapshot(tmp_path)
    app = create_app(data_root=data_root, valkey_url="")
    app_store = PostgresAppStore(app_dsn)
    gw_store = PostgresApiGatewayStore(app_dsn)
    app.state._app_store = app_store
    app.state._api_gateway_store = gw_store

    uid = _seed_user(app_store, email="c06_res@finintel.vn", role=UserRole.RESEARCHER)
    raw_key, prefix, khash = generate_api_key(prefix_mode="res")
    gw_store.create_api_key(
        user_id=uid,
        name="Primary Key",
        key_prefix=prefix,
        key_hash=khash,
        scopes=("read:derived_risk",),
    )

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.get(
                "/api/v3/open/screener", headers={"X-API-Key": raw_key}
            ).status_code
            == 200
        )

        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE users SET is_active = FALSE WHERE user_id = %s", (uid,)
            )
            conn.commit()
        assert (
            client.get(
                "/api/v3/open/screener", headers={"X-API-Key": raw_key}
            ).status_code
            == 401
        )

        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE users SET is_active = TRUE, role = 'USER' WHERE user_id = %s",
                (uid,),
            )
            conn.commit()
        assert (
            client.get(
                "/api/v3/open/screener", headers={"X-API-Key": raw_key}
            ).status_code
            == 401
        )

        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE users SET role = 'RESEARCHER', deleted_at = NOW() WHERE user_id = %s",
                (uid,),
            )
            conn.commit()
        assert (
            client.get(
                "/api/v3/open/screener", headers={"X-API-Key": raw_key}
            ).status_code
            == 401
        )


def test_c11_per_user_rate_limit_key_cap_and_no_revoked_expired_key_revival(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-11 (MEDIUM): Rate limit is shared per user_id across keys/rotations, active keys capped at 5, and dead keys cannot rotate."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = _publish_hpg_snapshot(tmp_path)
    app = create_app(data_root=data_root, valkey_url="")
    app_store = PostgresAppStore(app_dsn)
    gw_store = PostgresApiGatewayStore(app_dsn)
    app.state._app_store = app_store
    app.state._api_gateway_store = gw_store

    uid = _seed_user(app_store, email="c11_res@finintel.vn", role=UserRole.RESEARCHER)

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v3/auth/login",
                json={
                    "email": "c11_res@finintel.vn",
                    "password": "StrongPassword!2026",
                },
            ).status_code
            == 200
        )

        # Mint 5 active keys -> OK; 6th active key -> rejected (429 or 422)
        minted = []
        for idx in range(5):
            r = client.post(
                "/api/v3/b2b/keys",
                headers={"X-Requested-With": "FinIntel-Web"},
                json={"name": f"Key {idx}", "scopes": ["read:derived_risk"]},
            )
            assert r.status_code == 201, r.text
            minted.append(r.json())
        r_sixth = client.post(
            "/api/v3/b2b/keys",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={"name": "Key 6", "scopes": ["read:derived_risk"]},
        )
        assert r_sixth.status_code in (422, 429)

        # Exhaust 30 req/min on Key 0 -> Key 1 MUST ALSO receive 429 (shared user_id budget!)
        k0_plain = minted[0]["plaintext_key"]
        k1_plain = minted[1]["plaintext_key"]
        for _ in range(30):
            assert (
                client.get(
                    "/api/v3/open/screener", headers={"X-API-Key": k0_plain}
                ).status_code
                == 200
            )
        assert (
            client.get(
                "/api/v3/open/screener", headers={"X-API-Key": k0_plain}
            ).status_code
            == 429
        )
        assert (
            client.get(
                "/api/v3/open/screener", headers={"X-API-Key": k1_plain}
            ).status_code
            == 429
        )

        # Revoke Key 2 -> rotating revoked Key 2 MUST fail (404/409), never revive it!
        k2_id = minted[2]["key"]["key_id"]
        assert (
            client.delete(
                f"/api/v3/b2b/keys/{k2_id}",
                headers={"X-Requested-With": "FinIntel-Web"},
            ).status_code
            == 200
        )
        assert client.post(
            f"/api/v3/b2b/keys/{k2_id}/rotate",
            headers={"X-Requested-With": "FinIntel-Web"},
        ).status_code in (404, 409)

        # Expire Key 3 in DB -> rotating expired Key 3 MUST fail (404/409)!
        k3_id = minted[3]["key"]["key_id"]
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE api_keys SET expires_at = NOW() - INTERVAL '5 minutes' WHERE key_id = %s AND user_id = %s",
                (k3_id, uid),
            )
            conn.commit()
        assert client.post(
            f"/api/v3/b2b/keys/{k3_id}/rotate",
            headers={"X-Requested-With": "FinIntel-Web"},
        ).status_code in (404, 409)


def test_c12_and_c21_raw_statements_v2_window_throttle_private_cache_export_and_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-12 & C-21: v2 statements enforces private no-store, periods<=8, IP throttle; xlsx omits raw sheet when disabled; RESEARCHER cannot self-mint read:raw_statements."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    monkeypatch.setenv("FININTEL_ENABLE_RAW_REDISTRIBUTION", "false")
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = _publish_hpg_snapshot(tmp_path)
    app = create_app(data_root=data_root, valkey_url="")
    app_store = PostgresAppStore(app_dsn)
    gw_store = PostgresApiGatewayStore(app_dsn)
    app.state._app_store = app_store
    app.state._api_gateway_store = gw_store

    _seed_user(app_store, email="c21_res@finintel.vn", role=UserRole.RESEARCHER)
    _seed_user(app_store, email="c21_ops@finintel.vn", role=UserRole.INTERNAL_OPS)

    with TestClient(app, base_url="https://testserver") as client:
        # 1. Interactive UI window (periods_limit=8) works with private, no-store Cache-Control
        r_ui = client.get(
            "/api/v2/companies/HPG/statements", params={"periods_limit": 8}
        )
        assert r_ui.status_code == 200
        assert "no-store" in r_ui.headers.get("Cache-Control", "")
        assert "public" not in r_ui.headers.get("Cache-Control", "")

        # 2. Bulk history window (periods_limit=12 > 8) rejected with 403 when raw redistribution disabled
        r_bulk = client.get(
            "/api/v2/companies/HPG/statements", params={"periods_limit": 12}
        )
        assert r_bulk.status_code == 403
        assert "FININTEL_" not in str(r_bulk.json().get("detail", ""))

        # 3. Unauthenticated bulk scraping hits per-IP 429 rate limit
        hit_429 = False
        for _ in range(40):
            resp = client.get(
                "/api/v2/companies/HPG/statements", params={"periods_limit": 4}
            )
            if resp.status_code == 429:
                hit_429 = True
                break
        assert hit_429 is True

        # 4. RESEARCHER login -> self-minting read:raw_statements rejected with 403 even if flag enabled
        monkeypatch.setenv("FININTEL_ENABLE_RAW_REDISTRIBUTION", "true")
        client.post(
            "/api/v3/auth/login",
            json={"email": "c21_res@finintel.vn", "password": "StrongPassword!2026"},
        )
        r_mint_res = client.post(
            "/api/v3/b2b/keys",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={
                "name": "Self Minted Raw",
                "scopes": ["read:derived_risk", "read:raw_statements"],
            },
        )
        assert r_mint_res.status_code == 403

        # 5. Workbook export omits BCTC_Chuan_Hoa when FININTEL_ENABLE_RAW_REDISTRIBUTION=false
        monkeypatch.setenv("FININTEL_ENABLE_RAW_REDISTRIBUTION", "false")
        r_xlsx = client.get("/api/v3/exports/companies/HPG.xlsx")
        assert r_xlsx.status_code == 200
        wb = openpyxl.load_workbook(io.BytesIO(r_xlsx.content), data_only=False)
        assert COMPANY_SHEET_NAMES[1] not in wb.sheetnames
        assert len(wb.sheetnames) == 3

        # 6. INTERNAL_OPS with FININTEL_ENABLE_RAW_REDISTRIBUTION=true CAN mint read:raw_statements
        monkeypatch.setenv("FININTEL_ENABLE_RAW_REDISTRIBUTION", "true")
        client.cookies.clear()
        client.post(
            "/api/v3/auth/login",
            json={"email": "c21_ops@finintel.vn", "password": "StrongPassword!2026"},
        )
        r_mint_ops = client.post(
            "/api/v3/b2b/keys",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={
                "name": "Ops Raw Key",
                "scopes": ["read:derived_risk", "read:raw_statements"],
            },
        )
        assert r_mint_ops.status_code == 201


def test_c14_and_c17_open_api_usage_normalization_429_shedding_pool_and_stress_bulkhead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-14 & C-17: Normalized route template in usage, 0 PG writes on 429, pooled PG store, and open stress-test bulkhead."""
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = _publish_hpg_snapshot(tmp_path)
    monkeypatch.setenv("FININTEL_ENABLE_RAW_REDISTRIBUTION", "false")
    app = create_app(data_root=data_root, valkey_url="")
    app_store = PostgresAppStore(app_dsn)
    gw_store = PostgresApiGatewayStore(app_dsn)
    app.state._app_store = app_store
    app.state._api_gateway_store = gw_store

    uid = _seed_user(app_store, email="c14_res@finintel.vn", role=UserRole.RESEARCHER)
    raw_key, prefix, khash = generate_api_key(prefix_mode="res")
    gw_store.create_api_key(
        user_id=uid,
        name="Metered Key",
        key_prefix=prefix,
        key_hash=khash,
        scopes=("read:derived_risk",),
        rate_limit_per_min=3,
    )

    with TestClient(app, base_url="https://testserver") as client:
        # 1. Saturate app.state.stress_semaphore -> POST /api/v3/open/stress-test MUST return 503!
        sem = app.state.stress_semaphore
        acquired = []
        while sem.acquire(blocking=False):
            acquired.append(True)
        try:
            r_busy = client.post(
                "/api/v3/open/stress-test",
                headers={"X-API-Key": raw_key},
                json={"interest_rate_shock_bps": 100.0},
            )
            assert r_busy.status_code == 503
            assert r_busy.headers.get("Retry-After") == "1"
        finally:
            for _ in acquired:
                sem.release()

        # 2. Trigger 403 on raw statements with concrete ticker path -> stored endpoint must be route template!
        r_403 = client.get(
            "/api/v3/open/companies/HPG/statements",
            headers={"X-API-Key": raw_key},
        )
        assert r_403.status_code == 403

        # 3. Trigger 429 with arbitrary unvalidated ticker path -> 0 4xx rows written for 429!
        for idx in range(5):
            client.get(
                f"/api/v3/open/companies/FAKE_TICKER_PATH_{idx}/risk",
                headers={"X-API-Key": raw_key},
            )

    today = datetime.now(UTC).date()
    usage_rows = gw_store.list_usage(
        uid, from_date=today - timedelta(days=1), to_date=today + timedelta(days=1)
    )
    endpoints = {u.endpoint for u in usage_rows}
    assert all("HPG" not in ep and "FAKE_TICKER" not in ep for ep in endpoints)
    assert "/api/v3/open/companies/{ticker}/statements" in endpoints
    # Only the single 403 request recorded a 4xx row; 429s shed PG write load!
    total_4xx = sum(u.request_count for u in usage_rows if u.status_class == "4xx")
    assert total_4xx == 1
    gw_store.close()


def test_c16_prometheus_method_label_bounded_to_allowlist_or_other(
    tmp_path: Path,
) -> None:
    """C-16 (MEDIUM): Arbitrary HTTP method tokens map to 'OTHER' in Prometheus labels and Caddyfiles block non-standard verbs."""
    from finintel.serving.observability import _normalize_metric_method

    assert _normalize_metric_method("get") == "GET"
    assert _normalize_metric_method("POST") == "POST"
    assert _normalize_metric_method("FOOBAR_CARDINALITY_ATTACK") == "OTHER"
    assert _normalize_metric_method("HACK123") == "OTHER"

    repo_root = Path(__file__).resolve().parents[2]
    for caddy_rel in ("config/gateway/Caddyfile", "config/gateway/Caddyfile.api"):
        caddy_txt = (repo_root / caddy_rel).read_text(encoding="utf-8")
        assert "not method GET HEAD POST PUT PATCH DELETE OPTIONS" in caddy_txt
        assert "respond 405" in caddy_txt
    _ = tmp_path


def test_c07_password_reset_invalidates_prior_tokens_atomic_and_blocks_inactive_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-07 (MEDIUM): Newer reset & password change invalidate prior tokens; inactive/deleted accounts rejected without mutation."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app = create_app(data_root=tmp_path, valkey_url="")
    app_store = PostgresAppStore(app_dsn)
    outbox = _CaptureResetOutbox()
    app.state._app_store = app_store
    app.state._email_sender = outbox

    with TestClient(app, base_url="https://testserver") as client:
        assert (
            client.post(
                "/api/v3/auth/register",
                json={
                    "email": "c07_victim@finintel.vn",
                    "password": "InitialPassword!2026",
                    "display_name": "Victim",
                    "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                    "accept_account_core": True,
                },
            ).status_code
            == 201
        )

        # Issue T1 then T2 -> T1 MUST be invalidated immediately!
        client.post(
            "/api/v3/auth/password-reset/request",
            json={"email": "c07_victim@finintel.vn"},
        )
        client.post(
            "/api/v3/auth/password-reset/request",
            json={"email": "c07_victim@finintel.vn"},
        )
        assert len(outbox.tokens) == 2
        t1, t2 = outbox.tokens[0], outbox.tokens[1]

        r_t1 = client.post(
            "/api/v3/auth/password-reset/confirm",
            json={"token": t1, "new_password": "AttackerPassword!2026"},
        )
        assert r_t1.status_code == 400

        r_t2 = client.post(
            "/api/v3/auth/password-reset/confirm",
            json={"token": t2, "new_password": "VictimRecovered!2026"},
        )
        assert r_t2.status_code == 200

        # Issue T3, then user logs in and changes password -> T3 MUST be invalidated!
        client.post(
            "/api/v3/auth/password-reset/request",
            json={"email": "c07_victim@finintel.vn"},
        )
        t3 = outbox.tokens[-1]
        client.post(
            "/api/v3/auth/login",
            json={
                "email": "c07_victim@finintel.vn",
                "password": "VictimRecovered!2026",
            },
        )
        assert (
            client.post(
                "/api/v3/auth/password-change",
                headers={"X-Requested-With": "FinIntel-Web"},
                json={
                    "current_password": "VictimRecovered!2026",
                    "new_password": "VictimChangedAgain!2026",
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v3/auth/password-reset/confirm",
                json={"token": t3, "new_password": "AttackerReplayT3!2026"},
            ).status_code
            == 400
        )

        # Issue T4, then deactivate account -> confirm(T4) MUST fail 400 without mutating password_hash!
        client.cookies.clear()
        client.post(
            "/api/v3/auth/password-reset/request",
            json={"email": "c07_victim@finintel.vn"},
        )
        t4 = outbox.tokens[-1]
        u = app_store.get_user_by_email("c07_victim@finintel.vn")
        assert u is not None
        hash_before = u.password_hash
        with psycopg.connect(app_dsn) as conn:
            conn.execute(
                "UPDATE users SET is_active = FALSE WHERE user_id = %s", (u.user_id,)
            )
            conn.commit()
        assert (
            client.post(
                "/api/v3/auth/password-reset/confirm",
                json={"token": t4, "new_password": "MutatedWhileDisabled!2026"},
            ).status_code
            == 400
        )
        with psycopg.connect(app_dsn) as conn:
            row = conn.execute(
                "SELECT password_hash FROM users WHERE user_id = %s", (u.user_id,)
            ).fetchone()
        assert row is not None and row[0] == hash_before
        assert verify_password(str(row[0]), "VictimChangedAgain!2026")


def test_c08_pdpl_erasure_scrubs_resource_id_preauth_rows_and_uses_unlinkable_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-08 (MEDIUM): Account erasure clears resource_id, scrubs pre-auth email/IP rows, and uses constant sha256('erased_user')."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app = create_app(data_root=tmp_path, valkey_url="")
    app_store = PostgresAppStore(app_dsn)
    app.state._app_store = app_store

    email = "c08_erase@finintel.vn"
    email_hash = sha256_hex(email)

    with TestClient(app, base_url="https://testserver") as client:
        # Trigger pre-auth audit row (actor_user_id IS NULL, actor_subject_hash = sha256(email))
        client.post(
            "/api/v3/auth/login",
            json={"email": email, "password": "WrongPassword!2026"},
        )

        r_reg = client.post(
            "/api/v3/auth/register",
            json={
                "email": email,
                "password": "EraseMePassword!2026",
                "display_name": "Erase User",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
            },
        )
        assert r_reg.status_code == 201
        uid_str = r_reg.json()["user_id"]

        client.post(
            "/api/v3/auth/login",
            json={"email": email, "password": "EraseMePassword!2026"},
        )
        r_del = client.request(
            "DELETE",
            "/api/v3/auth/me",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={"current_password": "EraseMePassword!2026", "reason": "PDPL test"},
        )
        assert r_del.status_code == 200, r_del.text

    expected_erased_hash = sha256_hex("erased_user")
    forbidden_uid_hash = sha256_hex(f"erased:{uid_str}")

    with psycopg.connect(app_dsn) as conn:
        rows = conn.execute(
            "SELECT actor_user_id, actor_subject_hash, actor_role, resource_id, ip_hash FROM user_audit_logs"
        ).fetchall()

    assert len(rows) >= 3
    for actor_uid, subj_hash, role, res_id, ip_h in rows:
        assert actor_uid is None
        assert role == "ERASED"
        assert subj_hash == expected_erased_hash
        assert subj_hash != forbidden_uid_hash
        assert subj_hash != email_hash
        assert res_id == ""
        assert uid_str not in str(res_id)
        assert str(ip_h).strip() == ""
