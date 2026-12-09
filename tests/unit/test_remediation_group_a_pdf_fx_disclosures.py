"""Unit tests for Group A remediation Task 4: A2 and A6."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, date, datetime
import hashlib
import json
from pathlib import Path
from typing import Any

import dagster as dg
import httpx
import polars as pl
import pytest

from finintel.domain.schemas import (
    AuditOpinion,
    AuditStatus,
    FilingMetadata,
    PeriodType,
    StatementScope,
    StatementType,
)
from finintel.exceptions import ContractViolationError
from finintel.ingestion.disclosure_enricher import DisclosureRecord
from finintel.ingestion.fx_debt_collector import (
    ConfiguredFxDebtExposureCollector,
    write_fx_debt_exposure_parquet,
)
from finintel.ingestion.hasher import (
    canonical_content_sha256,
    compute_manifest_sig_sha256,
)
from finintel.ingestion.pdf_catalog_builder import (
    extract_pdf_catalog_rows_from_raw_archive,
    parse_cafef_html_bytes,
    upsert_disclosure_pdf_catalog,
)
from finintel.orchestration.assets import raw_public_disclosures
from finintel.orchestration.orphan_pipelines import (
    disclosure_pdf_catalog_asset,
    fx_debt_exposure_asset,
)
from finintel.orchestration.partitions import sync_corporate_ticker_partitions
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.ports.bonds import FX_DEBT_EXPOSURE_TABLE, FxDebtExposureProvider


class _OfflineManifestStateStore:
    """Offline manifest store backing RawArchive reads without live PostgreSQL."""

    def __init__(self, data_root: Path, rows: list[dict[str, Any]]) -> None:
        self.data_root = data_root.resolve()
        self.metadata_dir = (self.data_root / "metadata").resolve()
        self._rows = rows

    @staticmethod
    def is_db_error(_exc: BaseException) -> bool:
        return False

    def initialize(self) -> None:
        return None

    def list_fhsc_manifest_rows(
        self,
        tickers: tuple[str, ...] | None = None,
        *,
        statement_type: str | None = None,
        statement_scope: str | None = None,
    ) -> list[dict[str, Any]]:
        out = list(self._rows)
        if tickers is not None:
            allowed = {t.upper() for t in tickers}
            out = [r for r in out if str(r["ticker_at_filing"]).upper() in allowed]
        if statement_type is not None:
            out = [r for r in out if str(r["statement_type"]) == statement_type]
        if statement_scope is not None:
            out = [r for r in out if str(r["statement_scope"]) == statement_scope]
        return out

    def list_manifest_period_end_dates(
        self, tickers: tuple[str, ...]
    ) -> list[dict[str, Any]]:
        return self.list_fhsc_manifest_rows(tickers)

    def filing_manifest_revision(self) -> int:
        return 1


def test_raw_public_disclosures_enriches_standalone_unscoped_cafef_and_updates_pdf_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_root = tmp_path / "data"
    (data_root / "curated").mkdir(parents=True)
    pl.DataFrame(
        {
            "issuer_id": ["VN_VNM"],
            "ticker": ["VNM"],
            "exchange": ["HOSE"],
            "accounting_regime": ["CORPORATE"],
        }
    ).write_parquet(data_root / "curated" / "issuers.parquet")

    raw_root = data_root / "raw"
    metrics = {"loiichcodongkhongkiemsoat": 0.0, "tongcongtaisan": 1000.0}
    raw_fhsc = json.dumps(
        {"error_code": "0", "data": [{**metrics, "year": 2026, "quarter": 1}]}
    ).encode("utf-8")
    digest = hashlib.sha256(raw_fhsc).hexdigest()
    rel_path = f"sha256/{digest[:2]}/{digest}.json"
    payload_file = raw_root / rel_path
    payload_file.parent.mkdir(parents=True)
    payload_file.write_bytes(raw_fhsc)

    meta = FilingMetadata(
        issuer_id="VN_VNM",
        ticker_at_filing="VNM",
        statement_type=StatementType.BALANCE_SHEET,
        statement_scope=StatementScope.CONSOLIDATED,
        period_type=PeriodType.QUARTER,
        fiscal_year=2026,
        fiscal_quarter=1,
        fiscal_year_start_date=date(2026, 1, 1),
        period_start_date=date(2026, 1, 1),
        period_end_date=date(2026, 3, 31),
        published_at=None,
        audit_status=AuditStatus.UNAUDITED,
        audit_opinion=AuditOpinion.NOT_APPLICABLE,
    )
    can_sha = canonical_content_sha256(
        metrics, StatementScope.CONSOLIDATED, date(2026, 3, 31)
    )
    manifest_row: dict[str, Any] = {
        "filing_id": "filing_vnm_2026q1",
        "issuer_id": "VN_VNM",
        "ticker_at_filing": "VNM",
        "source_provider": "fhsc",
        "connector_name": "vnstock-oapi==0.1.2",
        "payload_nature": "PROVIDER_RAW_JSON",
        "statement_type": meta.statement_type.value,
        "statement_scope": meta.statement_scope.value,
        "period_type": meta.period_type.value,
        "fiscal_year": meta.fiscal_year,
        "fiscal_quarter": meta.fiscal_quarter,
        "fiscal_year_start_date": "2026-01-01",
        "period_start_date": "2026-01-01",
        "period_end_date": "2026-03-31",
        "published_at": None,
        "published_at_basis": "STATUTORY_LAG",
        "effective_available_at": meta.effective_available_at.isoformat(),
        "audit_status": meta.audit_status.value,
        "audit_opinion": meta.audit_opinion.value,
        "is_filed_late": None,
        "revision_no": 1,
        "revision_reason": "ORIGINAL",
        "fetched_at": datetime(2026, 4, 18, 8, 0, tzinfo=UTC).isoformat(),
        "payload_file_sha256": digest,
        "canonical_content_sha256": can_sha,
        "raw_archive_path": rel_path,
        "raw_record_locator": "/data/0",
        "provider_attrs_json": "{}",
    }
    manifest_row["manifest_sig_sha256"] = compute_manifest_sig_sha256(manifest_row)
    offline_store = _OfflineManifestStateStore(data_root, [manifest_row])

    captured_records: list[DisclosureRecord] = []

    def _fake_enrich(
        _archive: Any,
        records: list[DisclosureRecord],
        **_kwargs: Any,
    ) -> Any:
        captured_records.extend(records)

        class _Summary:
            matched_filings = len(records)
            upgraded_filings = len(records)
            unchanged_filings = 0
            skipped_pre_period_end = 0

        return _Summary()

    monkeypatch.setattr(StateStoreResource, "initialize", lambda self: offline_store)
    monkeypatch.setattr(
        StateStoreResource,
        "pipeline_write_lock",
        lambda self, timeout=30.0: nullcontext(),
    )
    monkeypatch.setattr(
        "finintel.orchestration.assets.enrich_fhsc_manifest_disclosures",
        _fake_enrich,
    )

    # Unscoped CafeF BCTC title ("Báo cáo tài chính quý 1 năm 2026", no "hợp nhất"/"công ty mẹ")
    disc_dir = tmp_path / "local_disc"
    disc_dir.mkdir()
    cafef_html = (
        "<html><body><table><tr>"
        "<td>Báo cáo tài chính quý 1 năm 2026</td>"
        "<td>Q1/2026</td>"
        '<td><a href="https://static2.vietstock.vn/data/HOSE/2026/BCTC/VN/QUY%201/20260420_-_VNM_-_Baocaotaichinh_Q1_2026.pdf">Tải về</a></td>'
        "</tr></table></body></html>"
    )
    (disc_dir / "VNM.html").write_text(cafef_html, encoding="utf-8")

    paths = FinIntelPathsResource(project_root=str(tmp_path), data_root=str(data_root))
    state_res = StateStoreResource(data_root=str(data_root))
    fetcher = DisclosureFetcherResource(
        fetch_online=False, raw_disclosures_dir=str(disc_dir)
    )
    with dg.DagsterInstance.ephemeral() as instance:
        sync_corporate_ticker_partitions(instance, paths.resolved_issuers_path())
        res = dg.materialize(
            [raw_public_disclosures],
            partition_key="VNM",
            instance=instance,
            resources={
                "paths": paths,
                "state": state_res,
                "storage": StorageResource(backend="parquet"),
                "disclosure_fetcher": fetcher,
            },
        )
        assert res.success

    # A6: Unscoped standalone CafeF row resolved to CONSOLIDATED (2026-04-20)
    assert len(captured_records) == 1
    assert captured_records[0].statement_scope == StatementScope.CONSOLIDATED
    assert captured_records[0].published_at == date(2026, 4, 20)

    # A2: Incremental PDF catalog automatically created & populated with resolved issuer_id
    catalog_path = data_root / "regulatory_ledger" / "disclosure_pdf_catalog.parquet"
    assert catalog_path.is_file()
    cat_df = pl.read_parquet(catalog_path)
    assert cat_df.height == 1
    assert cat_df["issuer_id"][0] == "VN_VNM"
    assert cat_df["published_at"][0] == date(2026, 4, 20)

    # A2: RawArchive provenance reconciliation & disclosure_pdf_catalog_asset
    env_bytes = json.dumps(
        {
            "source_url": "https://s.cafef.vn/bao-cao-tai-chinh/vnm/incsta/2026/1/0/0/ket-qua-hoat-dong-kinh-doanh.chn?sym=VNM",
            "raw_sha256": hashlib.sha256(cafef_html.encode("utf-8")).hexdigest(),
            "raw_utf8": cafef_html,
        }
    ).encode("utf-8")
    env_sha = hashlib.sha256(env_bytes).hexdigest()
    env_rel = f"sha256/{env_sha[:2]}/{env_sha}.json"
    (raw_root / env_rel).parent.mkdir(parents=True, exist_ok=True)
    (raw_root / env_rel).write_bytes(env_bytes)
    prov_dir = raw_root / "provenance"
    prov_dir.mkdir(parents=True, exist_ok=True)
    (prov_dir / f"{env_sha}.json").write_text(
        json.dumps(
            {
                "raw_archive_path": env_rel,
                "provider_attrs": {
                    "disclosure_source": "cafef_bctc",
                    "source_url": "https://s.cafef.vn/bao-cao-tai-chinh/vnm/incsta/2026/1/0/0/ket-qua-hoat-dong-kinh-doanh.chn?sym=VNM",
                },
            }
        ),
        encoding="utf-8",
    )
    archived_rows = extract_pdf_catalog_rows_from_raw_archive(
        raw_root, issuer_id_by_ticker={"VNM": "VN_VNM"}
    )
    assert len(archived_rows) == 1
    assert archived_rows[0]["issuer_id"] == "VN_VNM"

    with dg.DagsterInstance.ephemeral() as instance:
        cat_res = dg.materialize(
            [disclosure_pdf_catalog_asset],
            instance=instance,
            resources={
                "paths": paths,
                "state": state_res,
                "storage": StorageResource(backend="parquet"),
            },
        )
        assert cat_res.success


def test_fx_debt_exposure_collector_honest_unconfigured_skip_pit_upsert_and_ssrf_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_root = tmp_path / "data"
    (data_root / "curated").mkdir(parents=True)
    pl.DataFrame(
        {
            "issuer_id": ["VN_NVL"],
            "ticker": ["NVL"],
            "exchange": ["HOSE"],
            "accounting_regime": ["CORPORATE"],
        }
    ).write_parquet(data_root / "curated" / "issuers.parquet")

    monkeypatch.delenv("FININTEL_FX_DEBT_FEED_PATH", raising=False)
    monkeypatch.delenv("FININTEL_FX_DEBT_URL_TEMPLATE", raising=False)
    monkeypatch.setattr(
        StateStoreResource,
        "pipeline_write_lock",
        lambda self, timeout=30.0: nullcontext(),
    )

    paths = FinIntelPathsResource(project_root=str(tmp_path), data_root=str(data_root))
    state_res = StateStoreResource(data_root=str(data_root))
    storage_res = StorageResource(backend="parquet")
    fetcher = DisclosureFetcherResource(fetch_online=True)

    # 1. Unconfigured -> honest SKIPPED_UNCONFIGURED, zero fabricated Parquet rows
    with dg.DagsterInstance.ephemeral() as instance:
        res = dg.materialize(
            [fx_debt_exposure_asset],
            instance=instance,
            resources={
                "paths": paths,
                "state": state_res,
                "storage": storage_res,
                "disclosure_fetcher": fetcher,
            },
        )
        assert res.success
        mats = res.asset_materializations_for_node("fx_debt_exposure_asset")
        assert mats[0].metadata["status"].value == "SKIPPED_UNCONFIGURED"
        assert not (data_root / "bonds" / FX_DEBT_EXPOSURE_TABLE).exists()

    # 2. Local verified JSON feed -> validates & PIT upserts across multiple as_of_date slices
    feed_file = tmp_path / "fx_feed.json"
    feed_file.write_text(
        json.dumps(
            [
                {
                    "issuer_id": "VN_NVL",
                    "ticker": "NVL",
                    "as_of_date": "2025-12-31",
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "ANNUAL",
                    "net_fx_debt_vnd": 1250000000000.0,
                    "fx_currency": "USD",
                    "source_url": "https://static2.vietstock.vn/NVL_2025_audited.pdf",
                }
            ]
        ),
        encoding="utf-8",
    )
    collector = ConfiguredFxDebtExposureCollector(feed_path=feed_file)
    assert isinstance(collector, FxDebtExposureProvider)
    df1 = collector.fetch_fx_debt_exposure(tickers=["NVL"], as_of=date(2025, 12, 31))
    out_parquet = data_root / "bonds" / FX_DEBT_EXPOSURE_TABLE
    write_fx_debt_exposure_parquet(df1, out_parquet)

    feed_file.write_text(
        json.dumps(
            [
                {
                    "issuer_id": "VN_NVL",
                    "ticker": "NVL",
                    "as_of_date": "2026-03-31",
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "QUARTER",
                    "net_fx_debt_vnd": 1100000000000.0,
                    "fx_currency": "USD",
                    "source_url": "https://static2.vietstock.vn/NVL_2026Q1.pdf",
                }
            ]
        ),
        encoding="utf-8",
    )
    df2 = collector.fetch_fx_debt_exposure(tickers=["NVL"], as_of=date(2026, 3, 31))
    write_fx_debt_exposure_parquet(df2, out_parquet)
    persisted = pl.read_parquet(out_parquet)
    assert persisted.height == 2  # PIT history preserved!

    # 3. SSRF private IP or unallowlisted host always fails closed
    with pytest.raises(ContractViolationError):
        ConfiguredFxDebtExposureCollector(
            url_template="http://169.254.169.254/fx/{ticker}?as_of={as_of}",
            allowed_hosts={"169.254.169.254"},
        )

    # 4. HTTPS client mode with per-ticker fault isolation still fails closed on SSRF
    def _mock_transport(req: httpx.Request) -> httpx.Response:
        if "NVL" in str(req.url):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "as_of_date": "2026-03-31",
                            "statement_scope": "CONSOLIDATED",
                            "period_type": "QUARTER",
                            "net_fx_debt_vnd": 900000000000.0,
                            "fx_currency": "USD",
                        }
                    ]
                },
            )
        return httpx.Response(503, text="upstream unavailable")

    http_client = httpx.Client(
        transport=httpx.MockTransport(_mock_transport),
        follow_redirects=False,
        trust_env=False,
    )
    https_collector = ConfiguredFxDebtExposureCollector(
        url_template="https://hnx.vn/api/fx/{ticker}?as_of={as_of}",
        allowed_hosts={"hnx.vn"},
        client=http_client,
        min_request_interval_seconds=0.0,
    )
    isolated_df = https_collector.fetch_fx_debt_exposure(
        tickers=["NVL", "FPT"],
        as_of=date(2026, 3, 31),
        issuer_id_by_ticker={"NVL": "VN_NVL", "FPT": "VN_FPT"},
        isolate_ticker_errors=True,
    )
    assert isolated_df.height == 1
    assert isolated_df["issuer_id"][0] == "VN_NVL"
    _ = parse_cafef_html_bytes
    _ = upsert_disclosure_pdf_catalog
