"""Live PostgreSQL integration tests for Phase 4 Task T4.2 (read-only Ops QA queue & HITL dedup)."""

from __future__ import annotations

import os
import time
from datetime import date
from pathlib import Path
from uuid import uuid4

import polars as pl
import psycopg
from fastapi.testclient import TestClient

from finintel.auth._pg_store import PostgresAppStore
from finintel.auth.dependencies import UserRole
from finintel.auth.service import AuthService
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
from finintel.ops._pg_store import PostgresOpsQaStore
from finintel.pipeline.state_store import StateStore
from finintel.serving.api import create_app
from finintel.storage.snapshot_publisher import SnapshotPublisher
from tests.unit.test_layer5_fastapi_serving import _build_synthetic_v2_tables


def _publish_ops_snapshot(data_root: Path) -> str:
    tables = _build_synthetic_v2_tables()
    issuers = tables["issuers.parquet"].with_columns(
        pl.when(pl.col("ticker") == "FPT")
        .then(pl.lit("9000"))
        .otherwise(pl.col("icb_code_level2"))
        .alias("icb_code_level2")
    )
    tables["issuers.parquet"] = issuers

    quarantine_df = pl.DataFrame(
        {
            "issuer_id": ["ISS_FPT"],
            "filing_id": ["FIL-FPT-QUAR-1"],
            "statement_scope": ["CONSOLIDATED"],
            "period_type": ["QUARTER"],
            "period_end_date": [date(2025, 12, 31)],
            "taxonomy_version": ["VAS_TT200_2014"],
            "rule_code": ["BS_IDENTITY_MISMATCH"],
            "severity": ["CRITICAL"],
            "details_json": ['{"diff_pct": 0.05}'],
            "quarantined_at": ["2026-04-01T00:00:00Z"],
        }
    )
    tables["audit_quarantine.parquet"] = quarantine_df

    snap_id = f"snap_t42_{uuid4().hex[:8]}"
    run_id = f"run-t42-{uuid4().hex[:8]}"
    store = StateStore(data_root=data_root)
    store.initialize()
    store.start_run(run_id, "CLI_MANUAL", {}, None)
    publisher = SnapshotPublisher(
        data_root / "published" / "snapshots", state_store=store
    )
    publisher.publish(snap_id, tables, run_id=run_id)
    return snap_id


def _register_and_login(
    client: TestClient,
    *,
    pg_dsn: str,
    email: str,
    role: UserRole,
) -> None:
    app_store = PostgresAppStore(pg_dsn)
    auth_svc = AuthService(app_store)
    prof = auth_svc.register(
        email=email,
        password="StrongPassword!2026",
        display_name=role.value,
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
    )
    with psycopg.connect(pg_dsn) as conn:
        conn.execute(
            "UPDATE users SET role = %s WHERE user_id = %s",
            (role.value, prof.user_id),
        )
        conn.commit()
    login = client.post(
        "/api/v3/auth/login",
        json={"email": email, "password": "StrongPassword!2026"},
    )
    assert login.status_code == 200, login.text


def _pg_write_counters(pg_dsn: str) -> dict[str, tuple[int, int]]:
    with psycopg.connect(pg_dsn) as conn:
        rows = conn.execute(
            """
            SELECT relname,
                   COALESCE(pg_stat_get_tuples_inserted(oid), 0),
                   COALESCE(pg_stat_get_tuples_updated(oid), 0)
            FROM pg_class
            WHERE relname IN ('ops_quarantine_tickets', 'ops_revision_submissions')
            """
        ).fetchall()
    return {str(r[0]): (int(r[1]), int(r[2])) for r in rows}


def test_ops_qa_queue_get_is_readonly_and_sync_populates_pg(tmp_path: Path) -> None:
    """T4.2: GET /api/v3/ops/qa-queue executes 0 INSERT/UPDATE statements in PG; POST /sync seeds tickets."""
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    _publish_ops_snapshot(tmp_path)

    with psycopg.connect(pg_dsn) as conn:
        conn.execute(
            "TRUNCATE ops_revision_submissions, ops_quarantine_tickets CASCADE"
        )
        conn.commit()

    app = create_app(data_root=tmp_path, valkey_url="")
    app.state._ops_qa_store = PostgresOpsQaStore(pg_dsn)
    csrf = {"X-Requested-With": "FinIntel-Web"}

    with TestClient(app, base_url="https://testserver") as c_ops:
        _register_and_login(
            c_ops,
            pg_dsn=pg_dsn,
            email=f"ops_{uuid4().hex[:8]}@finintel.vn",
            role=UserRole.INTERNAL_OPS,
        )

        # Capture PG write counters before GET calls
        before_stats = _pg_write_counters(pg_dsn)
        for _ in range(3):
            res = c_ops.get("/api/v3/ops/qa-queue")
            assert res.status_code == 200
            assert res.json()["total"] == 0
        time.sleep(0.05)
        after_get_stats = _pg_write_counters(pg_dsn)
        assert after_get_stats == before_stats

        with psycopg.connect(pg_dsn) as conn:
            row_count = conn.execute(
                "SELECT COUNT(*) FROM ops_quarantine_tickets"
            ).fetchone()
            assert row_count is not None and row_count[0] == 0

        # Explicit CSRF check on POST /qa-queue/sync
        no_csrf = c_ops.post("/api/v3/ops/qa-queue/sync")
        assert no_csrf.status_code == 403

        synced = c_ops.post("/api/v3/ops/qa-queue/sync", headers=csrf)
        assert synced.status_code == 200, synced.text
        assert synced.json()["synced_count"] == 1

        after_sync_res = c_ops.get("/api/v3/ops/qa-queue")
        assert after_sync_res.status_code == 200
        body = after_sync_res.json()
        assert body["total"] == 1
        assert body["items"][0]["filing_id"] == "FIL-FPT-QUAR-1"


def test_hitl_server_icb_priority_and_deduped_summary_on_pg(tmp_path: Path) -> None:
    """T4.2: Server-resolved ICB overrides spoofed client ICB, and summary deduplicates by latest verdict."""
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    _publish_ops_snapshot(tmp_path)

    with psycopg.connect(pg_dsn) as conn:
        conn.execute("TRUNCATE hitl_flag_feedback CASCADE")
        conn.commit()

    app = create_app(data_root=tmp_path, valkey_url="")
    csrf = {"X-Requested-With": "FinIntel-Web"}

    with (
        TestClient(app, base_url="https://testserver") as c_res,
        TestClient(app, base_url="https://testserver") as c_ops,
    ):
        _register_and_login(
            c_res,
            pg_dsn=pg_dsn,
            email=f"res_hitl_{uuid4().hex[:8]}@finintel.vn",
            role=UserRole.RESEARCHER,
        )
        _register_and_login(
            c_ops,
            pg_dsn=pg_dsn,
            email=f"ops_hitl_{uuid4().hex[:8]}@finintel.vn",
            role=UserRole.INTERNAL_OPS,
        )

        # Submit duplicate feedback for FPT (client tries to spoof ICB='FAKE99', must resolve '9000')
        for idx, (verdict, reason) in enumerate(
            [
                ("BENIGN_DOMAIN_EXCEPTION", "SEASONAL_WORKING_CAPITAL"),
                ("BENIGN_DOMAIN_EXCEPTION", "ACCOUNTING_RECLASSIFICATION"),
                ("CONFIRMED_RISK", "CONFIRMED_FUNDAMENTAL_RISK"),
            ]
        ):
            r = c_res.post(
                "/api/v3/hitl/feedback",
                json={
                    "ticker": "FPT",
                    "icb_code_level2": "FAKE99",
                    "period_end_date": "2025-12-31",
                    "signal_code": "DISTRESS_ALERT",
                    "verdict": verdict,
                    "reason_category": reason,
                    "note": f"submission {idx}",
                },
                headers=csrf,
            )
            assert r.status_code == 201, r.text
            assert r.json()["icb_code_level2"] == "9000"
            time.sleep(0.01)

        # Second unique signal for VNM stays BENIGN_DOMAIN_EXCEPTION
        r2 = c_res.post(
            "/api/v3/hitl/feedback",
            json={
                "ticker": "VNM",
                "icb_code_level2": "3000",
                "period_end_date": "2025-12-31",
                "signal_code": "DISTRESS_ALERT",
                "verdict": "BENIGN_DOMAIN_EXCEPTION",
                "reason_category": "OTHER",
                "note": "unique ticker event",
            },
            headers=csrf,
        )
        assert r2.status_code == 201, r2.text

        summary = c_ops.get("/api/v3/hitl/summary")
        assert summary.status_code == 200, summary.text
        s_body = summary.json()
        # 4 rows in DB, only 2 unique (ticker, period_end_date, signal_code) keys -> FP rate 1/2 = 0.5
        assert s_body["total_feedback"] == 2
        assert s_body["overall_false_positive_rate"] == 0.5
        fpt_cell = [c for c in s_body["items"] if c["icb_code_level2"] == "9000"]
        assert len(fpt_cell) == 1
        assert fpt_cell[0]["total_count"] == 1
        assert fpt_cell[0]["confirmed_risk_count"] == 1
        assert fpt_cell[0]["benign_exception_count"] == 0
        assert fpt_cell[0]["false_positive_rate"] == 0.0
