"""Unit and integration tests for P0 Task 4: VPS alert-dispatcher runner & 4 GB compose rebalance."""

from __future__ import annotations

import importlib
import json
import os
import re
import socket
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import psycopg
import pytest

yaml: Any = importlib.import_module("yaml")

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_PATH = REPO_ROOT / "docker-compose.vps-api.yml"

_DEFAULT_MEM_RE = re.compile(r"^(?:\$\{[A-Z0-9_]+:-)?(\d+)([mMgG])\}?$")


def _parse_default_mem_mb(raw: object) -> int:
    text = str(raw).strip()
    match = _DEFAULT_MEM_RE.fullmatch(text)
    if match is None:
        raise AssertionError(f"Unsupported mem_limit format: {raw!r}")
    value = int(match.group(1))
    unit = match.group(2).lower()
    return value * 1024 if unit == "g" else value


def _make_issuers(tickers: list[str]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "issuer_id": [f"ISS_{t}" for t in tickers],
            "ticker": tickers,
            "exchange": ["HOSE" for _ in tickers],
            "company_name_vn": [f"Công ty {t}" for t in tickers],
            "accounting_regime": ["CORPORATE" for _ in tickers],
            "icb_code_level2": ["1700" for _ in tickers],
            "icb_name_level2": ["Tài nguyên" for _ in tickers],
            "icb_code_level3": ["1750" for _ in tickers],
            "icb_name_level3": ["Kim loại" for _ in tickers],
            "industry_snapshot_date": [date(2025, 1, 1) for _ in tickers],
            "delisted_date": [None for _ in tickers],
        },
        schema_overrides={"delisted_date": pl.Date},
    )


def _make_filing_row(
    ticker: str,
    *,
    period_end: date,
    filing_id: str,
    revision_no: int = 1,
) -> dict[str, object]:
    return {
        "filing_id": filing_id,
        "issuer_id": f"ISS_{ticker}",
        "ticker_at_filing": ticker,
        "source_provider": "fhsc",
        "connector_name": "fhsc_oapi",
        "statement_type": "FULL",
        "statement_scope": "CONSOLIDATED",
        "period_type": "QUARTER",
        "period_end_date": period_end,
        "published_at": date(2026, 4, 20),
        "published_at_basis": "EXACT_FILING",
        "effective_available_at": date(2026, 4, 20),
        "audit_status": "AUDITED",
        "audit_opinion": "UNMODIFIED",
        "revision_no": revision_no,
        "revision_reason": "ORIGINAL" if revision_no == 1 else "AUDITED_UPDATE",
        "canonical_content_sha256": "a" * 64,
        "payload_file_sha256": "b" * 64,
    }


def _make_ml_row(
    ticker: str,
    *,
    period_end: date,
    risk_tier: str,
    filing_id: str,
) -> dict[str, object]:
    return {
        "issuer_id": f"ISS_{ticker}",
        "statement_scope": "CONSOLIDATED",
        "period_type": "QUARTER",
        "period_end_date": period_end,
        "filing_id": filing_id,
        "model_role": "PRIMARY",
        "altman_z_double_prime": 1.2,
        "altman_em_score": 1.0,
        "altman_zone": "GREY_ZONE",
        "piotroski_f_score": 4,
        "piotroski_valid_components_count": 8,
        "beneish_m8_score": -2.1,
        "beneish_flag": "NORMAL",
        "pca_pc1": 0.0,
        "pca_pc2": 0.0,
        "pca_pc3": 0.0,
        "cluster_id": 1,
        "cluster_archetype_name": "Balanced",
        "anomaly_score_raw": 0.1,
        "anomaly_percentile_rank": 0.2,
        "statistical_outlier_flag": False,
        "anomaly_flag": "NORMAL",
        "distress_risk_score": 0.3,
        "calibrated_distress_prob": 0.12,
        "pd_display_suppressed": False,
        "risk_tier": risk_tier,
        "risk_market_percentile": 70.0,
        "market_base_rate": 0.04,
        "relative_risk_lift": 3.0,
        "model_version": "v2.0",
        "shap_top_drivers_json": "{}",
    }


def _make_red_flag_row(
    ticker: str,
    *,
    period_end: date,
    flag_code: str,
    severity: str,
    title_vn: str,
    filing_id: str,
) -> dict[str, object]:
    return {
        "issuer_id": f"ISS_{ticker}",
        "statement_scope": "CONSOLIDATED",
        "period_type": "QUARTER",
        "period_end_date": period_end,
        "flag_code": flag_code,
        "severity": severity,
        "flag_title_vn": title_vn,
        "explanation_text_vn": "Chi tiết kiểm tra.",
        "evidence_json": "{}",
        "filing_id": filing_id,
    }


def _make_ratios_row(ticker: str, *, period_end: date, filing_id: str) -> pl.DataFrame:
    from finintel.storage.schemas import FINANCIAL_RATIOS_SCHEMA

    row: dict[str, object] = {}
    for col, dtype in FINANCIAL_RATIOS_SCHEMA.items():
        if col == "issuer_id":
            row[col] = f"ISS_{ticker}"
        elif col == "ticker":
            row[col] = ticker
        elif col == "accounting_regime":
            row[col] = "CORPORATE"
        elif col == "statement_scope":
            row[col] = "CONSOLIDATED"
        elif col == "period_type":
            row[col] = "QUARTER"
        elif col == "fiscal_year":
            row[col] = period_end.year
        elif col == "fiscal_quarter":
            row[col] = (period_end.month - 1) // 3 + 1
        elif col == "period_end_date":
            row[col] = period_end
        elif col == "filing_id":
            row[col] = filing_id
        elif col == "taxonomy_version":
            row[col] = "VAS_TT200_2014"
        elif col == "source_filing_ids":
            row[col] = [filing_id]
        elif col == "eps_estimate_basis":
            row[col] = "REPORTED"
        elif col == "shares_source":
            row[col] = "EXCHANGE"
        elif col == "available_at":
            row[col] = date(2026, 4, 20)
        elif col == "dupont_valid_flag":
            row[col] = True
        elif dtype == pl.Boolean:
            row[col] = False
        elif dtype == pl.Float64:
            row[col] = 0.1
        elif col.endswith("_flag"):
            row[col] = "OK"
        else:
            row[col] = "OK"
    return pl.DataFrame([row], schema=FINANCIAL_RATIOS_SCHEMA)


def test_vps_runner_loads_all_six_tables_and_wires_b2b_and_expo_push(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P0-T4: VPS runner loads all 6 tables sequentially, closes DuckDB + gc.collect, fires all 5 types + B2B + Expo Push, and advances watermark only on success."""
    pytest.importorskip("argon2")
    from finintel.alerts._expo_push import EXPO_PUSH_ENDPOINT, ExpoPushAdapter
    from finintel.alerts._pg_store import PostgresAlertStore
    from finintel.alerts._store import AlertSubscriptionUpsert
    from finintel.alerts.detector import AlertEventType
    from finintel.alerts.dispatcher import AlertDispatcher, verify_webhook_signature
    from finintel.alerts.vps_runner import run_once
    from finintel.api_gateway._pg_store import PostgresApiGatewayStore
    from finintel.auth._pg_store import PostgresAppStore
    from finintel.auth.rate_limit import AuthRateLimiter
    from finintel.auth.service import AuthService
    from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
    from finintel.pipeline.state_store import PostgresStateStore
    from finintel.storage.ducklake_store import DuckLakeStore
    from finintel.storage.schemas import (
        FILINGS_MANIFEST_SCHEMA,
        FILINGS_MANIFEST_TABLE,
        ML_SCORES_SCHEMA,
        ML_SCORES_TABLE,
        RATIOS_TABLE,
        RED_FLAGS_TABLE,
        REGULATORY_EVENTS_SCHEMA,
    )
    from finintel.workspace.service import WorkspaceService

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    ducklake_dsn = os.environ["FININTEL_DUCKLAKE_PG_DSN"]
    data_root = tmp_path / "vps_data"
    lake_data = data_root / "lakehouse" / "data"
    reg_dir = data_root / "regulatory_ledger"
    mp_dir = data_root / "market_prices"
    reg_dir.mkdir(parents=True, exist_ok=True)
    mp_dir.mkdir(parents=True, exist_ok=True)

    # Set up subscriber watching all 5 tickers + Expo Push device + B2B webhook
    app_store = PostgresAppStore(app_dsn)
    auth_svc = AuthService(app_store, rate_limiter=AuthRateLimiter())
    ws_svc = WorkspaceService(app_store)
    alert_store = PostgresAlertStore(app_dsn)
    gw_store = PostgresApiGatewayStore(app_dsn)

    user = auth_svc.register(
        email="vps-subscriber@finintel.local",
        password="StrongPassword!123",
        display_name="VPS Analyst",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            "UPDATE users SET role = 'RESEARCHER' WHERE user_id = %s",
            (user.user_id,),
        )
        conn.commit()
    session = auth_svc.login(
        email="vps-subscriber@finintel.local", password="StrongPassword!123"
    )
    auth_ctx = auth_svc.authenticate_session_token(session.session_token)
    assert auth_ctx is not None
    wl = ws_svc.create_watchlist(user=auth_ctx, name="Core")
    for tk in ("AAA", "BBB", "CCC", "DDD", "EEE"):
        ws_svc.add_ticker(user=auth_ctx, watchlist_id=wl.watchlist_id, ticker=tk)

    alert_store.upsert_subscription(
        AlertSubscriptionUpsert(
            user_id=user.user_id,
            event_types=tuple(AlertEventType),
            in_app_enabled=True,
            push_enabled=True,
        )
    )
    alert_store.upsert_push_device(
        user_id=user.user_id,
        session_id=auth_ctx.session_id,
        expo_push_token="ExponentPushToken[vps-runner-test-001]",
        platform="ios",
        device_label="iPhone 16",
    )
    webhook_secret = "b2b_whsec_vps_runner_test_123"
    webhook_ep = gw_store.create_webhook(
        user_id=user.user_id,
        label="VPS B2B Receiver",
        url="https://hooks.example.com/finintel-b2b",
        secret_hmac=webhook_secret,
        event_types=(
            AlertEventType.REGULATORY_EVENT_ISSUED.value,
            AlertEventType.MERTON_DTD_BREACH.value,
        ),
    )

    # Publish snap_1 to DuckLake
    state_store = PostgresStateStore(dsn=app_dsn)
    state_store.initialize()
    dl_store = DuckLakeStore(lake_data, state_store=state_store)

    issuers = _make_issuers(["AAA", "BBB", "CCC", "DDD", "EEE", "UNCH"])
    p1 = date(2025, 9, 30)
    p2 = date(2025, 12, 31)

    prev_filings = pl.DataFrame(
        [
            _make_filing_row("AAA", period_end=p1, filing_id="FIL_AAA_Q3"),
            _make_filing_row("BBB", period_end=p1, filing_id="FIL_BBB_Q3"),
            _make_filing_row("UNCH", period_end=p1, filing_id="FIL_UNCH_Q3"),
        ],
        schema=FILINGS_MANIFEST_SCHEMA,
    )
    prev_ml = pl.DataFrame(
        [
            _make_ml_row("BBB", period_end=p1, risk_tier="R2", filing_id="FIL_BBB_Q3"),
            _make_ml_row(
                "UNCH", period_end=p1, risk_tier="R2", filing_id="FIL_UNCH_Q3"
            ),
        ],
        schema=ML_SCORES_SCHEMA,
    )
    prev_rf = pl.DataFrame(
        [
            _make_red_flag_row(
                "UNCH",
                period_end=p1,
                flag_code="RF_01_NEGATIVE_OCF_PROFIT",
                severity="MEDIUM",
                title_vn="Dòng tiền HĐKD âm trong khi lợi nhuận dương",
                filing_id="FIL_UNCH_Q3",
            )
        ]
    )
    ratios_1 = _make_ratios_row("AAA", period_end=p1, filing_id="FIL_AAA_Q3")

    state_store.start_run("run_snap_1", "CLI_MANUAL", {}, None)
    ver_1 = dl_store.publish_snapshot(
        "snap_1",
        {
            "issuers.parquet": issuers,
            RATIOS_TABLE: ratios_1,
            FILINGS_MANIFEST_TABLE: prev_filings,
            ML_SCORES_TABLE: prev_ml,
            RED_FLAGS_TABLE: prev_rf,
        },
        run_id="run_snap_1",
    )

    # Initial extension port state on data_root (Merton DTD healthy before snap_2)
    pl.DataFrame(
        {
            "issuer_id": ["ISS_EEE", "ISS_UNCH"],
            "trade_date": [date(2026, 4, 18), date(2026, 4, 18)],
            "merton_dtd": [1.85, 2.40],
            "dtd_flag": ["VALID", "VALID"],
        }
    ).write_parquet(mp_dir / "merton_dtd.parquet")

    monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "1")
    monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", "vps")

    # Cycle 1: First boot seeds watermark without blasting backlog
    first_res = run_once(
        app_pg_dsn=app_dsn,
        ducklake_pg_dsn=ducklake_dsn,
        data_root=data_root,
        storage_backend="ducklake",
    )
    assert first_res.status == "FIRST_BOOT_WATERMARKED"
    assert first_res.snapshot_id == "snap_1"
    assert first_res.events_count == 0
    _, total_notifs_1, _ = alert_store.list_notifications(user.user_id)
    assert total_notifs_1 == 0

    with psycopg.connect(app_dsn) as conn:
        wm_row = conn.execute(
            "SELECT last_snapshot_id, last_ducklake_version FROM alert_dispatch_watermark WHERE dispatcher_key = 'vps_primary'"
        ).fetchone()
    assert wm_row == ("snap_1", ver_1)

    # Publish snap_2 + update extension ports (regulatory_events + merton_dtd breach)
    curr_filings = pl.DataFrame(
        [
            _make_filing_row("AAA", period_end=p1, filing_id="FIL_AAA_Q3"),
            _make_filing_row(
                "AAA", period_end=p2, filing_id="FIL_AAA_Q4", revision_no=2
            ),
            _make_filing_row("BBB", period_end=p1, filing_id="FIL_BBB_Q3"),
            _make_filing_row("UNCH", period_end=p1, filing_id="FIL_UNCH_Q3"),
        ],
        schema=FILINGS_MANIFEST_SCHEMA,
    )
    curr_ml = pl.DataFrame(
        [
            _make_ml_row("BBB", period_end=p2, risk_tier="R4", filing_id="FIL_BBB_Q4"),
            _make_ml_row(
                "UNCH", period_end=p1, risk_tier="R2", filing_id="FIL_UNCH_Q3"
            ),
        ],
        schema=ML_SCORES_SCHEMA,
    )
    curr_rf = pl.DataFrame(
        [
            _make_red_flag_row(
                "UNCH",
                period_end=p1,
                flag_code="RF_01_NEGATIVE_OCF_PROFIT",
                severity="MEDIUM",
                title_vn="Dòng tiền HĐKD âm trong khi lợi nhuận dương",
                filing_id="FIL_UNCH_Q3",
            ),
            _make_red_flag_row(
                "CCC",
                period_end=p2,
                flag_code="RF_10_POST_AUDIT_PROFIT_DOWNGRADE",
                severity="HIGH",
                title_vn="Lợi nhuận sau kiểm toán giảm mạnh (RF_10_POST_AUDIT_PROFIT_DOWNGRADE)",
                filing_id="FIL_CCC_Q4",
            ),
        ]
    )
    ratios_2 = _make_ratios_row("AAA", period_end=p2, filing_id="FIL_AAA_Q4")

    state_store.start_run("run_snap_2", "CLI_MANUAL", {}, None)
    ver_2 = dl_store.publish_snapshot(
        "snap_2",
        {
            "issuers.parquet": issuers,
            RATIOS_TABLE: ratios_2,
            FILINGS_MANIFEST_TABLE: curr_filings,
            ML_SCORES_TABLE: curr_ml,
            RED_FLAGS_TABLE: curr_rf,
        },
        run_id="run_snap_2",
    )

    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_DDD",
                "event_date": date(2026, 4, 21),
                "effective_from": date(2026, 4, 22),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
                "exchange_delisted_from": None,
                "source_provider": "hsx",
                "source_url": "https://www.hsx.vn/notice/123",
                "raw_headline": "Đưa cổ phiếu DDD vào diện kiểm soát",
                "payload_sha256": "c" * 64,
            }
        ],
        schema=REGULATORY_EVENTS_SCHEMA,
    ).write_parquet(reg_dir / "regulatory_events.parquet")

    pl.DataFrame(
        {
            "issuer_id": ["ISS_EEE", "ISS_UNCH", "ISS_EEE", "ISS_UNCH"],
            "trade_date": [
                date(2026, 4, 18),
                date(2026, 4, 18),
                date(2026, 4, 21),
                date(2026, 4, 21),
            ],
            "merton_dtd": [1.85, 2.40, 1.12, 2.38],
            "dtd_flag": ["VALID", "VALID", "VALID", "VALID"],
        }
    ).write_parquet(mp_dir / "merton_dtd.parquet")

    # Failure in dispatcher must NOT advance watermark
    class _FailingDispatcher:
        def dispatch_events(
            self, events: object, *, entry_point: str = "vps_runner"
        ) -> object:
            _ = (events, entry_point)
            raise RuntimeError("simulated dispatch failure")

    with pytest.raises(RuntimeError, match="simulated dispatch failure"):
        run_once(
            app_pg_dsn=app_dsn,
            ducklake_pg_dsn=ducklake_dsn,
            data_root=data_root,
            storage_backend="ducklake",
            dispatcher_factory=lambda _dsn: _FailingDispatcher(),
        )
    with psycopg.connect(app_dsn) as conn:
        wm_after_fail = conn.execute(
            "SELECT last_snapshot_id FROM alert_dispatch_watermark WHERE dispatcher_key = 'vps_primary'"
        ).fetchone()
    assert wm_after_fail == ("snap_1",)

    # Verify DuckDB bounded settings (200MB, threads=1), closed before gc.collect() + dispatch
    import gc as gc_mod
    import finintel.alerts._vps_snapshot_loader as loader_mod

    timeline: list[str] = []
    real_open_duckdb = loader_mod.open_bounded_duckdb
    real_gc_collect = gc_mod.collect

    def _spied_open_duckdb(
        *,
        memory_limit: str = loader_mod.DEFAULT_DUCKDB_MEMORY_LIMIT,
        threads: int = loader_mod.DEFAULT_DUCKDB_THREADS,
    ) -> Any:
        assert memory_limit == "200MB"
        assert threads == 1
        con = real_open_duckdb(memory_limit=memory_limit, threads=threads)
        timeline.append("duckdb_open")
        orig_close = con.close

        def _wrapped_close() -> None:
            timeline.append("duckdb_close")
            orig_close()

        class _ConnProxy:
            def execute(self, query: str, parameters: object = None) -> object:
                if parameters is None:
                    return con.execute(query)
                return con.execute(query, parameters)

            def close(self) -> None:
                _wrapped_close()

        return _ConnProxy()

    def _spied_gc_collect() -> int:
        timeline.append("gc_collect")
        return real_gc_collect()

    monkeypatch.setattr(loader_mod, "open_bounded_duckdb", _spied_open_duckdb)
    monkeypatch.setattr(gc_mod, "collect", _spied_gc_collect)

    # Successful dispatch with real AlertDispatcher + B2B webhook + Expo Push
    webhook_requests: list[tuple[bytes, str, dict[str, object]]] = []
    expo_batches: list[list[dict[str, object]]] = []

    def _public_resolver(
        host: str, port: int, **kwargs: object
    ) -> list[tuple[object, ...]]:
        _ = (host, port, kwargs)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    def _transport_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == EXPO_PUSH_ENDPOINT:
            payload = json.loads(request.content.decode("utf-8"))
            assert isinstance(payload, list)
            expo_batches.append(payload)
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"status": "ok", "id": f"tk-{i}"} for i in range(len(payload))
                    ]
                },
            )
        sig = request.headers.get("X-FinIntel-Signature", "")
        body = json.loads(request.content.decode("utf-8"))
        webhook_requests.append((request.content, sig, body))
        return httpx.Response(200, json={"ok": True})

    with httpx.Client(
        transport=httpx.MockTransport(_transport_handler), follow_redirects=False
    ) as http_client:

        def _factory(dsn: str) -> AlertDispatcher:
            timeline.append("dispatcher_created")
            return AlertDispatcher(
                alert_store=PostgresAlertStore(dsn),
                b2b_webhook_store=PostgresApiGatewayStore(dsn),
                http_client=http_client,
                dns_resolver=_public_resolver,
                expo_push_adapter=ExpoPushAdapter(http_client=http_client),
            )

        res = run_once(
            app_pg_dsn=app_dsn,
            ducklake_pg_dsn=ducklake_dsn,
            data_root=data_root,
            storage_backend="ducklake",
            dispatcher_factory=_factory,
        )

    assert res.status == "DISPATCHED"
    assert res.previous_snapshot_id == "snap_1"
    assert res.snapshot_id == "snap_2"
    assert res.events_count == 5
    assert res.summary is not None
    assert res.summary.in_app_created == 5
    assert res.summary.push_sent == 5
    assert res.summary.webhooks_sent == 2
    assert "duckdb_close" in timeline
    assert "gc_collect" in timeline
    assert "dispatcher_created" in timeline
    assert timeline.index("duckdb_close") < timeline.index("gc_collect")
    assert timeline.index("gc_collect") < timeline.index("dispatcher_created")

    # Verify all 5 event types persisted in user notifications
    notifs, total_notifs, _ = alert_store.list_notifications(user.user_id)
    assert total_notifs == 5
    emitted_types = {n.event_type for n in notifs}
    assert emitted_types == set(AlertEventType)

    # Verify B2B webhooks delivered for REGULATORY_EVENT_ISSUED & MERTON_DTD_BREACH with valid HMAC
    wh_types = {str(body["event_type"]) for _, _, body in webhook_requests}
    assert wh_types == {
        AlertEventType.REGULATORY_EVENT_ISSUED.value,
        AlertEventType.MERTON_DTD_BREACH.value,
    }
    for raw_bytes, sig, _ in webhook_requests:
        assert verify_webhook_signature(raw_bytes, webhook_secret, sig)

    updated_ep = gw_store.get_webhook(user.user_id, webhook_ep.endpoint_id)
    assert updated_ep is not None
    assert updated_ep.last_status == 200
    assert updated_ep.last_delivered_at is not None

    # Verify Expo Push sanitized RF_10 code
    all_push_msgs = [msg for batch in expo_batches for msg in batch]
    assert len(all_push_msgs) == 5
    assert all("RF_10" not in str(m["body"]) for m in all_push_msgs)

    # Verify watermark updated to snap_2 after successful dispatch
    with psycopg.connect(app_dsn) as conn:
        wm_after_ok = conn.execute(
            "SELECT last_snapshot_id, last_ducklake_version FROM alert_dispatch_watermark WHERE dispatcher_key = 'vps_primary'"
        ).fetchone()
    assert wm_after_ok == ("snap_2", ver_2)


def test_vps_runner_skips_when_advisory_lock_held_or_watermark_current(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P0-T4: Runner skips cleanly when advisory lock is held by a peer, watermark is current, or mode is disabled."""
    from finintel.alerts.vps_runner import VPS_ADVISORY_LOCK_KEY, run_once

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = tmp_path / "parquet_data"
    snaps_root = data_root / "published" / "snapshots"
    (snaps_root / "snap_10").mkdir(parents=True, exist_ok=True)
    _make_issuers(["HPG"]).write_parquet(snaps_root / "snap_10" / "issuers.parquet")
    (snaps_root / "snap_10" / "_snapshot_meta.json").write_text(
        json.dumps(
            {"snapshot_id": "snap_10", "published_at": "2026-04-20T00:00:00+00:00"}
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "1")
    monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", "vps")

    # 1. Peer holds PostgreSQL advisory lock -> LOCKED_BY_PEER
    with psycopg.connect(app_dsn, autocommit=True) as peer_conn:
        locked = peer_conn.execute(
            "SELECT pg_try_advisory_lock(%s)", (VPS_ADVISORY_LOCK_KEY,)
        ).fetchone()
        assert locked == (True,)
        try:
            res_locked = run_once(
                app_pg_dsn=app_dsn,
                data_root=data_root,
                storage_backend="parquet",
            )
            assert res_locked.status == "LOCKED_BY_PEER"
            assert res_locked.events_count == 0
        finally:
            peer_conn.execute("SELECT pg_advisory_unlock(%s)", (VPS_ADVISORY_LOCK_KEY,))

    # 2. First boot seeds snap_10, then immediate rerun returns NO_NEW_SNAPSHOT
    res_boot = run_once(
        app_pg_dsn=app_dsn,
        data_root=data_root,
        storage_backend="parquet",
    )
    assert res_boot.status == "FIRST_BOOT_WATERMARKED"
    assert res_boot.snapshot_id == "snap_10"

    res_current = run_once(
        app_pg_dsn=app_dsn,
        data_root=data_root,
        storage_backend="parquet",
    )
    assert res_current.status == "NO_NEW_SNAPSHOT"
    assert res_current.snapshot_id == "snap_10"
    assert res_current.events_count == 0

    # 3. Disabled when mode != vps or delivery disabled
    monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", "dagster")
    res_dagster_mode = run_once(
        app_pg_dsn=app_dsn,
        data_root=data_root,
        storage_backend="parquet",
    )
    assert res_dagster_mode.status == "DISABLED"

    monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", "vps")
    monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "false")
    res_disabled = run_once(
        app_pg_dsn=app_dsn,
        data_root=data_root,
        storage_backend="parquet",
    )
    assert res_disabled.status == "DISABLED"


def test_dagster_sensor_skips_when_dispatcher_mode_is_vps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P0-T4: Dagster alert sensor skips cleanly when FININTEL_ALERT_DISPATCHER_MODE=vps."""
    dagster = pytest.importorskip("dagster")
    from finintel.orchestration.alert_delivery import snapshot_alert_delivery_sensor

    with dagster.DagsterInstance.ephemeral() as instance:
        instance.report_runless_asset_event(
            dagster.AssetMaterialization(
                asset_key="published_financial_marts",
                metadata={"snapshot_id": "snap_2", "previous_snapshot_id": "snap_1"},
            )
        )

        monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "true")
        monkeypatch.setenv("FININTEL_APP_PG_DSN", "postgresql://localhost/finintel_app")
        monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", " VPS ")

        with dagster.build_sensor_context(instance=instance, cursor="0") as context:
            result = snapshot_alert_delivery_sensor(context)
            assert isinstance(result, dagster.SkipReason)
            assert context.cursor == "0"

        monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", "dagster")
        with dagster.build_sensor_context(instance=instance, cursor="0") as context:
            run_req = snapshot_alert_delivery_sensor(context)
            assert isinstance(run_req, dagster.RunRequest)
            assert run_req.run_key == "snapshot-alerts:snap_2"


def test_vps_compose_memory_sum_within_4096m_and_alert_dispatcher_has_egress_net() -> (
    None
):
    """P0-T4: docker-compose.vps-api.yml totals 4,096 MB across services and wires alert-dispatcher properly."""
    assert COMPOSE_PATH.is_file()
    compose = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    services = compose["services"]

    expected_mem_mb = {
        "postgres": 1408,
        "api": 1792,
        "alert-dispatcher": 384,
        "valkey": 256,
        "caddy": 128,
        "backup": 128,
    }
    actual_mem_mb = {
        name: _parse_default_mem_mb(services[name]["mem_limit"])
        for name in expected_mem_mb
    }
    assert actual_mem_mb == expected_mem_mb
    assert sum(actual_mem_mb.values()) == 4096

    assert "FININTEL_PG_MEM_LIMIT" in str(services["postgres"]["mem_limit"])
    assert "FININTEL_API_MEM_LIMIT" in str(services["api"]["mem_limit"])
    assert "FININTEL_DISPATCHER_MEM_LIMIT" in str(
        services["alert-dispatcher"]["mem_limit"]
    )

    dispatcher = services["alert-dispatcher"]
    assert {"internal_net", "egress_net"}.issubset(set(dispatcher["networks"]))
    assert "${FININTEL_HOST_DATA_ROOT:-./data}:/app/data:ro" in dispatcher["volumes"]

    env = dispatcher["environment"]
    required_env_keys = {
        "FININTEL_DUCKLAKE_PG_DSN",
        "FININTEL_APP_PG_DSN",
        "FININTEL_DATA_ROOT",
        "FININTEL_STORAGE_BACKEND",
        "FININTEL_DUCKLAKE_CATALOG_DRIVER",
        "FININTEL_ALERT_DELIVERY_ENABLED",
        "FININTEL_ALERT_DISPATCHER_MODE",
        "FININTEL_RESEND_API_KEY",
        "FININTEL_EMAIL_FROM",
        "FININTEL_APP_PUBLIC_URL",
        "FININTEL_TELEGRAM_BOT_TOKEN",
        "FININTEL_EXPO_ACCESS_TOKEN",
    }
    assert required_env_keys.issubset(set(env.keys()))
    assert str(env["FININTEL_ALERT_DISPATCHER_MODE"]).strip().lower() == "vps"


def test_vps_runner_first_boot_baselines_extension_ports_without_historical_flood(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fix #1: FIRST_BOOT_WATERMARKED baselines regulatory & single-row Merton breaches so snap_2 emits 0 historical floods."""
    pytest.importorskip("argon2")
    from finintel.alerts._pg_store import PostgresAlertStore
    from finintel.alerts._store import AlertSubscriptionUpsert
    from finintel.alerts.detector import AlertEventType
    from finintel.alerts.dispatcher import AlertDispatcher
    from finintel.alerts.vps_runner import run_once
    from finintel.auth._pg_store import PostgresAppStore
    from finintel.auth.rate_limit import AuthRateLimiter
    from finintel.auth.service import AuthService
    from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
    from finintel.storage.schemas import REGULATORY_EVENTS_SCHEMA
    from finintel.workspace.service import WorkspaceService

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = tmp_path / "ext_baseline_data"
    snaps_root = data_root / "published" / "snapshots"
    reg_dir = data_root / "regulatory_ledger"
    mp_dir = data_root / "market_prices"
    reg_dir.mkdir(parents=True, exist_ok=True)
    mp_dir.mkdir(parents=True, exist_ok=True)

    app_store = PostgresAppStore(app_dsn)
    auth_svc = AuthService(app_store, rate_limiter=AuthRateLimiter())
    ws_svc = WorkspaceService(app_store)
    alert_store = PostgresAlertStore(app_dsn)

    user = auth_svc.register(
        email="baseline@finintel.local",
        password="StrongPassword!123",
        display_name="Baseline",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    session = auth_svc.login(
        email="baseline@finintel.local", password="StrongPassword!123"
    )
    auth_ctx = auth_svc.authenticate_session_token(session.session_token)
    assert auth_ctx is not None
    wl = ws_svc.create_watchlist(user=auth_ctx, name="All")
    for tk in ("HISTA", "HISTB", "OLDB", "NEWREG", "NEWB"):
        ws_svc.add_ticker(user=auth_ctx, watchlist_id=wl.watchlist_id, ticker=tk)
    alert_store.upsert_subscription(
        AlertSubscriptionUpsert(
            user_id=user.user_id,
            event_types=tuple(AlertEventType),
            in_app_enabled=True,
        )
    )

    issuers = _make_issuers(["HISTA", "HISTB", "OLDB", "NEWREG", "NEWB"])
    (snaps_root / "snap_1").mkdir(parents=True, exist_ok=True)
    issuers.write_parquet(snaps_root / "snap_1" / "issuers.parquet")
    (snaps_root / "snap_1" / "_snapshot_meta.json").write_text(
        json.dumps(
            {"snapshot_id": "snap_1", "published_at": "2026-04-20T00:00:00+00:00"}
        ),
        encoding="utf-8",
    )

    # Pre-existing historical regulatory rows + pre-existing single-row breached Merton issuer
    hist_reg_rows = [
        {
            "issuer_id": "ISS_HISTA",
            "event_date": date(2024, 5, 10),
            "effective_from": date(2024, 5, 11),
            "resolution_date": None,
            "event_type": "CONTROL",
            "event_stage": "FIRST_ENTRY",
            "exchange_delisted_from": None,
            "source_provider": "hsx",
            "source_url": "https://www.hsx.vn/1",
            "raw_headline": "Hist A",
            "payload_sha256": "a" * 64,
        },
        {
            "issuer_id": "ISS_HISTB",
            "event_date": date(2025, 1, 15),
            "effective_from": date(2025, 1, 16),
            "resolution_date": None,
            "event_type": "SUSPENSION",
            "event_stage": "FIRST_ENTRY",
            "exchange_delisted_from": None,
            "source_provider": "hnx",
            "source_url": "https://www.hnx.vn/2",
            "raw_headline": "Hist B",
            "payload_sha256": "b" * 64,
        },
    ]
    pl.DataFrame(hist_reg_rows, schema=REGULATORY_EVENTS_SCHEMA).write_parquet(
        reg_dir / "regulatory_events.parquet"
    )
    pl.DataFrame(
        {
            "issuer_id": ["ISS_OLDB", "ISS_NEWB"],
            "trade_date": [date(2026, 4, 18), date(2026, 4, 18)],
            "merton_dtd": [1.10, 1.90],
            "dtd_flag": ["VALID", "VALID"],
        }
    ).write_parquet(mp_dir / "merton_dtd.parquet")

    monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "1")
    monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", "vps")

    boot_res = run_once(
        app_pg_dsn=app_dsn, data_root=data_root, storage_backend="parquet"
    )
    assert boot_res.status == "FIRST_BOOT_WATERMARKED"

    # Publish snap_2 + add 1 new reg event and 1 new Merton breach (while OLDB remains breached)
    (snaps_root / "snap_2").mkdir(parents=True, exist_ok=True)
    issuers.write_parquet(snaps_root / "snap_2" / "issuers.parquet")
    (snaps_root / "snap_2" / "_snapshot_meta.json").write_text(
        json.dumps(
            {"snapshot_id": "snap_2", "published_at": "2026-04-21T00:00:00+00:00"}
        ),
        encoding="utf-8",
    )
    pl.DataFrame(
        [
            *hist_reg_rows,
            {
                "issuer_id": "ISS_NEWREG",
                "event_date": date(2026, 4, 21),
                "effective_from": date(2026, 4, 22),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
                "exchange_delisted_from": None,
                "source_provider": "hsx",
                "source_url": "https://www.hsx.vn/3",
                "raw_headline": "New Reg",
                "payload_sha256": "c" * 64,
            },
        ],
        schema=REGULATORY_EVENTS_SCHEMA,
    ).write_parquet(reg_dir / "regulatory_events.parquet")
    pl.DataFrame(
        {
            "issuer_id": ["ISS_OLDB", "ISS_NEWB"],
            "trade_date": [date(2026, 4, 21), date(2026, 4, 21)],
            "merton_dtd": [1.05, 1.12],
            "dtd_flag": ["VALID", "VALID"],
        }
    ).write_parquet(mp_dir / "merton_dtd.parquet")

    res = run_once(
        app_pg_dsn=app_dsn,
        data_root=data_root,
        storage_backend="parquet",
        dispatcher_factory=lambda dsn: AlertDispatcher(
            alert_store=PostgresAlertStore(dsn)
        ),
    )
    assert res.status == "DISPATCHED"
    assert res.events_count == 2
    notifs, total, _ = alert_store.list_notifications(user.user_id)
    assert total == 2
    assert {(n.ticker, n.event_type) for n in notifs} == {
        ("NEWREG", AlertEventType.REGULATORY_EVENT_ISSUED),
        ("NEWB", AlertEventType.MERTON_DTD_BREACH),
    }


def test_vps_runner_retry_after_mid_dispatch_crash_still_delivers_extension_ports(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fix #2: Crash after save_market_event commits market_alert_events does not suppress retry delivery."""
    pytest.importorskip("argon2")
    from finintel.alerts._expo_push import EXPO_PUSH_ENDPOINT, ExpoPushAdapter
    from finintel.alerts._pg_store import PostgresAlertStore
    from finintel.alerts._store import AlertSubscriptionUpsert
    from finintel.alerts.detector import AlertEvent, AlertEventType
    from finintel.alerts.dispatcher import AlertDispatcher
    from finintel.alerts.vps_runner import run_once
    from finintel.api_gateway._pg_store import PostgresApiGatewayStore
    from finintel.auth._pg_store import PostgresAppStore
    from finintel.auth.rate_limit import AuthRateLimiter
    from finintel.auth.service import AuthService
    from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
    from finintel.storage.schemas import REGULATORY_EVENTS_SCHEMA
    from finintel.workspace.service import WorkspaceService

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    data_root = tmp_path / "crash_retry_data"
    snaps_root = data_root / "published" / "snapshots"
    reg_dir = data_root / "regulatory_ledger"
    mp_dir = data_root / "market_prices"
    reg_dir.mkdir(parents=True, exist_ok=True)
    mp_dir.mkdir(parents=True, exist_ok=True)

    app_store = PostgresAppStore(app_dsn)
    auth_svc = AuthService(app_store, rate_limiter=AuthRateLimiter())
    ws_svc = WorkspaceService(app_store)
    alert_store = PostgresAlertStore(app_dsn)
    gw_store = PostgresApiGatewayStore(app_dsn)

    user = auth_svc.register(
        email="retry@finintel.local",
        password="StrongPassword!123",
        display_name="Retry",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
        accept_alert_notifications=True,
    )
    with psycopg.connect(app_dsn) as conn:
        conn.execute(
            "UPDATE users SET role = 'RESEARCHER' WHERE user_id = %s",
            (user.user_id,),
        )
        conn.commit()
    session = auth_svc.login(
        email="retry@finintel.local", password="StrongPassword!123"
    )
    auth_ctx = auth_svc.authenticate_session_token(session.session_token)
    assert auth_ctx is not None
    wl = ws_svc.create_watchlist(user=auth_ctx, name="Core")
    for tk in ("DDD", "EEE"):
        ws_svc.add_ticker(user=auth_ctx, watchlist_id=wl.watchlist_id, ticker=tk)
    alert_store.upsert_subscription(
        AlertSubscriptionUpsert(
            user_id=user.user_id,
            event_types=tuple(AlertEventType),
            in_app_enabled=True,
            push_enabled=True,
        )
    )
    alert_store.upsert_push_device(
        user_id=user.user_id,
        session_id=auth_ctx.session_id,
        expo_push_token="ExponentPushToken[retry-001]",
        platform="android",
    )
    gw_store.create_webhook(
        user_id=user.user_id,
        label="Retry WH",
        url="https://hooks.example.com/retry",
        secret_hmac="retry_secret_123",
        event_types=(
            AlertEventType.REGULATORY_EVENT_ISSUED.value,
            AlertEventType.MERTON_DTD_BREACH.value,
        ),
    )

    issuers = _make_issuers(["DDD", "EEE"])
    (snaps_root / "snap_1").mkdir(parents=True, exist_ok=True)
    issuers.write_parquet(snaps_root / "snap_1" / "issuers.parquet")
    (snaps_root / "snap_1" / "_snapshot_meta.json").write_text(
        json.dumps(
            {"snapshot_id": "snap_1", "published_at": "2026-04-20T00:00:00+00:00"}
        ),
        encoding="utf-8",
    )
    pl.DataFrame(
        {
            "issuer_id": ["ISS_EEE"],
            "trade_date": [date(2026, 4, 18)],
            "merton_dtd": [1.85],
            "dtd_flag": ["VALID"],
        }
    ).write_parquet(mp_dir / "merton_dtd.parquet")

    monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "1")
    monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", "vps")
    assert (
        run_once(
            app_pg_dsn=app_dsn, data_root=data_root, storage_backend="parquet"
        ).status
        == "FIRST_BOOT_WATERMARKED"
    )

    # Publish snap_2 + new regulatory event + Merton breach
    (snaps_root / "snap_2").mkdir(parents=True, exist_ok=True)
    issuers.write_parquet(snaps_root / "snap_2" / "issuers.parquet")
    (snaps_root / "snap_2" / "_snapshot_meta.json").write_text(
        json.dumps(
            {"snapshot_id": "snap_2", "published_at": "2026-04-21T00:00:00+00:00"}
        ),
        encoding="utf-8",
    )
    pl.DataFrame(
        [
            {
                "issuer_id": "ISS_DDD",
                "event_date": date(2026, 4, 21),
                "effective_from": date(2026, 4, 22),
                "resolution_date": None,
                "event_type": "CONTROL",
                "event_stage": "FIRST_ENTRY",
                "exchange_delisted_from": None,
                "source_provider": "hsx",
                "source_url": "https://www.hsx.vn/9",
                "raw_headline": "DDD",
                "payload_sha256": "d" * 64,
            }
        ],
        schema=REGULATORY_EVENTS_SCHEMA,
    ).write_parquet(reg_dir / "regulatory_events.parquet")
    pl.DataFrame(
        {
            "issuer_id": ["ISS_EEE"],
            "trade_date": [date(2026, 4, 21)],
            "merton_dtd": [1.12],
            "dtd_flag": ["VALID"],
        }
    ).write_parquet(mp_dir / "merton_dtd.parquet")

    # Simulate crash AFTER save_market_event commits market_alert_events
    class _MidCrashDispatcher:
        def __init__(self, dsn: str) -> None:
            self._store = PostgresAlertStore(dsn)

        def dispatch_events(
            self, events: list[AlertEvent], *, entry_point: str = "vps_runner"
        ) -> object:
            _ = entry_point
            for ev in events:
                self._store.save_market_event(ev)
            raise RuntimeError("crash mid-fanout after save_market_event")

    with pytest.raises(RuntimeError, match="crash mid-fanout"):
        run_once(
            app_pg_dsn=app_dsn,
            data_root=data_root,
            storage_backend="parquet",
            dispatcher_factory=lambda dsn: _MidCrashDispatcher(dsn),
        )

    with psycopg.connect(app_dsn) as conn:
        saved_events = conn.execute(
            "SELECT COUNT(*) FROM market_alert_events"
        ).fetchone()
        wm_snap = conn.execute(
            "SELECT last_snapshot_id FROM alert_dispatch_watermark WHERE dispatcher_key = 'vps_primary'"
        ).fetchone()
    assert saved_events == (2,)
    assert wm_snap == ("snap_1",)

    # Retry succeeds and delivers in-app + push + B2B webhook
    def _public_resolver(
        host: str, port: int, **kwargs: object
    ) -> list[tuple[object, ...]]:
        _ = (host, port, kwargs)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    def _transport(request: httpx.Request) -> httpx.Response:
        if str(request.url) == EXPO_PUSH_ENDPOINT:
            payload = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"status": "ok", "id": f"r-{i}"} for i in range(len(payload))
                    ]
                },
            )
        return httpx.Response(200, json={"ok": True})

    with httpx.Client(
        transport=httpx.MockTransport(_transport), follow_redirects=False
    ) as client:
        retry_res = run_once(
            app_pg_dsn=app_dsn,
            data_root=data_root,
            storage_backend="parquet",
            dispatcher_factory=lambda dsn: AlertDispatcher(
                alert_store=PostgresAlertStore(dsn),
                b2b_webhook_store=PostgresApiGatewayStore(dsn),
                http_client=client,
                dns_resolver=_public_resolver,
                expo_push_adapter=ExpoPushAdapter(http_client=client),
            ),
        )

    assert retry_res.status == "DISPATCHED"
    assert retry_res.events_count == 2
    assert retry_res.summary is not None
    assert retry_res.summary.in_app_created == 2
    assert retry_res.summary.push_sent == 2
    assert retry_res.summary.webhooks_sent == 2


def test_vps_runner_skips_expired_ducklake_snapshots_and_handles_expired_watermark(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fix #3: Expired DuckLake versions remaining in _snapshot_audit are excluded and expired watermark falls back safely."""
    import duckdb
    from finintel.alerts._pg_store import PostgresAlertStore
    from finintel.alerts._vps_snapshot_loader import (
        attach_ducklake_ro,
        list_ducklake_snapshots,
    )
    from finintel.alerts.dispatcher import AlertDispatcher
    from finintel.alerts.vps_runner import run_once
    from finintel.pipeline.state_store import PostgresStateStore
    from finintel.storage.ducklake_store import DuckLakeStore
    from finintel.storage.schemas import (
        FILINGS_MANIFEST_SCHEMA,
        FILINGS_MANIFEST_TABLE,
        RATIOS_TABLE,
    )

    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    ducklake_dsn = os.environ["FININTEL_DUCKLAKE_PG_DSN"]
    data_root = tmp_path / "expired_dl_data"
    lake_data = data_root / "lakehouse" / "data"

    state_store = PostgresStateStore(dsn=app_dsn)
    state_store.initialize()
    dl_store = DuckLakeStore(lake_data, state_store=state_store)
    issuers = _make_issuers(["AAA"])
    p1 = date(2025, 9, 30)
    p2 = date(2025, 12, 31)
    p3 = date(2026, 3, 31)

    state_store.start_run("run_e1", "CLI_MANUAL", {}, None)
    ver_1 = dl_store.publish_snapshot(
        "snap_1",
        {
            "issuers.parquet": issuers,
            RATIOS_TABLE: _make_ratios_row("AAA", period_end=p1, filing_id="FIL_1"),
            FILINGS_MANIFEST_TABLE: pl.DataFrame(
                [_make_filing_row("AAA", period_end=p1, filing_id="FIL_1")],
                schema=FILINGS_MANIFEST_SCHEMA,
            ),
        },
        run_id="run_e1",
    )

    monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "1")
    monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", "vps")
    assert (
        run_once(
            app_pg_dsn=app_dsn,
            ducklake_pg_dsn=ducklake_dsn,
            data_root=data_root,
            storage_backend="ducklake",
        ).status
        == "FIRST_BOOT_WATERMARKED"
    )

    state_store.start_run("run_e2", "CLI_MANUAL", {}, None)
    dl_store.publish_snapshot(
        "snap_2",
        {
            "issuers.parquet": issuers,
            RATIOS_TABLE: _make_ratios_row("AAA", period_end=p2, filing_id="FIL_2"),
            FILINGS_MANIFEST_TABLE: pl.DataFrame(
                [
                    _make_filing_row("AAA", period_end=p1, filing_id="FIL_1"),
                    _make_filing_row("AAA", period_end=p2, filing_id="FIL_2"),
                ],
                schema=FILINGS_MANIFEST_SCHEMA,
            ),
        },
        run_id="run_e2",
    )
    state_store.start_run("run_e3", "CLI_MANUAL", {}, None)
    dl_store.publish_snapshot(
        "snap_3",
        {
            "issuers.parquet": issuers,
            RATIOS_TABLE: _make_ratios_row("AAA", period_end=p3, filing_id="FIL_3"),
            FILINGS_MANIFEST_TABLE: pl.DataFrame(
                [
                    _make_filing_row("AAA", period_end=p1, filing_id="FIL_1"),
                    _make_filing_row("AAA", period_end=p2, filing_id="FIL_2"),
                    _make_filing_row("AAA", period_end=p3, filing_id="FIL_3"),
                ],
                schema=FILINGS_MANIFEST_SCHEMA,
            ),
        },
        run_id="run_e3",
    )

    # Expire ver_1 in DuckLake while _snapshot_audit still retains snap_1 row
    prev_env = os.environ.get("FININTEL_DUCKLAKE_PG_DSN")
    os.environ["FININTEL_DUCKLAKE_PG_DSN"] = ducklake_dsn
    try:
        rw_con = dl_store._open_rw_connection()
        try:
            rw_con.execute(
                f"CALL ducklake_expire_snapshots('{dl_store.catalog_alias}', versions => [{ver_1}]);"
            )
        finally:
            rw_con.close()
    finally:
        if prev_env is None:
            os.environ.pop("FININTEL_DUCKLAKE_PG_DSN", None)
        else:
            os.environ["FININTEL_DUCKLAKE_PG_DSN"] = prev_env

    ro_con = duckdb.connect(":memory:")
    try:
        attach_ducklake_ro(
            ro_con,
            data_root=data_root,
            ducklake_pg_dsn=ducklake_dsn,
            catalog_alias=dl_store.catalog_alias,
        )
        live_snaps = list_ducklake_snapshots(
            ro_con, catalog_alias=dl_store.catalog_alias
        )
    finally:
        ro_con.close()
    assert [s.snapshot_id for s in live_snaps] == ["snap_2", "snap_3"]

    # Watermark currently points to expired snap_1 -> falls back cleanly to snap_2 -> snap_3
    res = run_once(
        app_pg_dsn=app_dsn,
        ducklake_pg_dsn=ducklake_dsn,
        data_root=data_root,
        storage_backend="ducklake",
        dispatcher_factory=lambda dsn: AlertDispatcher(
            alert_store=PostgresAlertStore(dsn)
        ),
    )
    assert res.status == "DISPATCHED"
    assert res.previous_snapshot_id == "snap_2"
    assert res.snapshot_id == "snap_3"
    assert res.events_count == 1
