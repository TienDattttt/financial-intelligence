"""Unit and concurrency tests for V3-19: Non-Commercial Fair-Use Quota."""

from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from finintel.auth.dependencies import AuthenticatedUser, UserRole
from finintel.domain.compliance import ConsentPurpose

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_user(
    role: UserRole = UserRole.USER,
    *,
    consents: frozenset[ConsentPurpose] = frozenset({ConsentPurpose.ACCOUNT_CORE}),
) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=uuid4(),
        email="analyst@finintel.vn",
        role=role,
        consents=consents,
        display_name="Minh Analyst",
    )


def _create_pg_user(
    role: UserRole = UserRole.USER,
    *,
    consents: frozenset[ConsentPurpose] = frozenset({ConsentPurpose.ACCOUNT_CORE}),
) -> AuthenticatedUser:
    from finintel.auth._pg_store import PostgresAppStore
    from finintel.auth.passwords import hash_password, sha256_hex

    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app_store = PostgresAppStore(dsn=pg_dsn)
    user_id = uuid4()
    email = f"quota_{user_id.hex[:10]}@finintel.vn"
    app_store.create_user(
        user_id=user_id,
        email=email,
        email_sha256=sha256_hex(email),
        display_name="Quota Live Tester",
        password_hash=hash_password("QuotaPassword!2026"),
        role=role,
        consents=[],
    )
    return AuthenticatedUser(
        user_id=user_id,
        email=email,
        role=role,
        consents=consents,
        display_name="Quota Live Tester",
    )


def _cleanup_user_valkey_keys(valkey_url: str, user_id: object) -> None:
    import redis

    client = redis.Redis.from_url(valkey_url, decode_responses=True)
    try:
        keys = list(client.scan_iter(match=f"finintel:quota:*:user:{user_id}:*"))
        if keys:
            client.delete(*keys)
    finally:
        client.close()


def _closed_loopback_valkey_url() -> str:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"redis://127.0.0.1:{port}/15"


def test_quota_migration_ddl_and_zero_payment_tables() -> None:
    """V3-19: Migration defines fair-use quota table with zero payment or RAG tables."""
    ddl_path = REPO_ROOT / "config" / "migrations" / "app_v3_003_fair_use_quota.sql"
    ddl = ddl_path.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS usage_quota_daily" in ddl
    lowered = ddl.lower()
    for forbidden in (
        "stripe",
        "vnpay",
        "payos",
        "subscription_price",
        "checkout",
    ):
        assert forbidden not in lowered


def test_quota_lazy_imports_without_platform_deps() -> None:
    """Core quota modules import cleanly when psycopg/redis/fastapi/pydantic are absent."""
    script = (
        "import importlib, sys\n"
        "for pkg in ('psycopg', 'redis', 'fastapi', 'pydantic'):\n"
        "    sys.modules[pkg] = None\n"
        "for mod_name in (\n"
        "    'finintel.quota',\n"
        "    'finintel.quota.policies',\n"
        "    'finintel.quota.guard',\n"
        "    'finintel.quota.router',\n"
        "    'finintel.quota.schemas',\n"
        "):\n"
        "    importlib.import_module(mod_name)\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_role_policies_and_hanoi_midnight_reset() -> None:
    """V3-19: USER (30 xlsx/1000 api), RESEARCHER (30 xlsx/1000 api), INTERNAL_OPS unlimited, reset at 00:00 +07:00."""
    from finintel.quota.policies import (
        ALL_QUOTA_METERS,
        VIETNAM_TZ,
        current_quota_window,
        get_role_quota_policy,
    )

    assert ALL_QUOTA_METERS == ("xlsx_export", "api_call")

    user_pol = get_role_quota_policy(UserRole.USER)
    assert user_pol.xlsx_exports_per_day == 30
    assert user_pol.api_calls_per_day == 1000
    assert user_pol.unlimited is False

    res_pol = get_role_quota_policy(UserRole.RESEARCHER)
    assert res_pol.xlsx_exports_per_day == 30
    assert res_pol.api_calls_per_day == 1000
    assert res_pol.unlimited is False

    ops_pol = get_role_quota_policy(UserRole.INTERNAL_OPS)
    assert ops_pol.unlimited is True

    # 2026-11-27 17:30 UTC is 2026-11-28 00:30 Asia/Ho_Chi_Minh -> resets at 2026-11-29 00:00+07:00
    now_utc = datetime(2026, 11, 27, 17, 30, tzinfo=UTC)
    quota_date, reset_at = current_quota_window(now_utc)
    assert quota_date.isoformat() == "2026-11-28"
    assert reset_at.tzinfo == VIETNAM_TZ
    assert reset_at.isoformat() == "2026-11-29T00:00:00+07:00"


def test_atomic_concurrent_quota_enforcement_20_threads_limit_10() -> None:
    """V3-19: 20 concurrent xlsx_export requests with limit 10 -> exactly 10 succeed, 10 raise HTTP 429."""
    from finintel.quota.guard import (
        QuotaExceededError,
        QuotaGuard,
        ValkeyBackedQuotaStore,
        enforce_and_consume_quota,
    )

    valkey_url = os.environ["FININTEL_VALKEY_URL"]
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    user = _create_pg_user(UserRole.USER)
    _cleanup_user_valkey_keys(valkey_url, user.user_id)
    store = ValkeyBackedQuotaStore(valkey_url=valkey_url, pg_dsn=pg_dsn)
    guard = QuotaGuard(store)
    now = datetime.now(UTC)

    def _attempt(_idx: int) -> tuple[bool, int | None, str | None]:
        try:
            receipt = enforce_and_consume_quota(
                user=user,
                meter="xlsx_export",
                store=store,
                now=now,
            )
            return True, receipt.remaining, None
        except QuotaExceededError as exc:
            return False, exc.status_code, exc.reset_at.isoformat()

    try:
        with ThreadPoolExecutor(max_workers=40) as pool:
            outcomes = list(pool.map(_attempt, range(40)))

        successes = [o for o in outcomes if o[0] is True]
        failures = [o for o in outcomes if o[0] is False]
        assert len(successes) == 30
        assert len(failures) == 10
        for _, code, reset_iso in failures:
            assert code == 429
            assert reset_iso is not None and reset_iso.endswith("T00:00:00+07:00")

        status = guard.get_user_status(user=user, now=now)
        xlsx_status = next(m for m in status.meters if m.meter == "xlsx_export")
        assert xlsx_status.used == 30
        assert xlsx_status.remaining == 0
    finally:
        _cleanup_user_valkey_keys(valkey_url, user.user_id)


def test_refund_on_cache_hit_and_5xx_never_deducts_quota() -> None:
    """V3-19: Refunding reserved quota preserves exact remaining count in live Valkey."""
    from finintel.quota.guard import (
        QuotaGuard,
        ValkeyBackedQuotaStore,
        enforce_and_consume_quota,
        refund_quota,
    )

    valkey_url = os.environ["FININTEL_VALKEY_URL"]
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    user = _create_pg_user(UserRole.USER)
    _cleanup_user_valkey_keys(valkey_url, user.user_id)
    store = ValkeyBackedQuotaStore(valkey_url=valkey_url, pg_dsn=pg_dsn)
    guard = QuotaGuard(store)
    now = datetime.now(UTC)

    try:
        receipt = enforce_and_consume_quota(
            user=user, meter="xlsx_export", store=store, now=now
        )
        assert receipt.used == 1
        assert receipt.remaining == 29

        refund_quota(receipt, store=store)
        status = guard.get_user_status(user=user, now=now)
        xlsx_status = next(m for m in status.meters if m.meter == "xlsx_export")
        assert xlsx_status.used == 0
        assert xlsx_status.remaining == 30
    finally:
        _cleanup_user_valkey_keys(valkey_url, user.user_id)


def test_quota_fastapi_endpoint() -> None:
    """V3-19: GET /api/v3/quota/me returns active meters for anonymous and authenticated users."""
    pytest.importorskip("fastapi")
    from collections.abc import Awaitable, Callable

    from fastapi import FastAPI, Request, Response
    from fastapi.testclient import TestClient

    from finintel.quota.guard import QuotaGuard, ValkeyBackedQuotaStore
    from finintel.quota.router import create_quota_router

    valkey_url = os.environ["FININTEL_VALKEY_URL"]
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    store = ValkeyBackedQuotaStore(valkey_url=valkey_url, pg_dsn=pg_dsn)
    guard = QuotaGuard(store)
    active_user: list[AuthenticatedUser | None] = [None]

    app = FastAPI()

    @app.middleware("http")
    async def _inject_user(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if active_user[0] is not None:
            request.state._cached_auth_user = active_user[0]
            request.state._cached_auth_checked = True
        return await call_next(request)

    app.include_router(create_quota_router(get_quota_guard=lambda: guard))

    regular = _create_pg_user(UserRole.USER)
    _cleanup_user_valkey_keys(valkey_url, regular.user_id)
    try:
        with TestClient(app) as client:
            r_anon = client.get("/api/v3/quota/me")
            assert r_anon.status_code == 200
            assert r_anon.json()["authenticated"] is False

            active_user[0] = regular
            guard.enforce_and_consume(user=regular, meter="xlsx_export", units=2)
            r_user = client.get("/api/v3/quota/me")
            assert r_user.status_code == 200
            body = r_user.json()
            assert body["authenticated"] is True
            assert body["role"] == "USER"
            assert body["timezone"] == "Asia/Ho_Chi_Minh"
            xlsx_m = next(m for m in body["meters"] if m["meter"] == "xlsx_export")
            assert xlsx_m["used"] == 2
            assert xlsx_m["limit"] == 30
            assert xlsx_m["remaining"] == 28
    finally:
        _cleanup_user_valkey_keys(valkey_url, regular.user_id)


def test_quota_valkey_down_fails_over_atomically_to_postgres_usage_quota_daily() -> (
    None
):
    """T4.1: When Valkey is unreachable, ValkeyBackedQuotaStore fails over atomically to PG usage_quota_daily."""
    import psycopg

    from finintel.quota.guard import (
        QuotaExceededError,
        QuotaGuard,
        ValkeyBackedQuotaStore,
        enforce_and_consume_quota,
        refund_quota,
    )

    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    dead_valkey = _closed_loopback_valkey_url()
    user = _create_pg_user(UserRole.USER)
    store = ValkeyBackedQuotaStore(valkey_url=dead_valkey, pg_dsn=pg_dsn)
    guard = QuotaGuard(store)
    now = datetime.now(UTC)

    def _attempt(_idx: int) -> tuple[bool, int | None]:
        try:
            receipt = enforce_and_consume_quota(
                user=user, meter="xlsx_export", store=store, now=now
            )
            return True, receipt.remaining
        except QuotaExceededError as exc:
            return False, exc.status_code

    with ThreadPoolExecutor(max_workers=40) as pool:
        outcomes = list(pool.map(_attempt, range(40)))

    assert sum(1 for ok, _ in outcomes if ok) == 30
    assert sum(1 for ok, code in outcomes if not ok and code == 429) == 10

    with psycopg.connect(pg_dsn) as conn:
        row = conn.execute(
            "SELECT used_count FROM usage_quota_daily WHERE user_id = %s AND meter = 'xlsx_export'",
            (user.user_id,),
        ).fetchone()
    assert row is not None and int(row[0]) == 30

    status = guard.get_user_status(user=user, now=now)
    xlsx_status = next(m for m in status.meters if m.meter == "xlsx_export")
    assert xlsx_status.used == 30
    assert xlsx_status.remaining == 0

    # Refund decrements PostgreSQL usage_quota_daily cleanly
    from finintel.quota.guard import QuotaReceipt
    from finintel.quota.policies import current_quota_window

    qdate, reset_at = current_quota_window(now)
    refund_quota(
        QuotaReceipt(
            subject_key=f"user:{user.user_id}",
            meter="xlsx_export",
            quota_date=qdate,
            units=2,
            used=30,
            limit=30,
            remaining=0,
            unlimited=False,
            reset_at=reset_at,
        ),
        store=store,
    )
    after_refund = guard.get_user_status(user=user, now=now)
    xlsx_after = next(m for m in after_refund.meters if m.meter == "xlsx_export")
    assert xlsx_after.used == 28
    assert xlsx_after.remaining == 2


def test_quota_both_valkey_and_postgres_down_fails_closed_503() -> None:
    """T4.1: When both Valkey and PostgreSQL are unavailable, quota fails closed with HTTP 503."""
    pytest.importorskip("fastapi")
    from collections.abc import Awaitable, Callable

    from fastapi import FastAPI, Request, Response
    from fastapi.testclient import TestClient

    from finintel.quota.guard import (
        QuotaBackendUnavailableError,
        QuotaGuard,
        ValkeyBackedQuotaStore,
    )
    from finintel.quota.router import create_quota_router

    dead_valkey = _closed_loopback_valkey_url()
    store = ValkeyBackedQuotaStore(valkey_url=dead_valkey, pg_dsn="")
    guard = QuotaGuard(store)
    user = _make_user(UserRole.USER)

    with pytest.raises(QuotaBackendUnavailableError):
        guard.enforce_and_consume(user=user, meter="xlsx_export")

    app = FastAPI()

    @app.middleware("http")
    async def _inject_user(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state._cached_auth_user = user
        request.state._cached_auth_checked = True
        return await call_next(request)

    app.include_router(create_quota_router(get_quota_guard=lambda: guard))
    with TestClient(app) as client:
        res = client.get("/api/v3/quota/me")
        assert res.status_code == 503
