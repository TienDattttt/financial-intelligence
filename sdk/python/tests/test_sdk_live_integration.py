"""Live-server integration tests for Python SDK (Phase 5 Task T5.3)."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import polars as pl
import pytest
import redis
import uvicorn
from pydantic import ValidationError

from finintel.analytics.tables import build_analytics_tables
from finintel.api_gateway import DERIVED_RISK_LICENSE_SCOPE, generate_api_key
from finintel.api_gateway._pg_store import PostgresApiGatewayStore
from finintel.auth._pg_store import PostgresAppStore
from finintel.auth.dependencies import UserRole
from finintel.auth.passwords import hash_password, sha256_hex
from finintel.pipeline.state_store import StateStore
from finintel.serving.api import create_app
from finintel.serving.queries._cache import clear_query_caches
from finintel.storage.ducklake_store import DuckLakeStore
from finintel.storage.repository import clear_repository_caches
from finintel.storage.schemas import (
    ANALYTICS_SCHEMAS,
    AUDIT_QUARANTINE_TABLE,
    ML_SCORES_TABLE,
    QUALITY_SUMMARY_TABLE,
)
from finintel_sdk import (
    AsyncFinIntelClient,
    FinIntelClient,
    FinIntelSDKError,
    StressScenarioInput,
)
from tests.real_financial import AS_OF, archived_financials


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def _running_live_api_server(data_root: Path, valkey_url: str) -> Iterator[str]:
    app = create_app(data_root=data_root, duckdb_threads=1, valkey_url=valkey_url)
    port = _free_tcp_port()
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="error",
        lifespan="on",
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                res = httpx.get(f"{base_url}/api/v1/health", timeout=0.5)
                if res.status_code == 200:
                    break
            except httpx.TransportError:
                pass
            time.sleep(0.05)
        else:
            raise RuntimeError("Live uvicorn API server failed to become healthy.")
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def _seed_live_snapshot_and_api_key(data_root: Path) -> tuple[str, str]:
    clear_repository_caches()
    clear_query_caches()
    suffix = uuid4().hex[:8]
    snapshot_id = f"snap_sdk_live_{suffix}"
    run_id = f"run-sdk-{suffix}"

    facts, issuers = archived_financials(("HPG",))
    analytics = build_analytics_tables(facts, issuers, as_of=AS_OF)
    tables: dict[str, pl.DataFrame] = {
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
    }

    state = StateStore(data_root=data_root)
    state.initialize()
    state.start_run(run_id, "CLI_MANUAL", {"source": "fhsc"}, None)
    lake = DuckLakeStore(data_path=data_root / "lakehouse" / "data", state_store=state)
    lake.publish_snapshot(snapshot_id, tables, run_id=run_id)
    state.finish_run(run_id, "SUCCEEDED", snapshot_id)

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app_store = PostgresAppStore(dsn=app_dsn)
    user_id = uuid4()
    email = f"sdk_tester_{suffix}@finintel.vn"
    app_store.create_user(
        user_id=user_id,
        email=email,
        email_sha256=sha256_hex(email),
        display_name="SDK Integration Tester",
        password_hash=hash_password("SdkPassword!2026"),
        role=UserRole.RESEARCHER,
        consents=[],
    )

    gw_store = PostgresApiGatewayStore(dsn=app_dsn)
    plaintext, prefix, key_hash = generate_api_key(prefix_mode="live")
    gw_store.create_api_key(
        user_id=user_id,
        name="Live SDK Test Key",
        key_prefix=prefix,
        key_hash=key_hash,
        scopes=(DERIVED_RISK_LICENSE_SCOPE,),
        rate_limit_per_min=200,
        daily_limit=1000,
        expires_at=datetime(2099, 1, 1, tzinfo=UTC),
    )
    return plaintext, snapshot_id


def test_sdk_stress_contract_bounds_against_live_api(tmp_path: Path) -> None:
    """T5.3: Every valid StressScenarioInput succeeds against live /api/v3/open/stress-test with 0 schema 422s."""
    valkey_url = os.environ["FININTEL_VALKEY_URL"]
    cache = redis.Redis.from_url(valkey_url, decode_responses=True)
    assert cache.ping()
    api_key, snapshot_id = _seed_live_snapshot_and_api_key(tmp_path)

    valid_scenarios = [
        StressScenarioInput(),
        StressScenarioInput(
            scenario_name="Upper Bounds Check",
            interest_rate_shock_bps=1500.0,
            revenue_shock_pct=0.5,
            gross_margin_shock_pp=0.20,
            dso_shock_days=180,
            dio_shock_days=180,
            fx_depreciation_pct=0.50,
            floating_debt_ratio=1.0,
        ),
        StressScenarioInput(
            scenario_name="Lower Bounds Check",
            interest_rate_shock_bps=-500.0,
            revenue_shock_pct=-0.80,
            gross_margin_shock_pp=-0.50,
            dso_shock_days=-90,
            dio_shock_days=-90,
            fx_depreciation_pct=-0.30,
            floating_debt_ratio=0.0,
        ),
        StressScenarioInput(
            scenario_name="FX and Zero Baseline",
            interest_rate_shock_bps=0.0,
            revenue_shock_pct=0.0,
            gross_margin_shock_pp=0.0,
            dso_shock_days=0,
            dio_shock_days=0,
            fx_depreciation_pct=0.10,
            floating_debt_ratio=0.60,
        ),
    ]

    try:
        with _running_live_api_server(tmp_path, valkey_url) as base_url:
            with FinIntelClient(
                api_key=api_key, base_url=base_url, timeout=10.0
            ) as sdk:
                for scenario in valid_scenarios:
                    result = sdk.run_stress_test(scenario)
                    assert result.snapshot_id == snapshot_id
                    assert result.issuers_stressed >= 1

            async def _run_async_checks() -> None:
                async with AsyncFinIntelClient(
                    api_key=api_key, base_url=base_url, timeout=10.0
                ) as async_sdk:
                    for scenario in valid_scenarios:
                        res = await async_sdk.run_stress_test(scenario)
                        assert res.issuers_stressed >= 1

            asyncio.run(_run_async_checks())

            # Out-of-bounds inputs rejected symmetrically on both SDK model & live HTTP 422.
            invalid_payloads: list[dict[str, object]] = [
                {"interest_rate_shock_bps": 1501.0},
                {"gross_margin_shock_pp": 0.25},
                {"fx_depreciation_pct": 0.55},
                {"floating_debt_ratio": 1.2},
                {"scenario_name": "   "},
            ]
            for payload in invalid_payloads:
                with pytest.raises(ValidationError):
                    StressScenarioInput.model_validate(payload)
                raw_res = httpx.post(
                    f"{base_url}/api/v3/open/stress-test",
                    json=payload,
                    headers={"X-API-Key": api_key},
                    timeout=5.0,
                )
                assert raw_res.status_code == 422
    finally:
        keys = list(cache.scan_iter(match=f"finintel:*:{snapshot_id}*"))
        if keys:
            cache.delete(*keys)
        cache.close()


def test_sdk_transport_error_retries_and_wraps_terminal_failures() -> None:
    """T5.3: Sync & async SDK clients retry httpx.TransportError and wrap terminal failures in FinIntelSDKError."""
    payload = {
        "snapshot_id": "snap_flaky_01",
        "license_scope": "read:derived_risk",
        "ticker": "HPG",
        "company_name_vn": "Hòa Phát",
        "accounting_regime": "CORPORATE",
        "statement_scope": "CONSOLIDATED",
        "period_view": "TTM",
        "ml_scores": [],
        "red_flags": [],
        "ratios": [],
        "disclaimer_vi": "Thông tin định lượng tham khảo.",
    }
    body_bytes = json.dumps(payload).encode("utf-8")

    # 1. Real TCP server drops 1st connection cleanly, serves HTTP 200 on 2nd connection.
    flaky_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    flaky_sock.bind(("127.0.0.1", 0))
    flaky_sock.listen(5)
    flaky_port = int(flaky_sock.getsockname()[1])

    def _serve_flaky() -> None:
        for attempt_idx in range(4):
            conn, _ = flaky_sock.accept()
            with conn:
                conn.recv(4096)
                if attempt_idx % 2 == 0:
                    continue
                response = (
                    b"HTTP/1.1 200 OK\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Connection: close\r\n"
                    + f"Content-Length: {len(body_bytes)}\r\n\r\n".encode("ascii")
                    + body_bytes
                )
                conn.sendall(response)

    flaky_thread = threading.Thread(target=_serve_flaky, daemon=True)
    flaky_thread.start()

    try:
        sleeps: list[float] = []
        with FinIntelClient(
            api_key="fi_live_12345678_abcdefghijklmnopqrstuvwxyz",
            base_url=f"http://127.0.0.1:{flaky_port}",
            max_retries=2,
            sleep_fn=sleeps.append,
        ) as sdk:
            report = sdk.get_company_risk("HPG")
            assert report.ticker == "HPG"
            assert sleeps == [0.5]

        async_sleeps: list[float] = []

        async def _async_sleep(sec: float) -> None:
            async_sleeps.append(sec)

        async def _run_async_flaky() -> None:
            async with AsyncFinIntelClient(
                api_key="fi_live_12345678_abcdefghijklmnopqrstuvwxyz",
                base_url=f"http://127.0.0.1:{flaky_port}",
                max_retries=2,
                sleep_fn=_async_sleep,
            ) as async_sdk:
                report = await async_sdk.get_company_risk("HPG")
                assert report.ticker == "HPG"

        asyncio.run(_run_async_flaky())
        assert async_sleeps == [0.5]
    finally:
        flaky_sock.close()

    # 2. Unreachable closed local TCP port triggers exponential backoff and raises FinIntelSDKError.
    closed_port = _free_tcp_port()
    conn_sleeps: list[float] = []
    with FinIntelClient(
        api_key="fi_live_12345678_abcdefghijklmnopqrstuvwxyz",
        base_url=f"http://127.0.0.1:{closed_port}",
        timeout=0.2,
        max_retries=2,
        sleep_fn=conn_sleeps.append,
    ) as sdk:
        with pytest.raises(FinIntelSDKError) as exc_info:
            sdk.get_company_risk("HPG")
        assert exc_info.value.status_code is None
        assert "Transport error" in exc_info.value.detail
    assert conn_sleeps == [0.5, 1.0]

    # 3. Real TCP timeout triggers retry + FinIntelSDKError on AsyncFinIntelClient.
    slow_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    slow_sock.bind(("127.0.0.1", 0))
    slow_sock.listen(5)
    slow_port = int(slow_sock.getsockname()[1])
    held_conns: list[socket.socket] = []

    def _hold_slow() -> None:
        for _ in range(3):
            try:
                conn, _ = slow_sock.accept()
            except OSError:
                break
            held_conns.append(conn)

    threading.Thread(target=_hold_slow, daemon=True).start()
    timeout_sleeps: list[float] = []

    async def _timeout_sleep(sec: float) -> None:
        timeout_sleeps.append(sec)

    async def _run_async_timeout() -> None:
        async with AsyncFinIntelClient(
            api_key="fi_live_12345678_abcdefghijklmnopqrstuvwxyz",
            base_url=f"http://127.0.0.1:{slow_port}",
            timeout=0.05,
            max_retries=1,
            sleep_fn=_timeout_sleep,
        ) as async_sdk:
            with pytest.raises(FinIntelSDKError) as exc_info:
                await async_sdk.get_company_risk("HPG")
            assert exc_info.value.status_code is None

    try:
        asyncio.run(_run_async_timeout())
        assert timeout_sleeps == [0.5]
    finally:
        for conn in held_conns:
            conn.close()
        slow_sock.close()
