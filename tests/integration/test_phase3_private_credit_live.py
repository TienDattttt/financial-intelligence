"""Real TCP HTTP upload/score with Docker PG/Valkey/DuckLake and original FPT amounts."""

import hashlib
import os
import shutil
import socket
import threading
import time
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
import openpyxl
import polars as pl
import psycopg
import redis
import uvicorn

from finintel.analytics.tables import build_analytics_tables
from finintel.auth._pg_store import PostgresAppStore
from finintel.auth.dependencies import UserRole
from finintel.auth.passwords import hash_password
from finintel.pipeline.state_store import StateStore
from finintel.private_credit._store import PostgresPrivateCreditStore
from finintel.private_credit._xlsx_guards import build_vas_template_xlsx
from finintel.serving.api import create_app
from finintel.storage.ducklake_store import DuckLakeStore, read_postgres_active_snapshot
from finintel.transform.incremental import ML_ARTIFACT_FILENAME, ML_MANIFEST_FILENAME
from tests.real_financial import AS_OF, SOURCE, archived_financials


def _original_fpt_workbook() -> tuple[bytes, dict[tuple[str, int], float]]:
    facts, _ = archived_financials(("FPT",))
    annual = (
        facts.filter(
            (pl.col("period_type") == "ANNUAL")
            & pl.col("fiscal_year").is_in([2024, 2025])
            & (pl.col("source_provider") == "fhsc")
        )
        .sort("effective_available_at", "revision_no")
        .unique(["metric_id", "fiscal_year"], keep="last")
    )
    values = {
        (row["metric_id"], row["fiscal_year"]): row["value"]
        for row in annual.iter_rows(named=True)
        if row["value"] is not None
    }
    book = openpyxl.load_workbook(
        BytesIO(build_vas_template_xlsx("VAS_TT200_2014", years=(2024, 2025)))
    )
    for sheet in book:
        for row in sheet.iter_rows(min_row=2):
            row_number = row[0].row
            assert row_number is not None
            for column, year in ((4, 2024), (5, 2025)):
                sheet.cell(row_number, column).value = values.get(
                    (str(row[2].value), year)
                )
    out = BytesIO()
    book.save(out)
    return out.getvalue(), values


def test_real_private_upload_score_and_metadata_integrity(tmp_path: Path) -> None:
    root = tmp_path / "data"
    facts, issuers = archived_financials(("FPT",))
    tables = build_analytics_tables(facts, issuers, as_of=AS_OF)
    state = StateStore(data_root=root)
    state.initialize()
    run_id = f"private-live-{uuid4().hex}"
    state.start_run(run_id, "CLI_MANUAL", {}, None)
    lake = DuckLakeStore(data_path=root / "lakehouse/data", state_store=state)
    lake.publish_snapshot(
        f"snap_{run_id}",
        {**tables, "financial_facts.parquet": facts, "issuers.parquet": issuers},
        run_id=run_id,
    )
    before = read_postgres_active_snapshot(
        postgres_dsn_env=lake.postgres_dsn_env, catalog_alias=lake.catalog_alias
    )
    assert before is not None
    models = root / "metadata/ml_models"
    models.mkdir(parents=True)
    for name in (ML_ARTIFACT_FILENAME, ML_MANIFEST_FILENAME):
        shutil.copy2(SOURCE / "metadata/ml_models" / name, models / name)
    shutil.copytree(SOURCE / "metadata/ml_models/runs", models / "runs")
    app_store = PostgresAppStore(os.environ["FININTEL_APP_PG_DSN"])
    user_id = uuid4()
    email = f"phase3-{user_id.hex}@example.invalid"
    password = "Phase3ActualInfra!2026"
    app_store.create_user(
        user_id=user_id,
        email=email,
        email_sha256=hashlib.sha256(email.encode()).hexdigest(),
        display_name="Phase 3 live verifier",
        password_hash=hash_password(password),
        role=UserRole.RESEARCHER,
        consents=[],
    )
    cache = redis.Redis.from_url(os.environ["FININTEL_VALKEY_URL"])
    assert cache.ping()
    (root / "market_prices").mkdir()
    pl.read_parquet(SOURCE / "market_prices/market_prices.parquet").filter(
        pl.col("ticker") == "FPT"
    ).write_parquet(root / "market_prices/market_prices.parquet")
    app = create_app(data_root=root, valkey_url=os.environ["FININTEL_VALKEY_URL"])
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    worker = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True
    )
    old_cookie = os.environ.get("FININTEL_COOKIE_SECURE")
    os.environ["FININTEL_COOKIE_SECURE"] = "0"
    worker.start()
    try:
        deadline = time.monotonic() + 30
        while not server.started and worker.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert server.started, "Real FastAPI TCP listener must start."
        workbook, original_values = _original_fpt_workbook()
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30) as client:
            login = client.post(
                "/api/v3/auth/login", json={"email": email, "password": password}
            )
            assert login.status_code == 200, login.text
            screened = client.get(
                "/api/v1/screener",
                params={
                    "period_type": "ANNUAL",
                    "period_end_date": "2024-12-31",
                    "as_of": "2025-06-01",
                },
            )
            assert screened.status_code == 200, screened.text
            assert screened.headers["X-Cache"] == "MISS"
            assert screened.json()["items"][0]["pe_ttm"] is not None
            cached = client.get(screened.request.url)
            assert cached.status_code == 200
            assert cached.headers["X-Cache"] == "HIT"
            assert cached.json() == screened.json()
            exported = client.get(
                "/api/v1/screener/export",
                params={
                    "period_type": "ANNUAL",
                    "period_end_date": "2024-12-31",
                    "as_of": "2025-06-01",
                },
            )
            assert exported.status_code == 200
            import csv
            from io import StringIO

            exported_rows = list(
                csv.DictReader(StringIO(exported.content.decode("utf-8-sig")))
            )
            assert (
                float(exported_rows[0]["pe_ttm"])
                == screened.json()["items"][0]["pe_ttm"]
            )
            headers = {"X-Requested-With": "FinIntel"}
            parsed = client.post(
                "/api/v3/private-credit/parse",
                data={
                    "company_name": "FPT original archive verification",
                    "statement_scope": "CONSOLIDATED",
                    "taxonomy_version": "VAS_TT200_2014",
                },
                files={
                    "file": (
                        "original-fpt.xlsx",
                        workbook,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
                headers=headers,
            )
            assert parsed.status_code == 201, parsed.text
            preview = parsed.json()
            assert preview["qg1"]["status"] in {"PASS", "WARNING"}, preview["qg1"]
            assert preview["audit_status"] == "UNAUDITED_PRIVATE"
            assert preview["audit_opinion"] == "UNKNOWN"
            assert preview["period_type"] == "ANNUAL"
            assert preview["source_sha256"] == hashlib.sha256(workbook).hexdigest()
            dossier_id = preview["dossier_id"]
            scored = client.post(
                f"/api/v3/private-credit/dossiers/{dossier_id}/score",
                json={},
                headers=headers,
            )
            assert scored.status_code == 200, scored.text
            assessment = scored.json()["ml_assessment"]
            assert assessment["model_version"] == "altman-zpp-heuristic-uncalibrated"
            assert assessment["calibrated_distress_prob"] is None
            assert assessment["is_calibrated"] is False
            assert app.state._ml_training_result is not None, (
                "Actual trained artifact must be discovered automatically."
            )
            assert isinstance(app.state._resolve_app_store(), PostgresAppStore)
            assert isinstance(
                app.state._resolve_private_credit_store(), PostgresPrivateCreditStore
            )
            reloaded = client.get(f"/api/v3/private-credit/dossiers/{dossier_id}")
            assert (
                reloaded.status_code == 200
                and reloaded.json()["audit_status"] == "UNAUDITED_PRIVATE"
            )
        with psycopg.connect(os.environ["FININTEL_APP_PG_DSN"]) as conn:
            saved_row = conn.execute(
                "SELECT qg1_report_json, latest_score_json FROM private_credit_dossiers WHERE dossier_id=%s AND user_id=%s",
                (dossier_id, user_id),
            ).fetchone()
            assert saved_row is not None
            report, saved = saved_row
            assert report["declaration"]["audit_evidence"] == "USER_DECLARED_UNVERIFIED"
            assert saved["ml_assessment"]["calibrated_distress_prob"] is None
            stored = conn.execute(
                "SELECT metric_id, fiscal_year, value FROM private_credit_facts WHERE dossier_id=%s AND value IS NOT NULL",
                (dossier_id,),
            ).fetchall()
            assert len(stored) >= 50
            assert all(
                float(value) == original_values[(metric, year)]
                for metric, year, value in stored
            )
        after = read_postgres_active_snapshot(
            postgres_dsn_env=lake.postgres_dsn_env, catalog_alias=lake.catalog_alias
        )
        assert after == before
        print(
            f"Private E2E: HTTP 201/200, original_facts={len(stored)}, real PG/Valkey/DuckLake, snapshot unchanged, annual model guard active"
        )
    finally:
        server.should_exit = True
        worker.join(timeout=10)
        listener.close()
        if old_cookie is None:
            os.environ.pop("FININTEL_COOKIE_SECURE", None)
        else:
            os.environ["FININTEL_COOKIE_SECURE"] = old_cookie
