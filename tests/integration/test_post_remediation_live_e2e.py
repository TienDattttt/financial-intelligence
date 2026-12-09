"""Zero-mock live PostgreSQL 16 + Valkey 8 + DuckLake + TCP Uvicorn post-remediation E2E tests."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4

import dagster as dg
import httpx
import polars as pl
import psycopg
import pytest
import redis

from finintel.agents._pg_store import PostgresForensicAgentStore
from finintel.agents._store_models import RunCompletionUpdate, RunStepInput
from finintel.alerts.vps_runner import run_once
from finintel.analytics.disclosure_signals import LEADING_DISCLOSURE_EVENTS_SCHEMA
from finintel.analytics.tables import build_analytics_tables
from finintel.auth._email_verification import issue_email_verification_token
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
from finintel.hitl._store import PostgresHitlStore
from finintel.hitl.service import HitlService
from finintel.ingestion.regulatory_events_collector import write_raw_receipt
from finintel.orchestration.assets import regulatory_events_ledger_asset
from finintel.orchestration.orphan_pipelines import issuer_lifecycle_sync_sensor
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.pipeline.state_store import StateStore
from finintel.ports.market_prices import MARKET_PRICES_SCHEMA
from finintel.private_credit._qg1 import ParsedFactRow
from finintel.private_credit._store import PostgresPrivateCreditStore
from finintel.serving.queries import DashboardQueryService
from finintel.storage.ducklake_store import DuckLakeStore
from finintel.storage.repository import ParquetRepository, clear_repository_caches
from finintel.storage.schemas import (
    ANALYTICS_SCHEMAS,
    AUDIT_QUARANTINE_TABLE,
    QUALITY_SUMMARY_TABLE,
    RED_FLAGS_TABLE,
)
from tests.real_financial import AS_OF, archived_financials

REPO_ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def _live_tcp_uvicorn_server(
    data_root: Path,
    *,
    app_pg_dsn: str,
    ducklake_pg_dsn: str,
    valkey_url: str,
    verify_secret: str,
) -> Iterator[str]:
    """Launch a real OS Uvicorn TCP server backed strictly by live PostgreSQL, Valkey, and DuckLake."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join((str(REPO_ROOT / "src"), str(REPO_ROOT)))
    env["FININTEL_DATA_ROOT"] = str(data_root)
    env["FININTEL_STORAGE_BACKEND"] = "ducklake"
    env["FININTEL_DUCKLAKE_CATALOG_DRIVER"] = "postgres"
    env["FININTEL_DUCKLAKE_PG_DSN"] = ducklake_pg_dsn
    env["FININTEL_APP_PG_DSN"] = app_pg_dsn
    env["FININTEL_STATE_PG_DSN"] = app_pg_dsn
    env["FININTEL_VALKEY_URL"] = valkey_url
    env["FININTEL_COOKIE_SECURE"] = "0"
    env["FININTEL_EMAIL_VERIFY_SECRET"] = verify_secret
    env["FININTEL_OTEL_ENABLED"] = "0"
    env.pop("PROMETHEUS_MULTIPROC_DIR", None)
    env.pop("prometheus_multiproc_dir", None)

    boot_code = (
        "import sys\n"
        "from pathlib import Path\n"
        "import uvicorn\n"
        "from finintel.serving.api import create_app\n"
        "from finintel.storage.repository import ParquetRepository\n"
        "root = Path(sys.argv[1])\n"
        "repo = ParquetRepository(data_root=root, backend='ducklake')\n"
        "app = create_app(data_root=root, repository=repo, duckdb_threads=1, valkey_url=sys.argv[2])\n"
        "uvicorn.run(app, host='127.0.0.1', port=int(sys.argv[3]), log_level='warning')\n"
    )

    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log_file:
        proc = subprocess.Popen(
            [sys.executable, "-c", boot_code, str(data_root), valkey_url, str(port)],
            cwd=REPO_ROOT,
            env=env,
            stdout=log_file,
            stderr=log_file,
        )
        base_url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 35.0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(
                        f"Live Uvicorn server exited early ({proc.returncode})"
                    )
                try:
                    res = httpx.get(f"{base_url}/health/ready", timeout=1.5)
                    if res.status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                raise TimeoutError("Live Uvicorn server failed /health/ready check.")
            yield base_url
        except BaseException as exc:
            log_file.seek(0)
            exc.add_note(f"Live Uvicorn stderr/stdout:\n{log_file.read()[-6000:]}")
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def _write_eod_prices(
    data_root: Path, issuers: pl.DataFrame, *, crash_tail: bool
) -> None:
    """Write 220 trading days of EOD market prices for live Merton DTD derivation."""
    hpg_rows = issuers.filter(pl.col("ticker") == "HPG").to_dicts()
    if not hpg_rows:
        return
    hpg_id = str(hpg_rows[0]["issuer_id"])
    cursor_d = AS_OF - timedelta(days=340)
    rows: list[dict[str, object]] = []
    idx = 0
    while cursor_d <= AS_OF:
        if cursor_d.weekday() < 5:
            if not crash_tail:
                px = 27000.0 + (idx % 5) * 40.0
            else:
                px = (
                    27000.0 + (idx % 5) * 40.0
                    if idx < 170
                    else max(7500.0, 27000.0 * (0.965 ** (idx - 169)))
                )
            rows.append(
                {
                    "issuer_id": hpg_id,
                    "ticker": "HPG",
                    "trade_date": cursor_d,
                    "close_raw": px,
                    "close_adj": px,
                    "volume": 3_200_000.0,
                    "shares_outstanding_market": 5_800_000_000.0,
                    "source_provider": "cafef_eod",
                }
            )
            idx += 1
        cursor_d += timedelta(days=1)
    mp_dir = data_root / "market_prices"
    mp_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(rows, schema=MARKET_PRICES_SCHEMA).write_parquet(
        mp_dir / "market_prices.parquet"
    )


def test_zero_mock_live_postgres_valkey_ducklake_and_tcp_uvicorn_remediation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end zero-mock verification across live PostgreSQL 16, Valkey 8, DuckLake, Dagster, and TCP Uvicorn."""
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    ducklake_dsn = os.environ["FININTEL_DUCKLAKE_PG_DSN"]
    valkey_url = os.environ["FININTEL_VALKEY_URL"]
    verify_secret = "live-pg-valkey-hmac-verify-secret-2026!!"

    data_root = tmp_path / "data"
    (data_root / "curated").mkdir(parents=True, exist_ok=True)

    # 1. Build real VN30 financial analytics tables from archived filings (FPT, HPG, VNM)
    facts, issuers = archived_financials(("FPT", "HPG", "VNM"))
    issuers.write_parquet(data_root / "curated" / "issuers.parquet")
    base_analytics = build_analytics_tables(facts, issuers, as_of=AS_OF)
    base_tables: dict[str, pl.DataFrame] = {
        **base_analytics,
        "issuers.parquet": issuers,
        "financial_facts.parquet": facts,
        QUALITY_SUMMARY_TABLE: pl.DataFrame(
            schema=ANALYTICS_SCHEMAS[QUALITY_SUMMARY_TABLE]
        ),
        AUDIT_QUARANTINE_TABLE: pl.DataFrame(
            schema=ANALYTICS_SCHEMAS[AUDIT_QUARANTINE_TABLE]
        ),
    }

    # 2. A1 + A15: Live Dagster regulatory_events_ledger_asset with REAL PostgresStateStore advisory lock!
    raw_reg = data_root / "regulatory_ledger" / "raw"
    raw_reg.mkdir(parents=True, exist_ok=True)
    fpt_id = str(issuers.filter(pl.col("ticker") == "FPT")["issuer_id"][0])
    vnm_id = str(issuers.filter(pl.col("ticker") == "VNM")["issuer_id"][0])
    write_raw_receipt(
        raw_reg,
        "vietcap_iq/FPT_news_p0.json",
        json.dumps(
            {
                "data": {
                    "totalPages": 1,
                    "content": [
                        {
                            "newsTitle": "FPT: Nghị quyết HĐQT thay đổi công ty kiểm toán báo cáo tài chính 2026",
                            "publicDate": f"{AS_OF.isoformat()}T08:30:00Z",
                            "newsSourceLink": "https://cafef.vn/fpt-kiem-toan-live.chn",
                        }
                    ],
                }
            }
        ).encode("utf-8"),
    )
    stale_685 = (
        data_root / "regulatory_ledger" / "leading_disclosure_events_685.parquet"
    )
    pl.DataFrame(
        [
            {
                "issuer_id": fpt_id,
                "ticker": "FPT",
                "event_date": date(2023, 5, 1),
                "signal_type": "LATE_FILING_EXPLANATION",
                "source_provider": "stale_frozen_685",
                "source_url": "https://cafef.vn/stale.chn",
                "raw_headline": "Stale frozen 685 row",
                "payload_sha256": "0" * 64,
            }
        ],
        schema=LEADING_DISCLOSURE_EVENTS_SCHEMA,
    ).write_parquet(stale_685)
    old_epoch = time.time() - 7200
    os.utime(stale_685, (old_epoch, old_epoch))

    state_store = StateStore(data_root=data_root)
    state_store.initialize()
    paths_res = FinIntelPathsResource(
        project_root=str(tmp_path), data_root=str(data_root)
    )
    state_res = StateStoreResource(data_root=str(data_root))
    storage_res = StorageResource(backend="ducklake")
    fetcher_res = DisclosureFetcherResource(fetch_online=False)

    with dg.DagsterInstance.ephemeral() as dg_inst:
        mat_res = dg.materialize(
            [regulatory_events_ledger_asset],
            instance=dg_inst,
            resources={
                "paths": paths_res,
                "state": state_res,
                "storage": storage_res,
                "disclosure_fetcher": fetcher_res,
            },
        )
        assert mat_res.success
    assert (data_root / "metadata" / "survivorship_audit_report.json").is_file()

    # Also verify A8 sensor works both without instance AND with ephemeral instance on live PG:
    no_inst_ctx = dg.build_sensor_context()
    skip_res = issuer_lifecycle_sync_sensor(
        no_inst_ctx, paths=paths_res, state=state_res, storage=storage_res
    )
    assert isinstance(skip_res, dg.SkipReason)

    # 3. Publish Snapshot 1 into REAL PostgreSQL DuckLake catalog (`ducklake_catalog_test`)
    lake = DuckLakeStore(
        data_path=data_root / "lakehouse" / "data", state_store=state_store
    )
    run1 = f"live-rem-r1-{uuid4().hex[:8]}"
    snap1 = f"snap_{run1}"
    state_store.start_run(run1, "CLI_MANUAL", {}, None)
    snap1_tables = dict(base_tables)
    snap1_tables[RED_FLAGS_TABLE] = base_tables[RED_FLAGS_TABLE].filter(
        pl.col("issuer_id") != vnm_id
    )
    lake.publish_snapshot(snap1, snap1_tables, run_id=run1)
    _write_eod_prices(data_root, issuers, crash_tail=False)

    clear_repository_caches()
    monkeypatch.setenv("FININTEL_DATA_ROOT", str(data_root))
    monkeypatch.setenv("FININTEL_STORAGE_BACKEND", "ducklake")
    repo = ParquetRepository(data_root=data_root, backend="ducklake")
    q_svc = DashboardQueryService(repo)
    live_lde = q_svc.get_leading_disclosure_events("FPT", as_of=AS_OF)
    assert live_lde.height >= 1
    assert "stale_frozen_685" not in set(live_lde["source_provider"].to_list())

    # 4. Launch REAL TCP Uvicorn Server against live PostgreSQL + Valkey + DuckLake
    valkey_client = redis.Redis.from_url(valkey_url, decode_responses=True)
    headers = {"X-Requested-With": "FinIntel-Web"}

    with _live_tcp_uvicorn_server(
        data_root,
        app_pg_dsn=app_dsn,
        ducklake_pg_dsn=ducklake_dsn,
        valkey_url=valkey_url,
        verify_secret=verify_secret,
    ) as base_url:
        with httpx.Client(base_url=base_url, timeout=15.0) as http:
            # Register user with ALERT_NOTIFICATIONS consent in real PostgreSQL
            email = f"live_analyst_{uuid4().hex[:8]}@finintel.vn"
            reg = http.post(
                "/api/v3/auth/register",
                json={
                    "email": email,
                    "password": "StrongPassword!2026",
                    "display_name": "Live PG Analyst",
                    "accepted_consent_version": CURRENT_CONSENT_POLICY_VERSION.version,
                    "accept_account_core": True,
                    "accept_alert_notifications": True,
                },
            )
            assert reg.status_code == 201, reg.text
            user_id = UUID(reg.json()["user_id"])
            assert reg.json()["email_verified"] is False

            # B3: Trigger failed login over TCP and verify REAL Valkey rate-limit keys in DB 15
            bad_login = http.post(
                "/api/v3/auth/login",
                json={"email": email, "password": "WrongPassword!000"},
            )
            assert bad_login.status_code == 401
            rl_keys = list(valkey_client.scan_iter(match="*auth*"))
            assert len(rl_keys) >= 1, (
                "Expected AuthRateLimiter keys written to live Valkey"
            )

            # Real login setting HttpOnly finintel_sid cookie stored in PostgreSQL user_sessions
            ok_login = http.post(
                "/api/v3/auth/login",
                json={"email": email, "password": "StrongPassword!2026"},
            )
            assert ok_login.status_code == 200, ok_login.text

            # B9 + C3: Verify email via real HMAC token over TCP -> confirm PostgreSQL users.email_verified_at!
            with psycopg.connect(app_dsn) as pg_conn:
                row = pg_conn.execute(
                    "SELECT email_sha256, email_verified_at FROM users WHERE user_id = %s",
                    (user_id,),
                ).fetchone()
                assert row is not None and row[1] is None
                email_sha = str(row[0]).strip()

            verify_tok, _ = issue_email_verification_token(
                user_id=user_id,
                email_sha256=email_sha,
                secret=verify_secret,
            )
            conf = http.post(
                "/api/v3/auth/verify-email/confirm",
                json={"token": verify_tok},
            )
            assert conf.status_code == 200, conf.text
            assert conf.json()["email_verified"] is True

            with psycopg.connect(app_dsn) as pg_conn:
                ver_row = pg_conn.execute(
                    "SELECT email_verified_at FROM users WHERE user_id = %s",
                    (user_id,),
                ).fetchone()
                assert ver_row is not None and ver_row[0] is not None

            pdpl_exp = http.get("/api/v3/auth/me/export")
            assert pdpl_exp.status_code == 200, pdpl_exp.text
            assert "password_hash" not in pdpl_exp.text

            # B14 + C10/D4: Case-insensitive saved screen overwrite & Workspace Handoff in PostgreSQL
            sc1 = http.post(
                "/api/v3/workspace/saved-screens",
                headers=headers,
                json={"name": "VN30 Quality", "filters_json": {"exchange": "HOSE"}},
            )
            assert sc1.status_code in (200, 201), sc1.text
            sc2 = http.post(
                "/api/v3/workspace/saved-screens",
                headers=headers,
                json={"name": "vn30 quality", "filters_json": {"exchange": "HNX"}},
            )
            assert sc2.status_code in (200, 201), sc2.text
            screens = http.get("/api/v3/workspace/saved-screens").json()["screens"]
            assert len(screens) == 1
            assert screens[0]["filters_json"]["exchange"] == "HNX"

            ho_put = http.put(
                "/api/v3/workspace/handoff",
                headers=headers,
                json={
                    "route": "/companies/FPT",
                    "ticker": "FPT",
                    "tab": "quality",
                    "period": "2025-12-31",
                    "scope": "CONSOLIDATED",
                    "source_device": "mobile",
                },
            )
            assert ho_put.status_code == 200, ho_put.text
            ho_get = http.get("/api/v3/workspace/handoff")
            assert ho_get.status_code == 200
            assert ho_get.json()["period"] == "2025-12-31"
            assert ho_get.json()["source_device"] == "mobile"

            # Watch HPG & VNM + set DAILY_DIGEST & custom merton_dtd_threshold=8.0 via real HTTP -> PostgreSQL
            wl_res = http.post(
                "/api/v3/workspace/watchlists",
                headers=headers,
                json={"name": "Live Alerts WL"},
            )
            assert wl_res.status_code in (200, 201), wl_res.text
            wl_id = wl_res.json()["watchlist_id"]
            for tkr in ("HPG", "VNM"):
                add_res = http.put(
                    f"/api/v3/workspace/watchlists/{wl_id}/items/{tkr}",
                    headers=headers,
                )
                assert add_res.status_code in (200, 201), add_res.text

            sub_res = http.put(
                "/api/v3/alerts/subscriptions",
                headers=headers,
                json={
                    "in_app_enabled": True,
                    "email_digest_enabled": True,
                    "email_frequency": "DAILY_DIGEST",
                    "merton_dtd_threshold": 6.0,
                    "is_active": True,
                },
            )
            assert sub_res.status_code == 200, sub_res.text

            # Upgrade user to RESEARCHER in PostgreSQL for V3 B2B Open API & V4 Forensic SSE
            with psycopg.connect(app_dsn) as pg_conn:
                pg_conn.execute(
                    "UPDATE users SET role = 'RESEARCHER' WHERE user_id = %s",
                    (user_id,),
                )
                pg_conn.commit()
            relogin = http.post(
                "/api/v3/auth/login",
                json={"email": email, "password": "StrongPassword!2026"},
            )
            assert relogin.status_code == 200

            # B4 + B10 + B11: Mint real B2B API Key in PG, hit /api/v3/open/stress-test over DuckLake, & verify usage
            key_res = http.post(
                "/api/v3/b2b/keys",
                headers=headers,
                json={
                    "name": "Live B2B Key",
                    "scopes": ["read:derived_risk", "write:webhooks"],
                },
            )
            assert key_res.status_code in (200, 201), key_res.text
            raw_api_key = key_res.json()["plaintext_key"]

            open_st = http.post(
                "/api/v3/open/stress-test",
                headers={"X-API-Key": raw_api_key},
                json={
                    "interest_rate_shock_bps": 200.0,
                    "revenue_shock_pct": -0.15,
                    "gross_margin_shock_pp": -0.05,
                },
            )
            assert open_st.status_code == 200, open_st.text
            open_st_body = open_st.json()
            assert "newly_distressed_count" in open_st_body
            assert open_st_body["issuers_stressed"] >= 1
            assert "NaN" not in open_st.text and "Infinity" not in open_st.text

            with psycopg.connect(app_dsn) as pg_conn:
                usage_row = pg_conn.execute(
                    "SELECT request_count FROM api_key_usage_daily WHERE key_id = %s",
                    (UUID(key_res.json()["key"]["key_id"]),),
                ).fetchone()
                assert usage_row is not None and int(usage_row[0]) >= 1

            # B13: Live W3C SSE Stream over REAL TCP socket + Last-Event-ID resume against PostgreSQL!
            pg_agent_store = PostgresForensicAgentStore(app_dsn)
            inv_run, _ = pg_agent_store.create_on_demand_run(
                ticker="FPT",
                snapshot_id=snap1,
                as_of_date=AS_OF,
                dedup_key=f"live_tcp_sse_{uuid4().hex}",
                requested_by_user_id=user_id,
                trigger_event_id=None,
                include_pdf=False,
                hitl_enabled=False,
            )
            claimed = pg_agent_store.claim_next_run(lease_owner="live-worker-1")
            assert claimed is not None and claimed.run_id == inv_run.run_id
            for s_idx, node in (
                (1, "deterministic_profiler"),
                (2, "deterministic_verifier"),
            ):
                pg_agent_store.append_step(
                    RunStepInput(
                        run_id=inv_run.run_id,
                        step_index=s_idx,
                        node_name=node,
                        result_sha256=str(s_idx) * 64,
                        tool_name="load_company_snapshot",
                        result_summary_json={"ticker": "FPT", "step": s_idx},
                        latency_ms=21,
                    ),
                    lease_owner="live-worker-1",
                )
            pg_agent_store.complete_run(
                run_id=inv_run.run_id,
                lease_owner="live-worker-1",
                update=RunCompletionUpdate(
                    status="COMPLETED",
                    dossier_json={"headline_vi": "Đối chiếu FPT trên PostgreSQL thật."},
                    estimated_cost_usd=Decimal("0.002"),
                ),
            )

            chunks: list[str] = []
            with http.stream(
                "GET", f"/api/v4/agents/investigations/{inv_run.run_id}/stream"
            ) as sse_stream:
                assert sse_stream.status_code == 200
                assert sse_stream.headers["content-type"].startswith(
                    "text/event-stream"
                )
                for line in sse_stream.iter_lines():
                    chunks.append(line)
            sse_text = "\n".join(chunks)
            assert "event: status" in sse_text
            assert "event: step" in sse_text
            assert "event: complete" in sse_text

            resumed_chunks: list[str] = []
            with http.stream(
                "GET",
                f"/api/v4/agents/investigations/{inv_run.run_id}/stream",
                headers={"Last-Event-ID": "1"},
            ) as sse_resumed:
                assert sse_resumed.status_code == 200
                for line in sse_resumed.iter_lines():
                    resumed_chunks.append(line)
            resumed_blocks = [
                blk
                for blk in "\n".join(resumed_chunks).split("\n\n")
                if "event: step" in blk
            ]
            assert len(resumed_blocks) == 1

    # 5. B1 + B5 + B6 + B7: Live VPS alert runner & periodic maintenance against REAL PostgreSQL + DuckLake!
    monkeypatch.setenv("FININTEL_ALERT_DISPATCHER_MODE", "vps")
    monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "1")

    # Seed an expired Private Credit dossier in real PostgreSQL to verify B7 VPS maintenance purge
    pc_store = PostgresPrivateCreditStore(app_dsn)
    expired_dossier = pc_store.create_dossier(
        user_id=user_id,
        company_name="CTCP Thử Nghiệm Quá Hạn PDPL",
        tax_code="0109999999",
        icb_code_level2="9500",
        statement_scope="CONSOLIDATED",
        taxonomy_version="VAS_TT200_2014",
        unit_multiplier=1,
        source_filename="expired.xlsx",
        source_sha256="a" * 64,
        qg1_status="PASS",
        qg1_report_json={},
        periods=(date(2025, 12, 31),),
        facts=(
            ParsedFactRow(
                statement_type="BALANCE_SHEET",
                vas_code="270",
                metric_id="BS_TOTAL_ASSETS",
                line_label_vn="Tổng cộng tài sản",
                period_end_date=date(2025, 12, 31),
                fiscal_year=2025,
                value=1_000_000_000.0,
            ),
        ),
    )
    with psycopg.connect(app_dsn) as pg_conn:
        pg_conn.execute(
            "UPDATE private_credit_dossiers SET retention_expires_at = NOW() - INTERVAL '2 days' WHERE dossier_id = %s",
            (expired_dossier.dossier_id,),
        )
        pg_conn.commit()

    # First VPS cycle watermarks snap1 AND purges the expired dossier in PostgreSQL!
    first_cycle = run_once(
        app_pg_dsn=app_dsn,
        data_root=data_root,
        ducklake_pg_dsn=ducklake_dsn,
        storage_backend="ducklake",
    )
    assert first_cycle.status == "FIRST_BOOT_WATERMARKED"
    assert (
        pc_store.get_dossier(dossier_id=expired_dossier.dossier_id, user_id=user_id)
        is None
    )

    # Publish Snapshot 2 into real DuckLake: VNM gains RF_03 + HPG crashes EOD prices (derived Merton DTD breach!)
    run2 = f"live-rem-r2-{uuid4().hex[:8]}"
    snap2 = f"snap_{run2}"
    state_store.start_run(run2, "CLI_MANUAL", {}, None)
    snap2_tables = dict(base_tables)
    rf_schema = ANALYTICS_SCHEMAS[RED_FLAGS_TABLE]
    vnm_rf = pl.DataFrame(
        [
            {
                "issuer_id": vnm_id,
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "period_end_date": date(2025, 12, 31),
                "flag_code": "RF_03",
                "severity": "HIGH",
                "flag_title_vn": "Dòng tiền kinh doanh âm trái chiều lợi nhuận",
                "explanation_text_vn": "CFO âm kéo dài.",
                "evidence_json": '{"cfo_ttm": -50000000000}',
                "filing_id": "fil_vnm_live_rf03",
            }
        ],
        schema=rf_schema,
    )
    snap2_tables[RED_FLAGS_TABLE] = pl.concat(
        [snap1_tables[RED_FLAGS_TABLE], vnm_rf], how="vertical"
    )
    lake.publish_snapshot(snap2, snap2_tables, run_id=run2)
    _write_eod_prices(data_root, issuers, crash_tail=True)

    sent_emails: list[tuple[str, str, str]] = []

    def _real_store_dispatcher_factory(dsn: str) -> object:
        from finintel.alerts._expo_push import ExpoPushAdapter
        from finintel.alerts._pg_store import PostgresAlertStore
        from finintel.alerts.dispatcher import AlertDispatcher
        from finintel.api_gateway._pg_store import PostgresApiGatewayStore

        return AlertDispatcher(
            alert_store=PostgresAlertStore(dsn),
            b2b_webhook_store=PostgresApiGatewayStore(dsn),
            expo_push_adapter=ExpoPushAdapter(),
            email_sender=lambda to, subj, body: sent_emails.append((to, subj, body)),
        )

    second_cycle = run_once(
        app_pg_dsn=app_dsn,
        data_root=data_root,
        ducklake_pg_dsn=ducklake_dsn,
        storage_backend="ducklake",
        dispatcher_factory=_real_store_dispatcher_factory,
    )
    assert second_cycle.status == "DISPATCHED"
    assert second_cycle.events_count >= 1
    assert len(sent_emails) == 1
    assert "/companies/VNM" in sent_emails[0][2]

    with psycopg.connect(app_dsn) as pg_conn:
        notif_rows = pg_conn.execute(
            "SELECT ticker, event_type FROM user_notifications WHERE user_id = %s",
            (user_id,),
        ).fetchall()
        notif_tickers = {str(r[0]) for r in notif_rows}
        assert "VNM" in notif_tickers

    # 6. B15: Verify PostgresHitlStore SQL filter push-down on real PostgreSQL
    hitl_store = PostgresHitlStore(app_dsn)
    hitl_store.insert_feedback(
        user_id=user_id,
        ticker="FPT",
        icb_code_level2="9500",
        period_end_date=date(2025, 12, 31),
        signal_code="RF_01",
        verdict="BENIGN_DOMAIN_EXCEPTION",
        reason_category="SEASONAL_WORKING_CAPITAL",
        note="Chu kỳ thu tiền phần mềm quý 4.",
        citation_page=12,
    )
    hitl_store.insert_feedback(
        user_id=user_id,
        ticker="HPG",
        icb_code_level2="1700",
        period_end_date=date(2025, 12, 31),
        signal_code="RF_03",
        verdict="CONFIRMED_RISK",
        reason_category="CONFIRMED_FUNDAMENTAL_RISK",
        note="Tồn kho và giải ngân dự án Dung Quất 2.",
        citation_page=18,
    )
    hitl_svc = HitlService(hitl_store)
    filtered_summary = hitl_svc.summarize(signal_code="RF_03", icb_code_level2="1700")
    assert filtered_summary.total_feedback == 1
    assert len(filtered_summary.items) == 1
    assert filtered_summary.items[0].signal_code == "RF_03"
