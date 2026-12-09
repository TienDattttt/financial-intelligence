"""Unit tests for Group B Email Verification (B9), Workspace Case Parity (B14), HITL Filter Pass-Through (B15), and Private Credit Audit (B16)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from finintel.auth._store import ConsentDbRecord, InMemoryAppStore
from finintel.auth.dependencies import UserRole
from finintel.auth.email import InMemoryEmailOutbox
from finintel.auth.passwords import hash_password, sha256_hex
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION, ConsentPurpose
from finintel.hitl._store import InMemoryHitlStore
from finintel.hitl.service import HitlService
from finintel.private_credit._qg1 import ParsedFactRow
from finintel.private_credit._store import InMemoryPrivateCreditStore
from finintel.serving.api import create_app


def test_b9_email_verification_request_and_confirm_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """B9: User registers with email_verified=False, logs in, requests verification email, confirms token, and /me reports email_verified=True."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    monkeypatch.setenv(
        "FININTEL_EMAIL_VERIFY_SECRET", "test-verify-hmac-secret-32-bytes!!"
    )
    app_store = InMemoryAppStore()
    outbox = InMemoryEmailOutbox()
    app = create_app(data_root=tmp_path, valkey_url="")
    app.state._app_store = app_store
    app.state._email_sender = outbox

    with TestClient(app) as client:
        reg = client.post(
            "/api/v3/auth/register",
            json={
                "email": "verify_me@finintel.vn",
                "password": "VerifyPassword!2026",
                "display_name": "Verify Tester",
                "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                "accept_account_core": True,
                "accept_alert_notifications": False,
            },
        )
        assert reg.status_code == 201, reg.text
        assert reg.json()["email_verified"] is False
        assert reg.json()["email_verified_at"] is None
        uid = reg.json()["user_id"]

        login = client.post(
            "/api/v3/auth/login",
            json={"email": "verify_me@finintel.vn", "password": "VerifyPassword!2026"},
        )
        assert login.status_code == 200, login.text

        req_res = client.post(
            "/api/v3/auth/verify-email/request",
            headers={"X-Requested-With": "FinIntel-Web"},
        )
        assert req_res.status_code == 200, req_res.text
        assert len(outbox.messages) == 1
        raw_token = outbox.messages[-1].token

        # Tampered token must be rejected:
        bad_res = client.post(
            "/api/v3/auth/verify-email/confirm",
            json={"token": raw_token[:-2] + "xx"},
        )
        assert bad_res.status_code in (400, 401)

        conf_res = client.post(
            "/api/v3/auth/verify-email/confirm",
            json={"token": raw_token},
        )
        assert conf_res.status_code == 200, conf_res.text
        assert conf_res.json()["email_verified"] is True
        assert conf_res.json()["email_verified_at"] is not None

        me_res = client.get("/api/v3/auth/me")
        assert me_res.status_code == 200
        assert me_res.json()["email_verified"] is True
        assert me_res.json()["email_verified_at"] is not None

    from uuid import UUID

    logs = app_store.list_user_audit_logs_all(UUID(uid))
    assert any(entry.action == "AUTH_EMAIL_VERIFIED" for entry in logs)


def test_b15_hitl_summarize_passes_filters_to_store() -> None:
    """B15: HitlService.summarize pushes normalized signal_code & icb_code_level2 down to store.list_feedback."""
    mock_store = MagicMock()
    mock_store.list_feedback.return_value = []
    svc = HitlService(store=mock_store)

    svc.summarize(signal_code=" rf_03 ", icb_code_level2=" 1700 ")
    mock_store.list_feedback.assert_called_once_with(
        signal_code="RF_03",
        icb_code_level2="1700",
    )

    # Verify InMemoryHitlStore case-normalized filter parity:
    mem_store = InMemoryHitlStore()
    mem_store.insert_feedback(
        user_id=uuid4(),
        ticker="HPG",
        icb_code_level2="1700",
        period_end_date=date(2025, 12, 31),
        signal_code="RF_03",
        verdict="BENIGN_DOMAIN_EXCEPTION",
        reason_category="SECTOR_STRUCTURAL_NORM",
        note="Chu kỳ đầu tư thép Dung Quất 2",
        citation_page=12,
    )
    matched = mem_store.list_feedback(signal_code=" rf_03 ", icb_code_level2=" 1700 ")
    assert len(matched) == 1


def test_b14_postgres_workspace_mixin_enforces_case_insensitive_watchlist_and_saved_screen_names() -> (
    None
):
    """B14: PostgresWorkspaceMixin checks LOWER(name) for Watchlist duplicates and SavedScreen overwrites."""
    from finintel.auth._store import DuplicateResourceError
    from finintel.workspace._pg_workspace import PostgresWorkspaceMixin

    executed_sql: list[str] = []

    class _FakeCursor:
        def __init__(self, row_queue: list[object]) -> None:
            self._rows = row_queue

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def execute(self, sql: str, params: object = None) -> None:
            _ = params
            executed_sql.append(" ".join(sql.split()))

        def fetchone(self) -> object:
            return self._rows.pop(0) if self._rows else None

    class _FakeConn:
        def __init__(self, rows: list[object]) -> None:
            self._rows = rows

        def __enter__(self) -> _FakeConn:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def cursor(self) -> _FakeCursor:
            return _FakeCursor(self._rows)

        def commit(self) -> None:
            return None

        def rollback(self) -> None:
            return None

    class _Harness(PostgresWorkspaceMixin):
        def __init__(self, rows: list[object]) -> None:
            self._rows = rows

        def _connect(self) -> _FakeConn:
            return _FakeConn(self._rows)

    uid = uuid4()
    h_dup = _Harness(rows=[(1,)])
    with pytest.raises(DuplicateResourceError):
        h_dup.create_watchlist(user_id=uid, name="vn30")
    assert any("LOWER(name) = LOWER(" in s for s in executed_sql)

    executed_sql.clear()
    existing_sid = uuid4()
    now = datetime.now(UTC)
    h_screen = _Harness(
        rows=[
            (existing_sid,),
            (existing_sid, uid, "VN30 Value", {"exchange": "HOSE"}, now, now),
        ]
    )
    saved = h_screen.create_saved_screen(
        user_id=uid, name="VN30 Value", filters_json={"exchange": "HOSE"}
    )
    assert saved.screen_id == existing_sid
    assert any(
        "FROM saved_screens" in s and "LOWER(name) = LOWER(" in s for s in executed_sql
    )


def test_b16_private_credit_score_dossier_records_audit_event(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """B16: Scoring a Private Credit dossier writes PRIVATE_CREDIT_DOSSIER_SCORED to audit logs."""
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    app_store = InMemoryAppStore()
    pc_store = InMemoryPrivateCreditStore()
    uid = uuid4()
    email = "pc_aud@finintel.vn"
    now = datetime.now(UTC)
    app_store.create_user(
        user_id=uid,
        email=email,
        email_sha256=sha256_hex(email),
        display_name="Credit Researcher",
        password_hash=hash_password("CreditPass!2026"),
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
            )
        ],
    )
    pend = date(2025, 12, 31)
    facts = tuple(
        ParsedFactRow(
            statement_type=stype,
            vas_code=code,
            metric_id=mid,
            line_label_vn=mid,
            period_end_date=pend,
            fiscal_year=2025,
            value=val,
        )
        for stype, code, mid, val in (
            ("BALANCE_SHEET", "100", "BS_CURRENT_ASSETS", 25_000_000_000.0),
            ("BALANCE_SHEET", "110", "BS_CASH_AND_EQUIVALENTS", 5_000_000_000.0),
            ("BALANCE_SHEET", "140", "BS_INVENTORIES", 8_000_000_000.0),
            ("BALANCE_SHEET", "270", "BS_TOTAL_ASSETS", 50_000_000_000.0),
            ("BALANCE_SHEET", "300", "BS_TOTAL_LIABILITIES", 20_000_000_000.0),
            ("BALANCE_SHEET", "310", "BS_CURRENT_LIABILITIES", 12_000_000_000.0),
            ("BALANCE_SHEET", "320", "BS_SHORT_TERM_BORROWINGS", 6_000_000_000.0),
            ("BALANCE_SHEET", "338", "BS_LONG_TERM_BORROWINGS", 4_000_000_000.0),
            ("BALANCE_SHEET", "400", "BS_TOTAL_EQUITY", 30_000_000_000.0),
            ("INCOME_STATEMENT", "10", "IS_NET_REVENUE", 60_000_000_000.0),
            ("INCOME_STATEMENT", "11", "IS_COST_OF_GOODS_SOLD", -48_000_000_000.0),
            ("INCOME_STATEMENT", "20", "IS_GROSS_PROFIT", 12_000_000_000.0),
            ("INCOME_STATEMENT", "23", "IS_INTEREST_EXPENSE", -1_000_000_000.0),
            ("INCOME_STATEMENT", "30", "IS_OPERATING_PROFIT", 7_000_000_000.0),
            ("INCOME_STATEMENT", "50", "IS_PROFIT_BEFORE_TAX", 6_000_000_000.0),
            ("INCOME_STATEMENT", "60", "IS_NET_INCOME", 5_000_000_000.0),
            ("CASH_FLOW", "20", "CF_OPERATING_CASH_FLOW", 5_500_000_000.0),
        )
    )
    dossier = pc_store.create_dossier(
        user_id=uid,
        company_name="DN Tư Nhân ABC",
        tax_code="0101234567",
        icb_code_level2="2300",
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        unit_multiplier=1,
        source_filename="abc_2025.xlsx",
        source_sha256="a" * 64,
        qg1_status="PASS",
        qg1_report_json={"status": "PASS"},
        periods=(pend,),
        facts=facts,
    )

    app = create_app(data_root=tmp_path, valkey_url="")
    app.state._app_store = app_store
    app.state._private_credit_store = pc_store

    with TestClient(app) as client:
        login = client.post(
            "/api/v3/auth/login",
            json={"email": email, "password": "CreditPass!2026"},
        )
        assert login.status_code == 200

        scored = client.post(
            f"/api/v3/private-credit/dossiers/{dossier.dossier_id}/score",
            headers={"X-Requested-With": "FinIntel-Web"},
            json={},
        )
        assert scored.status_code == 200, scored.text

        logs = app_store.list_user_audit_logs_all(uid)
        assert any(e.action == "PRIVATE_CREDIT_DOSSIER_SCORED" for e in logs)
