"""Unit tests for Group A remediation Task 5: A3 and A7."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
import json
from pathlib import Path
from typing import Any

import dagster as dg
import httpx
import polars as pl
import pytest

from finintel.exceptions import ContractViolationError, TransientSourceError
from finintel.ingestion.bond_signals_collector import (
    HnxCbondsCollector,
    parse_hnx_cbonds_payload,
    write_bond_signals_parquet,
)
from finintel.ingestion.vietcap_supplement import VIETCAP_SECTION_URL_TEMPLATE
from finintel.ingestion.vietcap_supplement_collector import (
    sync_vietcap_supplement_json_caches,
)
from finintel.normalization.mapper import FACT_SCHEMA
from finintel.orchestration.orphan_pipelines import (
    VietcapSupplementConfig,
    vietcap_supplement_asset,
)
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.storage.schemas import ISSUERS_SCHEMA


class _MockVietcapFetcher(DisclosureFetcherResource):
    def _create_http_client(self) -> httpx.Client:
        def _handler(request: httpx.Request) -> httpx.Response:
            sec = request.url.params.get("section", "")
            if sec == "NOTE":
                body = {
                    "successful": True,
                    "data": {
                        "years": [
                            {
                                "yearReport": 2025,
                                "lengthReport": 5,
                                "publicDate": "2026-03-20",
                                "noc143": 50_000_000_000.0,
                            }
                        ],
                        "quarters": [],
                    },
                }
            elif sec == "INCOME_STATEMENT":
                body = {
                    "successful": True,
                    "data": {
                        "years": [
                            {
                                "yearReport": 2025,
                                "lengthReport": 5,
                                "publicDate": "2026-03-20",
                                "isa23": 4500.0,
                                "isa3": 100_000_000_000.0,
                            }
                        ],
                        "quarters": [],
                    },
                }
            else:
                body = {"successful": True, "data": {"years": [], "quarters": []}}
            return httpx.Response(200, content=json.dumps(body).encode("utf-8"))

        return httpx.Client(
            transport=httpx.MockTransport(_handler),
            follow_redirects=False,
            trust_env=False,
        )


def test_vietcap_supplement_online_sync_and_offline_no_resource_compat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FININTEL_DISCLOSURE_FETCH_ONLINE", raising=False)
    monkeypatch.setattr(
        StateStoreResource,
        "pipeline_write_lock",
        lambda self, timeout=30.0: nullcontext(),
    )
    assert "{ticker}" in VIETCAP_SECTION_URL_TEMPLATE
    data_root = tmp_path / "data"
    curated = data_root / "curated"
    curated.mkdir(parents=True)
    pl.DataFrame(
        {
            "issuer_id": ["FPT"],
            "ticker": ["FPT"],
            "exchange": ["HOSE"],
            "company_name_vn": ["FPT Corp"],
            "accounting_regime": ["CORPORATE"],
            "icb_code_level2": ["9500"],
            "icb_name_level2": ["Công nghệ"],
            "icb_code_level3": ["9530"],
            "icb_name_level3": ["Phần mềm"],
            "industry_snapshot_date": [date(2025, 1, 1)],
            "delisted_date": [None],
        },
        schema=ISSUERS_SCHEMA,
    ).write_parquet(curated / "issuers.parquet")
    pl.DataFrame(
        [
            {
                "filing_id": "f_fpt_2025",
                "issuer_id": "FPT",
                "ticker_at_filing": "FPT",
                "source_provider": "fhsc",
                "statement_type": "INCOME_STATEMENT",
                "statement_scope": "CONSOLIDATED",
                "period_type": "ANNUAL",
                "fiscal_year": 2025,
                "fiscal_quarter": None,
                "fiscal_year_start_date": date(2025, 1, 1),
                "period_start_date": date(2025, 1, 1),
                "period_end_date": date(2025, 12, 31),
                "period_days": 365,
                "taxonomy_version": "VAS_TT200_2014",
                "unit_multiplier": 1,
                "audit_status": "AUDITED",
                "audit_opinion": "UNMODIFIED",
                "revision_no": 1,
                "revision_reason": "ORIGINAL",
                "published_at": date(2026, 3, 20),
                "published_at_basis": "EXACT_FILING",
                "effective_available_at": date(2026, 3, 20),
                "is_filed_late": False,
                "source_filing_ids": ["f_fpt_2025"],
                "metric_id": "IS_NET_REVENUE",
                "value_type": "FLOW",
                "unit": "VND",
                "sign_convention": "POSITIVE_REVENUE",
                "comparable_across_taxonomy": True,
                "raw_metric_key": "doanhthuthuan",
                "value": 100_000_000_000.0,
                "derivation_method": "REPORTED_DIRECTLY",
            }
        ],
        schema=FACT_SCHEMA,
    ).write_parquet(curated / "financial_facts.parquet")

    # 1. Online collector populates NOTE/CASH_FLOW/INCOME_STATEMENT/vietcap_iq caches
    fetcher = _MockVietcapFetcher(fetch_online=True)
    summary = sync_vietcap_supplement_json_caches(
        data_root=data_root, tickers=["FPT"], fetcher=fetcher
    )
    assert summary.fetched_files == 4
    assert (
        data_root / "raw_disclosures" / "vietcap_supplement" / "NOTE" / "FPT.json"
    ).is_file()
    assert (data_root / "raw_disclosures" / "vietcap_iq" / "FPT.json").is_file()

    # 2. Direct materialize WITHOUT disclosure_fetcher resource key works offline
    paths = FinIntelPathsResource(project_root=str(tmp_path), data_root=str(data_root))
    state = StateStoreResource(data_root=str(data_root))
    storage = StorageResource(backend="parquet")
    with dg.DagsterInstance.ephemeral() as instance:
        res = dg.materialize(
            [vietcap_supplement_asset],
            instance=instance,
            resources={"paths": paths, "state": state, "storage": storage},
        )
        assert res.success
    rebuilt = pl.read_parquet(curated / "vietcap_supplement_facts.parquet")
    assert set(rebuilt["metric_id"].to_list()) >= {
        "CF_DEPRECIATION_AMORTIZATION",
        "IS_EPS_BASIC_REPORTED",
    }
    _ = VietcapSupplementConfig(fetch_online=False)


def test_hnx_cbonds_env_override_fault_isolation_ssrf_guard_and_pit_upsert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "FININTEL_CBONDS_URL_TEMPLATE",
        "https://partner-bonds.example.vn/v2/{ticker}?as_of={as_of}",
    )
    monkeypatch.setenv("FININTEL_CBONDS_ALLOWED_HOSTS", "partner-bonds.example.vn")
    monkeypatch.delenv("FININTEL_CBONDS_FEED_DIR", raising=False)

    def _public_resolver(
        host: str, port: int, *_args: Any, **_kwargs: Any
    ) -> list[Any]:
        _ = host
        return [(2, 1, 6, "", ("93.184.216.34", port))]

    def _handler(request: httpx.Request) -> httpx.Response:
        if "/BAD" in request.url.path:
            return httpx.Response(503, content=b"Service Unavailable")
        return httpx.Response(
            200,
            content=b'[{"bond_code":"HPG1","issue_date":"2025-01-01","maturity_date":"2026-10-01","outstanding_value_vnd":100000000000,"payment_delay_flag":false}]',
        )

    client = httpx.Client(
        transport=httpx.MockTransport(_handler),
        follow_redirects=False,
        trust_env=False,
    )
    collector = HnxCbondsCollector.from_env(
        client=client, resolver=_public_resolver, min_request_interval_seconds=0.0
    )
    df = collector.fetch_bond_signals(
        tickers=["BAD", "HPG"],
        as_of=date(2026, 3, 1),
        issuer_id_by_ticker={"BAD": "VN_BAD", "HPG": "VN_HPG"},
        isolate_ticker_errors=True,
    )
    assert df.height == 1
    assert df["issuer_id"][0] == "VN_HPG"

    # >= 80% failure across >= 5 tickers raises TransientSourceError instead of silent empty table
    with pytest.raises(TransientSourceError):
        collector.fetch_bond_signals(
            tickers=["BAD1", "BAD2", "BAD3", "BAD4", "HPG"],
            as_of=date(2026, 3, 1),
            isolate_ticker_errors=True,
        )

    # Wait: "/BAD" matches "/BAD1".."/BAD4"! Let's also verify SSRF private IP is NEVER swallowed:
    def _private_resolver(
        host: str, port: int, *_args: Any, **_kwargs: Any
    ) -> list[Any]:
        _ = host
        return [(2, 1, 6, "", ("169.254.169.254", port))]

    ssrf_collector = HnxCbondsCollector.from_env(
        client=client, resolver=_private_resolver, min_request_interval_seconds=0.0
    )
    with pytest.raises(ContractViolationError):
        ssrf_collector.fetch_bond_signals(
            tickers=["HPG"],
            as_of=date(2026, 3, 1),
            isolate_ticker_errors=True,
        )

    target = tmp_path / "bonds" / "corporate_bond_signals.parquet"
    write_bond_signals_parquet(df, target)

    df_later = parse_hnx_cbonds_payload(
        b'[{"bond_code":"HPG1","issue_date":"2025-01-01","maturity_date":"2026-10-01","outstanding_value_vnd":80000000000,"payment_delay_flag":false}]',
        issuer_id="VN_HPG",
        ticker="HPG",
        as_of_date=date(2026, 4, 1),
        source_provider="hnx_cbonds",
        source_url="https://partner-bonds.example.vn/v2/HPG?as_of=2026-04-01",
    )
    write_bond_signals_parquet(df_later, target)
    merged = pl.read_parquet(target)
    assert merged.height == 2
    assert merged["as_of_date"].to_list() == [date(2026, 3, 1), date(2026, 4, 1)]
