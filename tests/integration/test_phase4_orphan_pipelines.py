"""Live PostgreSQL & Dagster integration tests for Phase 4 Task T4.4 orphan pipelines."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import dagster as dg
import polars as pl
import psycopg
import pytest

from finintel.auth._pg_store import PostgresAppStore
from finintel.auth.service import AuthService
from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
from finintel.ingestion.bond_signals_collector import (
    parse_hnx_cbonds_payload,
    write_bond_signals_parquet,
)
from finintel.ops._pg_store import PostgresOpsQaStore
from finintel.orchestration.definitions import defs
from finintel.orchestration.orphan_pipelines import (
    corporate_bond_signals_asset,
    issuer_lifecycle_sync_sensor,
    private_credit_retention_purge_job,
    vietcap_supplement_asset,
)
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.ports.bonds import CORPORATE_BOND_SIGNALS_TABLE
from finintel.private_credit._qg1 import ParsedFactRow
from finintel.private_credit._store import PostgresPrivateCreditStore
from finintel.storage.schemas import FINANCIAL_FACTS_SCHEMA, ISSUERS_SCHEMA


def _seed_issuers_and_facts(root: Path) -> tuple[Path, Path, Path]:
    cfg = root / "config"
    data = root / "data"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "settings.yaml").write_text(
        "as_of: '2026-04-01'\nsource: fhsc\nstorage:\n  backend: parquet\n",
        encoding="utf-8",
    )
    curated = data / "curated"
    curated.mkdir(parents=True, exist_ok=True)

    issuers_path = curated / "issuers.parquet"
    issuers = pl.DataFrame(
        {
            "issuer_id": ["ISS_FPT", "ISS_VNM"],
            "ticker": ["FPT", "VNM"],
            "exchange": ["HOSE", "UPCOM"],
            "company_name_vn": ["Công ty FPT", "Công ty VNM"],
            "accounting_regime": ["CORPORATE", "CORPORATE"],
            "icb_code_level2": ["9500", "3500"],
            "icb_name_level2": ["Công nghệ", "Thực phẩm"],
            "icb_code_level3": ["9530", "3570"],
            "icb_name_level3": ["Phần mềm", "Sữa"],
            "industry_snapshot_date": [date(2025, 1, 1), date(2025, 1, 1)],
            "delisted_date": [None, None],
        },
        schema=ISSUERS_SCHEMA,
    )
    issuers.write_parquet(issuers_path)

    facts_dir = curated / "financial_facts" / "run_seed"
    facts_dir.mkdir(parents=True, exist_ok=True)
    facts_path = facts_dir / "financial_facts.parquet"
    facts = pl.DataFrame(
        [
            {
                "issuer_id": "ISS_FPT",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "fiscal_year_start_date": date(2025, 1, 1),
                "period_end_date": date(2025, 12, 31),
                "metric_id": "BS_TOTAL_ASSETS",
                "taxonomy_version": "VAS_TT200_2014",
                "revision_no": 1,
                "filing_id": "FIL_FPT_2025Q4",
                "fiscal_year": 2025,
                "fiscal_quarter": 4,
                "period_start_date": date(2025, 10, 1),
                "published_at": date(2026, 2, 1),
                "published_at_basis": "EXACT_FILING",
                "effective_available_at": date(2026, 2, 1),
                "revision_reason": "ORIGINAL",
                "derivation_method": "REPORTED_DIRECTLY",
                "audit_status": "AUDITED",
                "audit_opinion": "UNMODIFIED",
                "value": 1000e9,
                "ttm_value": None,
                "computation_note": None,
            }
        ],
        schema=FINANCIAL_FACTS_SCHEMA,
    )
    facts.write_parquet(facts_path)
    return cfg, data, issuers_path


def test_dagster_defs_loadable_and_orphan_pipelines_registered() -> None:
    """T4.4: All 4 new assets/jobs/schedules/sensors load cleanly in dg.Definitions."""
    dg.Definitions.validate_loadable(defs)
    asset_keys = {
        k.to_user_string() for k in defs.resolve_asset_graph().get_all_asset_keys()
    }
    assert {"vietcap_supplement_asset", "corporate_bond_signals_asset"}.issubset(
        asset_keys
    )
    job_names = {j.name for j in (defs.jobs or [])}
    assert {
        "vietcap_supplement_job",
        "corporate_bond_signals_job",
        "private_credit_retention_purge_job",
    }.issubset(job_names)
    sched_names = {s.name for s in (defs.schedules or [])}
    assert {
        "vietcap_supplement_schedule",
        "corporate_bond_signals_schedule",
        "private_credit_retention_purge_schedule",
    }.issubset(sched_names)
    sensor_names = {s.name for s in (defs.sensors or [])}
    assert "issuer_lifecycle_sync_sensor" in sensor_names


def test_vietcap_supplement_and_bond_signals_assets_materialize(
    tmp_path: Path,
) -> None:
    """T4.4: vietcap_supplement_asset and corporate_bond_signals_asset materialize cleanly."""
    cfg, data, _ = _seed_issuers_and_facts(tmp_path)
    (data / "raw_disclosures" / "vietcap_supplement" / "CASH_FLOW").mkdir(
        parents=True, exist_ok=True
    )

    paths_res = FinIntelPathsResource(
        project_root=str(tmp_path),
        config_dir=str(cfg),
        data_root=str(data),
    )
    state_res = StateStoreResource(data_root=str(data))
    storage_res = StorageResource(backend="parquet")
    fetcher_offline = DisclosureFetcherResource(fetch_online=False)

    # Seed valid Port 4 parquet so offline check sees valid persisted table
    sample_bond_payload = (
        b'[{"bond_code": "FPT12501", "issue_date": "2025-01-15", '
        b'"maturity_date": "2027-01-15", "outstanding_value_vnd": 500000000000, '
        b'"payment_status": "CURRENT"}]'
    )
    parsed_bonds = parse_hnx_cbonds_payload(
        sample_bond_payload,
        issuer_id="ISS_FPT",
        ticker="FPT",
        as_of_date=date(2026, 4, 1),
        source_provider="hnx_cbonds",
        source_url="https://cbonds.hnx.vn/FPT",
    )
    bond_out = data / "bonds" / CORPORATE_BOND_SIGNALS_TABLE
    write_bond_signals_parquet(parsed_bonds, bond_out)

    with dg.DagsterInstance.ephemeral() as instance:
        supp_res = dg.materialize(
            [vietcap_supplement_asset],
            instance=instance,
            resources={"paths": paths_res, "state": state_res, "storage": storage_res},
        )
        assert supp_res.success
        assert (data / "curated" / "vietcap_supplement_facts.parquet").is_file()

        bond_res = dg.materialize(
            [corporate_bond_signals_asset],
            instance=instance,
            resources={
                "paths": paths_res,
                "state": state_res,
                "storage": storage_res,
                "disclosure_fetcher": fetcher_offline,
            },
        )
        assert bond_res.success
        bond_mats = bond_res.asset_materializations_for_node(
            "corporate_bond_signals_asset"
        )
        assert bond_mats
        assert bond_mats[0].metadata["status"].value == "SKIPPED_OFFLINE"
        assert bond_mats[0].metadata["rows"].value == 1


def test_issuer_lifecycle_sync_sensor_processes_queued_events_on_pg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T4.4: Sensor consumes QUEUED_FOR_SYNC rows in PG -> updates issuers.parquet & status SYNCED/FAILED."""
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    monkeypatch.setenv("FININTEL_APP_PG_DSN", pg_dsn)

    with psycopg.connect(pg_dsn) as conn:
        conn.execute("TRUNCATE issuer_lifecycle_events CASCADE")
        conn.commit()

    cfg, data, issuers_path = _seed_issuers_and_facts(tmp_path)
    qa_store = PostgresOpsQaStore(pg_dsn)

    # 1. DELISTING for FPT
    ev_delist = qa_store.insert_lifecycle_event(
        issuer_id="ISS_FPT",
        ticker="FPT",
        exchange="DELISTED",
        event_type="DELISTING",
        effective_date=date(2026, 4, 15),
        fy_end_month=12,
        previous_exchange="HOSE",
        source_url="https://www.hsx.vn/delist/fpt",
        notes="Delisting notice",
        status="QUEUED_FOR_SYNC",
        recorded_by_user_id=None,
    )
    # 2. EXCHANGE_TRANSFER for VNM UPCOM -> HOSE
    ev_xfer = qa_store.insert_lifecycle_event(
        issuer_id="ISS_VNM",
        ticker="VNM",
        exchange="HOSE",
        event_type="EXCHANGE_TRANSFER",
        effective_date=date(2026, 4, 16),
        fy_end_month=12,
        previous_exchange="UPCOM",
        source_url="https://www.hsx.vn/xfer/vnm",
        notes="Transfer UPCOM -> HOSE",
        status="QUEUED_FOR_SYNC",
        recorded_by_user_id=None,
    )
    # 3. IPO_LISTING for MSN
    ev_new = qa_store.insert_lifecycle_event(
        issuer_id="ISS_MSN",
        ticker="MSN",
        exchange="HOSE",
        event_type="IPO_LISTING",
        effective_date=date(2026, 4, 17),
        fy_end_month=12,
        previous_exchange=None,
        source_url="https://www.hsx.vn/ipo/msn",
        notes="New IPO listing",
        status="QUEUED_FOR_SYNC",
        recorded_by_user_id=None,
    )
    # 4. Invalid unknown ticker DELISTING -> FAILED
    ev_bad = qa_store.insert_lifecycle_event(
        issuer_id="ISS_UNKNOWN",
        ticker="UNKNOWN99",
        exchange="DELISTED",
        event_type="DELISTING",
        effective_date=date(2026, 4, 18),
        fy_end_month=12,
        previous_exchange="HNX",
        source_url="https://www.hnx.vn/missing",
        notes="Unknown issuer",
        status="QUEUED_FOR_SYNC",
        recorded_by_user_id=None,
    )

    paths_res = FinIntelPathsResource(
        project_root=str(tmp_path),
        config_dir=str(cfg),
        data_root=str(data),
    )
    state_res = StateStoreResource(data_root=str(data))
    storage_res = StorageResource(backend="parquet")

    ctx = dg.build_sensor_context()
    outcome = issuer_lifecycle_sync_sensor(
        ctx, paths=paths_res, state=state_res, storage=storage_res
    )
    assert isinstance(outcome, dg.RunRequest)
    assert outcome.tags.get("synced_events") == "3"
    assert outcome.tags.get("failed_events") == "1"

    updated_issuers = pl.read_parquet(issuers_path)
    by_ticker = {r["ticker"]: r for r in updated_issuers.to_dicts()}
    assert by_ticker["FPT"]["delisted_date"] == date(2026, 4, 15)
    assert by_ticker["FPT"]["exchange"] == "DELISTED"
    assert by_ticker["VNM"]["exchange"] == "HOSE"
    assert by_ticker["MSN"]["exchange"] == "HOSE"

    events_by_id = {e.event_id: e for e in qa_store.list_lifecycle_events()}
    assert events_by_id[ev_delist.event_id].status == "SYNCED"
    assert events_by_id[ev_xfer.event_id].status == "SYNCED"
    assert events_by_id[ev_new.event_id].status == "SYNCED"
    assert events_by_id[ev_bad.event_id].status == "FAILED"
    assert qa_store.list_queued_lifecycle_events() == []


def test_private_credit_retention_purge_job_deletes_only_expired_pg_dossiers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T4.4: private_credit_retention_purge_job removes expired dossiers & facts from live PG."""
    pg_dsn = os.environ["FININTEL_APP_PG_DSN"]
    monkeypatch.setenv("FININTEL_APP_PG_DSN", pg_dsn)

    with psycopg.connect(pg_dsn) as conn:
        conn.execute("TRUNCATE private_credit_facts, private_credit_dossiers CASCADE")
        conn.commit()

    app_store = PostgresAppStore(pg_dsn)
    user = AuthService(app_store).register(
        email=f"pc_purge_{uuid4().hex[:8]}@finintel.vn",
        password="StrongPassword!2026",
        display_name="Purge Tester",
        accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
        accept_account_core=True,
    )
    pc_store = PostgresPrivateCreditStore(pg_dsn)
    sample_fact = ParsedFactRow(
        statement_type="BALANCE_SHEET",
        vas_code="270",
        metric_id="BS_TOTAL_ASSETS",
        line_label_vn="Tổng tài sản",
        period_end_date=date(2025, 12, 31),
        fiscal_year=2025,
        value=100e9,
    )

    expired = pc_store.create_dossier(
        user_id=user.user_id,
        company_name="Expired Co",
        tax_code="0101112223",
        icb_code_level2="9500",
        statement_scope="SEPARATE",
        taxonomy_version="VAS_TT99_2025",
        unit_multiplier=1,
        source_filename="expired.xlsx",
        source_sha256="a" * 64,
        qg1_status="PASS",
        qg1_report_json={"discrepancies": []},
        periods=(date(2025, 12, 31),),
        facts=(sample_fact,),
    )
    active = pc_store.create_dossier(
        user_id=user.user_id,
        company_name="Active Co",
        tax_code="0109998887",
        icb_code_level2="9500",
        statement_scope="SEPARATE",
        taxonomy_version="VAS_TT99_2025",
        unit_multiplier=1,
        source_filename="active.xlsx",
        source_sha256="b" * 64,
        qg1_status="PASS",
        qg1_report_json={"discrepancies": []},
        periods=(date(2025, 12, 31),),
        facts=(sample_fact,),
    )

    past_ts = datetime.now(UTC) - timedelta(days=5)
    with psycopg.connect(pg_dsn) as conn:
        conn.execute(
            "UPDATE private_credit_dossiers SET retention_expires_at = %s WHERE dossier_id = %s",
            (past_ts, expired.dossier_id),
        )
        conn.commit()

    res = private_credit_retention_purge_job.execute_in_process()
    assert res.success
    assert (
        pc_store.get_dossier(dossier_id=expired.dossier_id, user_id=user.user_id)
        is None
    )
    assert (
        pc_store.get_dossier(dossier_id=active.dossier_id, user_id=user.user_id)
        is not None
    )

    with psycopg.connect(pg_dsn) as conn:
        fact_cnt_exp = conn.execute(
            "SELECT COUNT(*) FROM private_credit_facts WHERE dossier_id = %s",
            (expired.dossier_id,),
        ).fetchone()
        fact_cnt_act = conn.execute(
            "SELECT COUNT(*) FROM private_credit_facts WHERE dossier_id = %s",
            (active.dossier_id,),
        ).fetchone()
    assert fact_cnt_exp is not None and fact_cnt_exp[0] == 0
    assert fact_cnt_act is not None and fact_cnt_act[0] == 1
