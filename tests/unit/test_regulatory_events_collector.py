"""Unit tests for the ML-03a Ground-Truth Regulatory Events Collector (Port 1)."""

from __future__ import annotations

import importlib
import json
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from finintel.exceptions import ContractViolationError, RateLimitOrCircuitOpenError
from finintel.ingestion.regulatory_events_collector import (
    ClassifiedHeadline,
    CuratedRegulatoryEventsCollector,
    PoliteHostHttpClient,
    RawHeadlineCandidate,
    build_mandatory_delistings_table,
    build_regulatory_events_table,
    classify_regulatory_headline,
    collect_ticker_raw_candidates,
    compute_payload_sha256,
    extract_audit_opinion_records,
    parse_cafef_events_candidates,
    parse_vietcap_news_candidates,
    read_cached_raw_receipt,
    validate_regulatory_url,
    write_raw_receipt,
)
from finintel.ports.regulatory import (
    RegulatoryEventProvider,
    validate_regulatory_events,
)


def test_ssrf_url_validation_enforces_https_and_allowlist() -> None:
    ok_url = "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=HNG"
    assert validate_regulatory_url(ok_url) == ok_url
    assert (
        validate_regulatory_url(
            "https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol=POM"
        )
        == "https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol=POM"
    )

    for bad_url in (
        "http://iq.vietcap.com.vn/api/news",
        "https://user:pass@iq.vietcap.com.vn/api/news",
        "https://iq.vietcap.com.vn:8443/api/news",
        "https://evil.example.com/news",
        "https://127.0.0.1/news",
        "",
    ):
        with pytest.raises(ContractViolationError):
            validate_regulatory_url(bad_url)


def test_polite_client_retries_429_and_enforces_pacing() -> None:
    calls = 0
    sleeps: list[float] = []
    now = [100.0]

    def _clock() -> float:
        return now[0]

    def _sleep(sec: float) -> None:
        sleeps.append(sec)
        now[0] += sec

    def _transport(
        url: str, timeout: float, max_bytes: int, headers: Mapping[str, str]
    ) -> tuple[int, Mapping[str, str], bytes]:
        nonlocal calls
        _ = (url, timeout, max_bytes, headers)
        calls += 1
        if calls == 1:
            return 429, {"Retry-After": "1"}, b""
        return 200, {}, b'{"ok":true}'

    client = PoliteHostHttpClient(
        min_interval_seconds=0.6,
        max_retries=2,
        backoff_base_seconds=0.1,
        backoff_max_seconds=2.0,
        transport=_transport,
        sleeper=_sleep,
        clock=_clock,
    )
    data = client.get_bytes("https://iq.vietcap.com.vn/api/iq-insight-service/v1/news")
    assert data == b'{"ok":true}'
    assert calls == 2
    assert any(s >= 0.6 for s in sleeps)

    # Exhausting 429 retries raises RateLimitOrCircuitOpenError
    def _always_429(
        url: str, timeout: float, max_bytes: int, headers: Mapping[str, str]
    ) -> tuple[int, Mapping[str, str], bytes]:
        _ = (url, timeout, max_bytes, headers)
        return 429, {"Retry-After": "0.1"}, b""

    failing_client = PoliteHostHttpClient(
        min_interval_seconds=0.0,
        max_retries=1,
        backoff_base_seconds=0.01,
        backoff_max_seconds=0.2,
        transport=_always_429,
        sleeper=lambda _: None,
        clock=lambda: 0.0,
    )
    with pytest.raises(RateLimitOrCircuitOpenError):
        failing_client.get_bytes(
            "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news"
        )


def test_headline_classification_handles_real_cases_and_excludes_noise() -> None:
    # Real distress decisions
    ctrl = classify_regulatory_headline(
        "POM: Quyết định đưa cổ phiếu vào diện kiểm soát",
        event_date=date(2023, 4, 11),
    )
    assert ctrl is not None
    assert ctrl.kind == "EVENT"
    assert ctrl.event_type == "CONTROL"

    delist = classify_regulatory_headline(
        "PVX: Ngày 09/06/2020, ngày hủy niêm yết cổ phiếu của Tổng CTCP Xây lắp Dầu khí Việt Nam trên sàn HNX",
        event_date=date(2020, 5, 12),
    )
    assert delist is not None
    assert delist.kind == "EVENT"
    assert delist.event_type == "FORCED_DELISTING"
    assert delist.effective_from == date(2020, 6, 9)
    assert delist.exchange_hint == "HNX"

    restr = classify_regulatory_headline(
        "QBS: Hạn chế giao dịch từ 23/05/2024",
        event_date=date(2024, 5, 22),
    )
    assert restr is not None
    assert restr.event_type == "TRADING_RESTRICTION"
    assert restr.effective_from == date(2024, 5, 23)

    audit = classify_regulatory_headline(
        "PVX giảm lỗ sau soát xét, kiểm toán từ chối đưa ra kết luận",
        event_date=date(2021, 9, 4),
    )
    assert audit is not None
    assert audit.event_type == "ADVERSE_OR_DISCLAIMER_AUDIT"

    # Real resolution including Vietnam exchange typo "điện cảnh báo"
    res_hng = classify_regulatory_headline(
        "HNG: Quyết định chuyển cổ phiếu từ diện kiểm soát sang điện cảnh báo",
        event_date=date(2020, 9, 4),
    )
    assert res_hng is not None
    assert res_hng.kind == "RESOLUTION"
    assert res_hng.event_type == "CONTROL"

    # Control warning that also mentions possible delisting stays CONTROL, not FORCED_DELISTING
    ttf_ctrl = classify_regulatory_headline(
        "TTF: Giữ nguyên diện kiểm soát, khả năng hủy niêm yết bắt buộc đối với cổ phiếu TTF",
        event_date=date(2021, 9, 14),
    )
    assert ttf_ctrl is not None
    assert ttf_ctrl.kind == "EVENT"
    assert ttf_ctrl.event_type == "CONTROL"

    # False positives strictly excluded
    for noise in (
        "QBS: Quy chế hoạt động của Ban kiểm soát",
        "SMC: Thông báo về việc hủy niêm yết trái phiếu tại VSDC",
        "HBC: Giải trình biện pháp và lộ trình khắc phục tình trạng chứng khoán bị kiểm soát đặc biệt",
        "POM: Lưu ý công ty về khả năng hủy niêm yết",
        "HOSE lưu ý cổ phiếu SMC bị huỷ niêm yết bắt buộc",
        "HOSE nhắc nhở 2 Công ty của bầu Đức để tránh rơi vào hủy niêm yết bắt buộc",
        "SMC: Cổ phiếu có khả năng bị hủy niêm yết",
        "HNG: Công văn về việc HNG có khả năng hủy bỏ niêm yết bắt buộc",
        "Cổ phiếu PTL sẽ bị huỷ niêm yết",
        "PVL: Phúc đáp thông báo số 379/TB-SGDHN ngày 27/02/2023 về việc cổ phiếu PVL có khả năng bị hủy bỏ niêm yết",
        "PVL: Nhận được Quyết định đình chỉ xét xử phúc thẩm vụ án kinh doanh thương mại",
        "QBS: Công văn của đơn vị kiểm toán về không còn ý kiến ngoại trừ trên BCTC kiểm toán 2022",
        "POM: Quyết định đưa cổ phiếu vào diện cảnh báo",
    ):
        assert (
            classify_regulatory_headline(noise, event_date=date(2024, 4, 1)) is None
        ), f"Expected exclusion for: {noise}"


def test_parse_vietcap_and_cafef_fixtures_and_build_intervals(tmp_path: Path) -> None:
    vci_payload = json.dumps(
        {
            "successful": True,
            "data": {
                "totalPages": 1,
                "content": [
                    {
                        "newsTitle": "POM: Quyết định đưa cổ phiếu vào diện kiểm soát",
                        "publicDate": "2023-04-11T13:26:00",
                        "newsShortContent": "",
                    },
                    {
                        "newsTitle": "POM: Quyết định hủy niêm yết cổ phiếu",
                        "publicDate": "2024-04-11T10:26:00",
                        "newsShortContent": "Hủy niêm yết trên HOSE kể từ ngày 10/05/2024",
                    },
                    {
                        "newsTitle": "POM: Quyết định đưa vào diện hạn chế giao dịch và Thông báo về trạng thái chứng khoán",
                        "publicDate": "2024-05-22T12:23:00",
                        "newsShortContent": "",
                    },
                ],
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    vci_sha = write_raw_receipt(tmp_path, "vietcap_iq/POM_news_p0.json", vci_payload)
    vci_url = "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=POM&fromDate=2018-01-01&toDate=2026-11-22&page=0&size=1000"
    vci_cands, total_pages = parse_vietcap_news_candidates(
        "POM", vci_payload, issuer_id="POM", source_url=vci_url, payload_sha256=vci_sha
    )
    assert total_pages == 1
    assert len(vci_cands) == 3

    cafef_html = (
        '<div id="divEvents"><ul class="News_Title_Link">'
        '<li><span class="timeTitle">04/04/2025 15:00</span>'
        '<a class="docnhanhTitle" href="/du-lieu/DLG-1/dlg-dua-ra-khoi-dien-kiem-soat.chn" '
        'title="DLG: Quyết định về việc đưa cổ phiếu ra khỏi diện kiểm soát">DLG</a></li>'
        '<li><span class="timeTitle">04/04/2024 10:00</span>'
        '<a class="docnhanhTitle" href="/du-lieu/DLG-0/dlg-kiem-soat.chn" '
        'title="DLG: Quyết định đưa cổ phiếu vào diện kiểm soát">DLG</a></li>'
        "</ul></div>"
    ).encode("utf-8")
    cafef_sha = write_raw_receipt(
        tmp_path, "cafef_events/DLG_events_p1.html", cafef_html
    )
    cafef_url = "https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol=DLG&PageIndex=1"
    cafef_cands = parse_cafef_events_candidates(
        "DLG",
        cafef_html,
        issuer_id="DLG",
        source_url=cafef_url,
        payload_sha256=cafef_sha,
    )
    assert len(cafef_cands) == 2

    # Verify UPCOM demotion still captures exchange_delisted_from == "HOSE" for POM
    # and DLG resolution closes CONTROL interval
    reg_df = build_regulatory_events_table(
        [*vci_cands, *cafef_cands],
        exchange_by_issuer={"POM": "UPCOM", "DLG": "HOSE"},
    )
    validated = validate_regulatory_events(reg_df)
    assert validated.height == 4

    pom_ctrl = validated.filter(
        (pl.col("issuer_id") == "POM") & (pl.col("event_type") == "CONTROL")
    ).row(0, named=True)
    assert pom_ctrl["event_stage"] == "FIRST_ENTRY"
    assert pom_ctrl["resolution_date"] == date(2024, 5, 10)

    pom_delist = validated.filter(
        (pl.col("issuer_id") == "POM") & (pl.col("event_type") == "FORCED_DELISTING")
    ).row(0, named=True)
    assert pom_delist["event_stage"] == "ESCALATION"
    assert pom_delist["effective_from"] == date(2024, 5, 10)
    assert pom_delist["exchange_delisted_from"] == "HOSE"

    dlg_ctrl = validated.filter(
        (pl.col("issuer_id") == "DLG") & (pl.col("event_type") == "CONTROL")
    ).row(0, named=True)
    assert dlg_ctrl["event_stage"] == "FIRST_ENTRY"
    assert dlg_ctrl["resolution_date"] == date(2025, 4, 4)

    delist_summary = build_mandatory_delistings_table(
        validated, exchange_by_issuer={"POM": "UPCOM", "DLG": "HOSE"}
    )
    assert delist_summary.height == 1
    assert delist_summary.row(0, named=True)["exchange_delisted_from"] == "HOSE"
    assert delist_summary.row(0, named=True)["current_exchange"] == "UPCOM"


def test_raw_cache_audit_opinions_and_provider_protocol(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    payload = json.dumps(
        {
            "successful": True,
            "data": {
                "totalPages": 1,
                "content": [
                    {
                        "newsTitle": "PVX giảm lỗ sau soát xét, kiểm toán từ chối đưa ra kết luận",
                        "publicDate": "2021-09-04T10:00:00",
                    },
                    {
                        "newsTitle": "HNG bị kiểm toán nghi ngờ khả năng hoạt động liên tục",
                        "publicDate": "2024-08-30T10:00:00",
                    },
                ],
            },
        }
    ).encode("utf-8")
    rel = "vietcap_iq/PVX_news_p0.json"
    sha = write_raw_receipt(raw_dir, rel, payload)
    cached = read_cached_raw_receipt(raw_dir, rel)
    assert cached is not None
    assert cached[1] == sha == compute_payload_sha256(payload)

    # Empty CafeF cached page so collect_ticker_raw_candidates uses 100% cache without HTTP
    write_raw_receipt(raw_dir, "cafef_events/PVX_events_p1.html", b"<div></div>")
    client = PoliteHostHttpClient(
        transport=lambda *_args: (_ for _ in ()).throw(
            AssertionError("Network should not be called when cache hits")
        )
    )
    cands, outcome = collect_ticker_raw_candidates(
        ticker="PVX",
        issuer_id="PVX",
        current_exchange="UPCOM",
        raw_dir=raw_dir,
        client=client,
        use_cache=True,
    )
    assert outcome.errors == ()
    assert len(cands) == 2

    opinions = extract_audit_opinion_records(cands)
    assert {o.opinion_category for o in opinions} == {"DISCLAIMER", "GOING_CONCERN"}

    reg_df = build_regulatory_events_table(cands, exchange_by_issuer={"PVX": "UPCOM"})
    ledger_path = tmp_path / "regulatory_events.parquet"
    reg_df.write_parquet(ledger_path)

    provider = CuratedRegulatoryEventsCollector(ledger_path)
    assert isinstance(provider, RegulatoryEventProvider)
    assert provider.fetch_events(as_of=date(2020, 12, 31)).is_empty()
    fetched = provider.fetch_events(tickers=["PVX"], as_of=date(2022, 1, 1))
    assert fetched.height == 1
    assert fetched.row(0, named=True)["event_type"] == "ADVERSE_OR_DISCLAIMER_AUDIT"


def test_reentry_after_resolution_starts_new_first_entry() -> None:
    sha = "a" * 64
    cands = [
        RawHeadlineCandidate(
            issuer_id="ABC",
            ticker="ABC",
            event_date=date(2020, 4, 1),
            raw_headline="ABC: Quyết định đưa cổ phiếu vào diện kiểm soát",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=ABC",
            payload_sha256=sha,
        ),
        RawHeadlineCandidate(
            issuer_id="ABC",
            ticker="ABC",
            event_date=date(2021, 5, 1),
            raw_headline="ABC: Quyết định đưa cổ phiếu ra khỏi diện kiểm soát",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=ABC",
            payload_sha256=sha,
        ),
        RawHeadlineCandidate(
            issuer_id="ABC",
            ticker="ABC",
            event_date=date(2023, 4, 1),
            raw_headline="ABC: Quyết định đưa cổ phiếu vào diện kiểm soát",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=ABC",
            payload_sha256=sha,
        ),
    ]
    df = build_regulatory_events_table(cands, exchange_by_issuer={"ABC": "HOSE"})
    assert df.height == 2
    assert df.get_column("event_stage").to_list() == ["FIRST_ENTRY", "FIRST_ENTRY"]


def test_board_transfer_upgrade_is_not_forced_delisting_and_hnx_format_detected() -> (
    None
):
    sha = "b" * 64
    cands = [
        # DGC HNX -> HOSE board transfer (must NOT emit FORCED_DELISTING)
        RawHeadlineCandidate(
            issuer_id="DGC",
            ticker="DGC",
            event_date=date(2020, 7, 7),
            raw_headline="DGC: Quyết định về việc chấp thuận niêm yết cổ phiếu lần đầu",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=DGC",
            payload_sha256=sha,
        ),
        RawHeadlineCandidate(
            issuer_id="DGC",
            ticker="DGC",
            event_date=date(2020, 7, 13),
            raw_headline="DGC: Ngày 20/07/2020, ngày hủy niêm yết cổ phiếu của CTCP Tập đoàn Hóa chất Đức Giang",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=DGC",
            payload_sha256=sha,
        ),
        # PVV genuine HNX -> UPCOM forced delisting
        RawHeadlineCandidate(
            issuer_id="PVV",
            ticker="PVV",
            event_date=date(2019, 5, 3),
            raw_headline="PVV: Ngày 24/05/2019, ngày hủy niêm yết cổ phiếu của Công ty cổ phần Vinaconex 39",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=PVV",
            payload_sha256=sha,
        ),
    ]
    df = build_regulatory_events_table(
        cands, exchange_by_issuer={"DGC": "HOSE", "PVV": "UPCOM"}
    )
    assert df.filter(pl.col("issuer_id") == "DGC").is_empty()
    pvv = df.filter(pl.col("issuer_id") == "PVV").row(0, named=True)
    assert pvv["event_type"] == "FORCED_DELISTING"
    assert pvv["exchange_delisted_from"] == "HNX"
    assert pvv["effective_from"] == date(2019, 5, 24)


def test_task05_uncapped_post_2026_dates_and_incremental_receipt_replay(
    tmp_path: Path,
) -> None:
    """TASK-05: Port 1 removes 2026 date caps and replays cached receipts + fresh p0..p1 chronologically."""
    raw_dir = tmp_path / "raw_reg"
    # Cached historical receipt p2 from 2024 (entry into CONTROL)
    p2_payload = json.dumps(
        {
            "successful": True,
            "data": {
                "totalPages": 3,
                "content": [
                    {
                        "newsTitle": "HBC: Quyết định đưa cổ phiếu vào diện kiểm soát",
                        "publicDate": "2024-04-10T09:00:00",
                    }
                ],
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    write_raw_receipt(raw_dir, "vietcap_iq/HBC_news_p2.json", p2_payload)
    write_raw_receipt(raw_dir, "cafef_events/HBC_events_p1.html", b"<div></div>")

    def _transport(
        url: str,
        timeout_seconds: float,
        max_bytes: int,
        headers: Mapping[str, str],
    ) -> tuple[int, Mapping[str, str], bytes]:
        _ = (timeout_seconds, max_bytes, headers)
        if "vietcap.com.vn" in url and "page=0" in url:
            body = {
                "successful": True,
                "data": {
                    "totalPages": 3,
                    "content": [
                        {
                            "newsTitle": "HBC: Quyết định đưa cổ phiếu ra khỏi diện kiểm soát",
                            "publicDate": "2027-03-15T14:00:00",
                        }
                    ],
                },
            }
            return 200, {}, json.dumps(body, ensure_ascii=False).encode("utf-8")
        if "vietcap.com.vn" in url and "page=1" in url:
            body = {"successful": True, "data": {"totalPages": 3, "content": []}}
            return 200, {}, json.dumps(body).encode("utf-8")
        if "cafef.vn" in url:
            return 200, {}, b"<div></div>"
        raise AssertionError(f"Unexpected URL (p2 should hit cache!): {url}")

    client = PoliteHostHttpClient(
        min_interval_seconds=0.0,
        transport=_transport,
        sleeper=lambda _s: None,
    )
    cands, outcome = collect_ticker_raw_candidates(
        ticker="HBC",
        issuer_id="VN_HBC",
        current_exchange="UPCOM",
        raw_dir=raw_dir,
        client=client,
        to_date=date(2027, 4, 1),
        use_cache=True,
        refresh_head_pages=2,
    )
    assert outcome.errors == ()
    reg_df = build_regulatory_events_table(
        cands, exchange_by_issuer={"VN_HBC": "UPCOM"}
    )
    assert reg_df.height == 1
    row = reg_df.row(0, named=True)
    assert row["event_type"] == "CONTROL"
    assert row["effective_from"] == date(2024, 4, 10)
    assert row["resolution_date"] == date(2027, 3, 15)


def test_task05_cross_provider_reconciliation_emits_info_code_and_metric() -> None:
    """TASK-05: reconcile_cross_provider_facts flags >0.5% anchor discrepancy in info_codes without deleting facts."""
    from finintel.normalization.reconciliation import (
        CROSS_PROVIDER_DISCREPANCY_CODE,
        get_reconciliation_metrics_registry,
        reconcile_cross_provider_facts,
    )
    from finintel.quality.gate import evaluate_quality_gate
    from finintel.storage.schemas import canonicalize_financial_facts

    def _fact_row(
        metric_id: str,
        val: float,
        provider: str,
        filing_id: str,
        stmt: str = "BALANCE_SHEET",
        vtype: str = "STOCK",
    ) -> dict[str, object]:
        return {
            "issuer_id": "VN_FPT",
            "filing_id": filing_id,
            "statement_type": stmt,
            "statement_scope": "CONSOLIDATED",
            "period_type": "ANNUAL",
            "fiscal_year": 2025,
            "fiscal_quarter": None,
            "fiscal_year_start_date": date(2025, 1, 1),
            "period_start_date": date(2025, 1, 1),
            "period_end_date": date(2025, 12, 31),
            "period_days": 365,
            "published_at": date(2026, 3, 20),
            "published_at_basis": "EXACT_FILING",
            "effective_available_at": date(2026, 3, 20),
            "is_exact_filing_date": True,
            "metric_id": metric_id,
            "value": val,
            "value_type": vtype,
            "currency": "VND",
            "unit_scale": 1,
            "audit_status": "AUDITED",
            "audit_opinion": "UNMODIFIED",
            "taxonomy_version": "VAS_TT200_2014",
            "derivation_method": "REPORTED_DIRECTLY",
            "revision_no": 1,
            "revision_reason": "ORIGINAL",
            "source_filing_ids": [filing_id],
            "source_provider": provider,
        }

    facts = canonicalize_financial_facts(
        pl.DataFrame(
            [
                _fact_row("BS_TOTAL_ASSETS", 100_000_000_000.0, "fhsc", "f_fhsc_bs"),
                _fact_row(
                    "BS_TOTAL_LIABILITIES", 40_000_000_000.0, "fhsc", "f_fhsc_bs"
                ),
                _fact_row("BS_TOTAL_EQUITY", 60_000_000_000.0, "fhsc", "f_fhsc_bs"),
                _fact_row(
                    "IS_NET_REVENUE",
                    80_000_000_000.0,
                    "fhsc",
                    "f_fhsc_is",
                    "INCOME_STATEMENT",
                    "FLOW",
                ),
                _fact_row(
                    "IS_NET_INCOME",
                    12_000_000_000.0,
                    "fhsc",
                    "f_fhsc_is",
                    "INCOME_STATEMENT",
                    "FLOW",
                ),
                _fact_row(
                    "IS_NET_INCOME_PARENT",
                    100_000_000.0,
                    "fhsc",
                    "f_fhsc_is",
                    "INCOME_STATEMENT",
                    "FLOW",
                ),
                _fact_row(
                    "CF_OPERATING_CASH_FLOW",
                    15_000_000_000.0,
                    "fhsc",
                    "f_fhsc_cf",
                    "CASH_FLOW",
                    "FLOW",
                ),
                _fact_row(
                    "CF_DEPRECIATION_AMORTIZATION",
                    5_000_000_000.0,
                    "fhsc",
                    "f_fhsc_cf",
                    "CASH_FLOW",
                    "FLOW",
                ),
                # Vietcap IQ: BS_TOTAL_ASSETS matches within 0.1% (no warn), IS_NET_REVENUE differs by 1.0% (> 0.5% -> WARN!),
                # IS_NET_INCOME_PARENT differs by 2M on small 100M base (< 0.5% of 1e9 materiality floor -> no warn!)
                _fact_row(
                    "BS_TOTAL_ASSETS", 100_050_000_000.0, "vietcap_iq", "f_vci_bs"
                ),
                _fact_row(
                    "IS_NET_REVENUE",
                    80_800_000_000.0,
                    "vietcap_iq",
                    "f_vci_is",
                    "INCOME_STATEMENT",
                    "FLOW",
                ),
                _fact_row(
                    "IS_NET_INCOME_PARENT",
                    102_000_000.0,
                    "vietcap_iq",
                    "f_vci_is",
                    "INCOME_STATEMENT",
                    "FLOW",
                ),
            ]
        )
    )
    reg = get_reconciliation_metrics_registry()
    before = (
        reg.get_sample_value(
            "finintel_provider_discrepancy_total", {"metric_id": "IS_NET_REVENUE"}
        )
        or 0.0
    )

    rec_res = reconcile_cross_provider_facts(facts)
    assert rec_res.discrepancies.height == 1
    assert rec_res.discrepancies["metric_id"].to_list() == ["IS_NET_REVENUE"]

    after = (
        reg.get_sample_value(
            "finintel_provider_discrepancy_total", {"metric_id": "IS_NET_REVENUE"}
        )
        or 0.0
    )
    assert after == before + 1.0

    qg_res = evaluate_quality_gate(
        rec_res.coalesced_facts,
        extra_info_signals=rec_res.info_signals,
    )
    assert qg_res.audit_quarantine.is_empty()
    assert qg_res.clean_facts.height == 8
    summary_row = qg_res.quality_summary.row(0, named=True)
    assert summary_row["quality_status"] == "PASS"
    assert CROSS_PROVIDER_DISCREPANCY_CODE in summary_row["info_codes"]
    assert CROSS_PROVIDER_DISCREPANCY_CODE not in summary_row["warning_codes"]

    # Direct evaluate_quality_gate(facts) on uncoalesced multi-provider facts preserves ALL rows (no premature deletion)
    # while emitting CROSS_PROVIDER_DISCREPANCY_WARN into quality_summary.info_codes!
    qg_auto = evaluate_quality_gate(facts)
    assert qg_auto.clean_facts.height == 11
    assert set(qg_auto.clean_facts["source_provider"].to_list()) == {
        "fhsc",
        "vietcap_iq",
    }
    assert (
        CROSS_PROVIDER_DISCREPANCY_CODE
        in qg_auto.quality_summary.row(0, named=True)["info_codes"]
    )


def test_task05_quality_gate_catches_intra_provider_dup_and_audit_tier_reconcile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASK-05 regression: intra-provider dup PK caught, audit-tier mismatch ignored, /metrics exposed, offline=0 HTTP."""
    from prometheus_client import CollectorRegistry

    from finintel.normalization.reconciliation import (
        CROSS_PROVIDER_DISCREPANCY_CODE,
        reconcile_cross_provider_facts,
    )
    from finintel.quality.gate import evaluate_quality_gate
    from finintel.quality.rules import QualityGateConfig
    from finintel.serving.observability import generate_metrics_payload
    from finintel.storage.schemas import canonicalize_financial_facts

    def _row(
        metric_id: str,
        value: float,
        provider: str,
        filing_id: str,
        statement_type: str = "BALANCE_SHEET",
        value_type: str = "STOCK",
        audit_status: str = "UNAUDITED",
        revision_no: int = 1,
        published_at: date = date(2026, 4, 20),
    ) -> dict[str, object]:
        return {
            "issuer_id": "VN_FPT",
            "filing_id": filing_id,
            "statement_type": statement_type,
            "statement_scope": "CONSOLIDATED",
            "period_type": "QUARTER",
            "fiscal_year": 2026,
            "fiscal_quarter": 1,
            "fiscal_year_start_date": date(2026, 1, 1),
            "period_start_date": date(2026, 1, 1),
            "period_end_date": date(2026, 3, 31),
            "period_days": 90,
            "published_at": published_at,
            "published_at_basis": "EXACT_FILING",
            "effective_available_at": published_at,
            "is_exact_filing_date": True,
            "metric_id": metric_id,
            "value": value,
            "value_type": value_type,
            "currency": "VND",
            "unit_scale": 1,
            "audit_status": audit_status,
            "audit_opinion": "NOT_APPLICABLE",
            "taxonomy_version": "VAS_TT200_2014",
            "derivation_method": "REPORTED_DIRECTLY",
            "revision_no": revision_no,
            "revision_reason": "ORIGINAL" if revision_no == 1 else "RESTATED",
            "source_filing_ids": [filing_id],
            "source_provider": provider,
        }

    # 1. AUDITED fhsc vs UNAUDITED vietcap_iq must NOT emit false discrepancy warning.
    audit_mix = canonicalize_financial_facts(
        pl.DataFrame(
            [
                _row(
                    "BS_TOTAL_ASSETS",
                    115_000_000_000.0,
                    "fhsc",
                    "f_aud",
                    audit_status="AUDITED",
                ),
                _row(
                    "BS_TOTAL_ASSETS",
                    100_000_000_000.0,
                    "vietcap_iq",
                    "f_un",
                    audit_status="UNAUDITED",
                ),
            ]
        )
    )
    mix_res = reconcile_cross_provider_facts(audit_mix, record_metrics=False)
    assert mix_res.discrepancies.is_empty()
    assert mix_res.info_signals.is_empty()

    # 2. Same audit_status discrepancy exposes finintel_provider_discrepancy_total via generate_metrics_payload.
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    same_tier = canonicalize_financial_facts(
        pl.DataFrame(
            [
                _row(
                    "BS_TOTAL_ASSETS",
                    105_000_000_000.0,
                    "fhsc",
                    "f_a1",
                    audit_status="AUDITED",
                ),
                _row(
                    "BS_TOTAL_ASSETS",
                    100_000_000_000.0,
                    "vietcap_iq",
                    "f_a2",
                    audit_status="AUDITED",
                ),
            ]
        )
    )
    same_res = reconcile_cross_provider_facts(same_tier, record_metrics=True)
    assert same_res.discrepancies.height == 1
    assert CROSS_PROVIDER_DISCREPANCY_CODE in same_res.info_signals["code"].to_list()
    prom_text = generate_metrics_payload(CollectorRegistry()).decode("utf-8")
    assert (
        'finintel_provider_discrepancy_total{metric_id="BS_TOTAL_ASSETS"}' in prom_text
    )

    # 3. Duplicate primary key inside fhsc is still caught even when vietcap_iq is also present!
    dup_facts = pl.concat(
        [
            canonicalize_financial_facts(
                pl.DataFrame(
                    [_row("BS_TOTAL_ASSETS", 100_000_000_000.0, "fhsc", "f_dup_1")]
                )
            ),
            canonicalize_financial_facts(
                pl.DataFrame(
                    [
                        _row("BS_TOTAL_ASSETS", 101_000_000_000.0, "fhsc", "f_dup_1"),
                        _row(
                            "BS_TOTAL_ASSETS",
                            100_000_000_000.0,
                            "vietcap_iq",
                            "f_vci_1",
                        ),
                    ]
                )
            ),
        ]
    )
    qg_dup = evaluate_quality_gate(
        dup_facts, config=QualityGateConfig(max_critical_issuer_ratio=1.0)
    )
    assert "DUPLICATE_PRIMARY_KEY" in qg_dup.audit_quarantine["rule_code"].to_list()

    # 4. Offline mode (fetch_online=False) makes ZERO HTTP requests on cache miss.
    def _forbid_http(
        url: str, timeout_seconds: float, max_bytes: int, headers: Mapping[str, str]
    ) -> tuple[int, Mapping[str, str], bytes]:
        raise AssertionError(f"Offline Port 1 must not hit network: {url}")

    offline_client = PoliteHostHttpClient(
        min_interval_seconds=0.0, transport=_forbid_http, sleeper=lambda _s: None
    )
    cands, out = collect_ticker_raw_candidates(
        ticker="HPG",
        issuer_id="VN_HPG",
        current_exchange="HOSE",
        raw_dir=tmp_path / "partial_raw",
        client=offline_client,
        use_cache=True,
        fetch_online=False,
    )
    assert cands == []
    assert out.errors == ()


# --- T1.1: classifier overhaul — real headlines, 7 error groups, 28 cases -------


def _t11_classify(headline: str) -> ClassifiedHeadline | None:
    return classify_regulatory_headline(headline, event_date=date(2024, 4, 1))


def _t11_assert_event(headline: str, event_type: str, *, is_continuation: bool) -> None:
    result = _t11_classify(headline)
    assert result is not None, f"Expected EVENT/{event_type} for: {headline}"
    assert result.kind == "EVENT", headline
    assert result.event_type == event_type, headline
    assert result.is_continuation is is_continuation, headline


def _t11_assert_resolution(headline: str, event_type: str) -> None:
    result = _t11_classify(headline)
    assert result is not None, f"Expected RESOLUTION/{event_type} for: {headline}"
    assert result.kind == "RESOLUTION", headline
    assert result.event_type == event_type, headline
    assert result.is_continuation is False, headline


def test_tr_resolution_with_bi_and_ticker_and_no_ticker_not_misclassified_as_event() -> (
    None
):
    """T1.1 group 1: TR removals (with/without 'bị', ticker, no ticker) are RESOLUTION."""
    for headline in (
        "đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch",
        "đưa cổ phiếu ACS ra khỏi diện bị hạn chế giao dịch",
        "đưa cổ phiếu ACS ra khỏi diện hạn chế giao dịch",
        "đưa ra khỏi diện bị hạn chế giao dịch",
        "Ra khỏi diện bị hạn chế giao dịch",
        "dỡ bỏ diện hạn chế giao dịch đối với cổ phiếu ACM",
        # Exchange typo "hiện" (SAC): still a removal, not an onset.
        "ra khỏi hiện bị hạn chế giao dịch",
    ):
        _t11_assert_resolution(headline, "TRADING_RESTRICTION")


def test_control_and_suspension_resolutions_handle_bi_ticker_and_tam_ngung() -> None:
    """T1.1 group 2: CONTROL/SUSPENSION removals incl. 'bị', ticker, 'tạm ngừng'."""
    _t11_assert_resolution("đưa cổ phiếu ACS ra khỏi diện kiểm soát", "CONTROL")
    _t11_assert_resolution("đưa cổ phiếu FID ra khỏi diện bị kiểm soát", "CONTROL")
    _t11_assert_resolution(
        "chuyển cổ phiếu ACS từ diện kiểm soát sang diện cảnh báo", "CONTROL"
    )
    _t11_assert_resolution(
        "HNM: Đưa cổ phiếu ra khỏi diện tạm ngừng giao dịch chuyển sang diện bị cảnh báo",
        "SUSPENSION",
    )
    _t11_assert_resolution("dỡ bỏ kiểm soát đối với cổ phiếu CT6", "CONTROL")


def test_silent_drop_recovery_upcom_tr_and_dien_bi_kiem_soat_and_dien_typo() -> None:
    """T1.1 group 3: silent-drop entries (UPCoM TR, 'diện bị kiểm soát', 'điện')."""
    _t11_assert_event(
        "ACS: Thông báo về việc hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    _t11_assert_event(
        "ABC: Thông báo hạn chế giao dịch cổ phiếu",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    _t11_assert_event(
        "AAV: Quyết định đưa cổ phiếu vào diện bị kiểm soát",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "KSQ: Đưa cổ phiếu KSQ vào diện bị kiểm soát",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "AAT: Chuyển cổ phiếu từ diện cảnh báo sang điện kiểm soát",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "AGM: Chuyển cổ phiếu sang kiểm soát từ ngày 10/05/2023",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "XPH: Quyết định về việc đưa cổ phiếu XPH vào diện hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    # F5 (Fix Round 1, brief correction): TR entry "hạn chế giao dịch ..."
    # allows an intervening subject before "từ|kể từ".
    _t11_assert_event(
        "Hạn chế giao dịch cổ phiếu từ ngày 01/04/2024",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )


def test_continuation_duy_tri_separated_from_composite_new_entry() -> None:
    """T1.1 group 4: 'duy trì'/'giữ nguyên' are CONTINUATION; composites are entries."""
    _t11_assert_event(
        "ABC: Thông báo duy trì diện hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=True,
    )
    _t11_assert_event(
        "CIG: Giữ nguyên diện kiểm soát đối với cổ phiếu CIG",
        "CONTROL",
        is_continuation=True,
    )
    _t11_assert_event(
        "Tiếp tục duy trì diện bị hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=True,
    )
    # Composite genuine entries: a heavier state is announced, so the entry
    # verb wins over the "duy trì" of the old (lighter) state.
    _t11_assert_event(
        "ECI: Đưa ra khỏi diện bị cảnh báo và Quyết định đưa vào diện bị hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    _t11_assert_event(
        "CVN: Quyết định chuyển cổ phiếu từ diện kiểm soát sang diện hạn chế giao dịch và duy trì diện cảnh báo",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    _t11_assert_event(
        "DDG: Quyết định chuyển cổ phiếu từ diện cảnh báo sang diện hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    # F1 (Fix Round 1): the continuation gate must recognise the bare-form
    # entry verbs — "chuyển ... sang <state>" with no "diện" word, the
    # "rơi vào" CONTROL form, and the bare-"bị" TR form — so genuine
    # entries combined with "duy trì <old state>" are not misflagged.
    _t11_assert_event(
        "Chuyển cổ phiếu sang kiểm soát và duy trì diện cảnh báo",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "Chuyển cổ phiếu sang hạn chế giao dịch và duy trì diện cảnh báo",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    _t11_assert_event(
        "Cổ phiếu XYZ bị hạn chế giao dịch và duy trì diện cảnh báo",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    _t11_assert_event(
        "Cổ phiếu rơi vào diện kiểm soát và duy trì diện cảnh báo",
        "CONTROL",
        is_continuation=False,
    )


def test_resolution_does_not_swallow_entry_into_different_port1_state() -> None:
    """F2 (Fix Round 1): a composite that removes one state AND enters a
    different Port-1 state is an EVENT for the new state, not a pure RESOLUTION."""
    _t11_assert_event(
        "Đưa cổ phiếu ra khỏi diện tạm ngừng giao dịch và chuyển sang diện kiểm soát đặc biệt",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "Đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch và đưa vào diện kiểm soát",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "Đưa cổ phiếu ra khỏi diện bị kiểm soát và chuyển sang diện hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    # Guards: a transfer into WARNING (not a Port-1 state) stays a RESOLUTION.
    _t11_assert_resolution(
        "HNM: Đưa cổ phiếu ra khỏi diện tạm ngừng giao dịch chuyển sang diện bị cảnh báo",
        "SUSPENSION",
    )
    _t11_assert_resolution(
        "Đưa cổ phiếu ra khỏi diện kiểm soát và đưa vào diện cảnh báo",
        "CONTROL",
    )


def test_suspension_continuation_duy_tri_flagged_not_fresh_onset() -> None:
    """F3 (Fix Round 1): 'duy trì' SUSPENSION headlines carry is_continuation=True."""
    _t11_assert_event(
        "Quyết định về việc duy trì diện đình chỉ giao dịch",
        "SUSPENSION",
        is_continuation=True,
    )
    _t11_assert_event(
        "Quyết định duy trì đình chỉ giao dịch, duy trì kiểm soát và Thông báo tình trạng chứng khoán",
        "SUSPENSION",
        is_continuation=True,
    )
    # Guard: a pure suspension entry without "duy trì" is a fresh onset.
    _t11_assert_event(
        "Quyết định đình chỉ giao dịch cổ phiếu XYZ",
        "SUSPENSION",
        is_continuation=False,
    )


def test_remediation_plan_exclusion_yields_to_entry_verb() -> None:
    """F4 (Fix Round 1): entry-led announcements that merely mention the
    remediation plan are EVENTs; only plan-led notices stay excluded."""
    _t11_assert_event(
        "CBTT về việc đưa cổ phiếu IDJ vào diện bị kiểm soát theo QĐ của Sở giao dịch "
        "chứng khoán Hà Nội và biện pháp khắc phục",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "Công bố thông tin về biện pháp và lộ trình khắc phục tình trạng cổ phiếu LDP "
        "duy trì diện bị cảnh báo và đưa vào diện bị kiểm soát",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "CBTT biện pháp và lộ trình khắc phục tình trạng chứng khoán chuyển sang diện bị kiểm soát",
        "CONTROL",
        is_continuation=False,
    )
    # Guard: a plan-led notice with no entry verb stays excluded.
    assert (
        _t11_classify("SDG: Kế hoạch khắc phục tình trạng chứng khoán bị kiểm soát")
        is None
    )


def test_exclusions_block_ceo_personal_ban_remediation_plan_and_fulltime_restore() -> (
    None
):
    """T1.1 group 5: personal CEO ban + remediation plan excluded; DLG restore is a continuation."""
    assert (
        _t11_classify(
            "Tổng giám đốc Pharbaco (PBC) bị phạt và đình chỉ giao dịch chứng khoán "
            "do không báo cáo dự kiến giao dịch"
        )
        is None
    )
    assert (
        _t11_classify("SDG: Kế hoạch khắc phục tình trạng chứng khoán bị kiểm soát")
        is None
    )
    # Decided in the brief: still under CONTROL, so keep the active state
    # (is_continuation=True) instead of creating a fake FIRST_ENTRY onset.
    _t11_assert_event(
        "DLG: Cổ phiếu được giao dịch toàn thời gian trở lại dưới dạng chứng khoán bị kiểm soát",
        "CONTROL",
        is_continuation=True,
    )


def test_orphan_duy_tri_becomes_continuation_and_does_not_create_first_entry() -> None:
    """T1.2: an orphan 'duy trì' notice is a left-censored CONTINUATION, not a FIRST_ENTRY onset."""
    sha = "c" * 64
    cands = [
        RawHeadlineCandidate(
            issuer_id="ABC",
            ticker="ABC",
            event_date=date(2022, 5, 1),
            raw_headline="ABC: Duy trì diện hạn chế giao dịch",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=ABC",
            payload_sha256=sha,
        ),
        RawHeadlineCandidate(
            issuer_id="ABC",
            ticker="ABC",
            event_date=date(2022, 8, 1),
            raw_headline="ABC: Quyết định đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=ABC",
            payload_sha256=sha,
        ),
    ]
    df = build_regulatory_events_table(cands, exchange_by_issuer={"ABC": "HOSE"})
    assert df.height == 1
    row = df.row(0, named=True)
    assert row["event_stage"] == "CONTINUATION"
    assert row["event_type"] == "TRADING_RESTRICTION"
    assert row["resolution_date"] == date(2022, 8, 1)


def test_dedup_daily_prefers_entry_over_continuation_same_day() -> None:
    """T1.2 Step 3: same-day dedup keeps the genuine entry, never the continuation restatement."""
    sha = "d" * 64

    def _cand(headline: str) -> RawHeadlineCandidate:
        return RawHeadlineCandidate(
            issuer_id="ABC",
            ticker="ABC",
            event_date=date(2022, 5, 1),
            raw_headline=headline,
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=ABC",
            payload_sha256=sha,
        )

    entry = _cand("ABC: Quyết định đưa cổ phiếu vào diện hạn chế giao dịch")
    continuation = _cand("ABC: Duy trì diện hạn chế giao dịch")
    # Both orders: the entry must win so the onset is not silently lost.
    for cands in ([continuation, entry], [entry, continuation]):
        df = build_regulatory_events_table(cands, exchange_by_issuer={"ABC": "HOSE"})
        assert df.height == 1
        row = df.row(0, named=True)
        assert row["event_stage"] == "FIRST_ENTRY"
        assert row["event_type"] == "TRADING_RESTRICTION"


# ---------------------------------------------------------------------------
# T1.3: deterministic 786k-headline classifier audit + stratified validation
# ---------------------------------------------------------------------------


def _t13_cand(
    headline: str,
    *,
    issuer_id: str = "ABC",
    ticker: str = "ABC",
    event_date: date = date(2024, 4, 1),
) -> RawHeadlineCandidate:
    return RawHeadlineCandidate(
        issuer_id=issuer_id,
        ticker=ticker,
        event_date=event_date,
        raw_headline=headline,
        source_provider="vietcap_iq",
        source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=ABC",
        payload_sha256="e" * 64,
    )


def _t13_ledger_row(
    *,
    issuer_id: str = "ABC",
    event_date: date = date(2024, 3, 1),
    event_type: str = "TRADING_RESTRICTION",
    event_stage: str = "FIRST_ENTRY",
    raw_headline: str = "ABC: Quyết định đưa cổ phiếu vào diện hạn chế giao dịch",
) -> dict[str, object]:
    return {
        "issuer_id": issuer_id,
        "event_date": event_date,
        "effective_from": event_date,
        "resolution_date": None,
        "event_type": event_type,
        "event_stage": event_stage,
        "exchange_delisted_from": None,
        "source_provider": "vietcap_iq",
        "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=ABC",
        "raw_headline": raw_headline,
        "payload_sha256": "e" * 64,
    }


def _t13_ledger(rows: list[dict[str, object]]) -> pl.DataFrame:
    from finintel.storage.schemas import REGULATORY_EVENTS_SCHEMA

    return pl.DataFrame(rows, schema=REGULATORY_EVENTS_SCHEMA)


def _t13_audit_module() -> tuple[Any, Any, Any]:
    from scripts.audit_regulatory_classifier import (
        audit_classified_ledger,
        evaluate_hand_labeled_csv,
        export_stratified_validation_sample,
    )

    return (
        audit_classified_ledger,
        evaluate_hand_labeled_csv,
        export_stratified_validation_sample,
    )


def _t13_main() -> Any:
    from scripts.audit_regulatory_classifier import main

    return main


def _t13_large_cands() -> list[RawHeadlineCandidate]:
    """Fix Round 1 (F2/F5): 300 candidates, 50 per stratum.

    One headline template per stratum (each template's classification is
    already pinned by the Step 1 determinism test); distinct ticker
    prefixes keep every raw headline distinct. 50 per stratum is
    deliberately above the 40-per-stratum draw, so the seeded
    ``frame.sample`` branch actually executes.
    """
    templates = [
        ("C", "Quyết định đưa cổ phiếu vào diện kiểm soát"),
        ("T", "Quyết định đưa cổ phiếu vào diện hạn chế giao dịch"),
        ("S", "Quyết định đình chỉ giao dịch cổ phiếu"),
        ("D", "Quyết định hủy niêm yết bắt buộc cổ phiếu"),
        ("R", "Đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch"),
        (
            "N",
            "Đại hội đồng cổ đông thông qua kế hoạch kiểm soát chi phí năm 2024",
        ),
    ]
    cands: list[RawHeadlineCandidate] = []
    for prefix, template in templates:
        for i in range(50):
            ticker = f"{prefix}{i:02d}"
            cands.append(
                _t13_cand(f"{ticker}: {template}", issuer_id=ticker, ticker=ticker)
            )
    return cands


def test_audit_classified_ledger_counts_stages_by_type_and_year() -> None:
    """T1.3 Step 1: stage counts by event_type and year come from the ledger."""
    audit_classified_ledger, _, _ = _t13_audit_module()
    rows = [
        _t13_ledger_row(event_date=date(2024, 3, 1)),
        _t13_ledger_row(
            event_date=date(2024, 5, 1),
            raw_headline="ABC: Thông báo về việc hạn chế giao dịch",
        ),
        _t13_ledger_row(
            event_date=date(2024, 6, 1),
            event_stage="CONTINUATION",
            raw_headline="ABC: Duy trì diện hạn chế giao dịch",
        ),
        _t13_ledger_row(
            event_date=date(2023, 2, 1),
            event_type="CONTROL",
            event_stage="ESCALATION",
            raw_headline="ABC: Quyết định đưa cổ phiếu vào diện kiểm soát",
        ),
        _t13_ledger_row(
            event_date=date(2023, 1, 1),
            event_type="CONTROL",
            raw_headline="ABC: Quyết định đưa cổ phiếu vào diện bị kiểm soát",
        ),
    ]
    report = audit_classified_ledger([], _t13_ledger(rows))
    assert report["total_ledger_rows"] == 5
    assert report["total_candidates"] == 0
    assert report["stage_counts_by_type_and_year"] == {
        "FIRST_ENTRY": {
            "TRADING_RESTRICTION": {"2024": 2},
            "CONTROL": {"2023": 1},
        },
        "CONTINUATION": {"TRADING_RESTRICTION": {"2024": 1}},
        "ESCALATION": {"CONTROL": {"2023": 1}},
    }
    assert report["removal_in_first_entry"] == 0
    assert report["pure_duy_tri_in_first_entry"] == 0
    assert report["ceo_personal_ban_in_first_entry"] == 0
    assert report["unmatched_keyword_headlines"] == 0


def test_audit_classified_ledger_catches_leftover_removal_in_first_entry() -> None:
    """T1.3 Step 1: a FIRST_ENTRY row whose headline is a pure removal is flagged."""
    audit_classified_ledger, _, _ = _t13_audit_module()
    rows = [
        _t13_ledger_row(
            raw_headline="ABC: Đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch",
        ),
        # Composite ECI headline: mentions "ra khỏi" but also announces an
        # entry verb ("đưa vào"), so it is a genuine entry, not a leftover.
        _t13_ledger_row(
            event_date=date(2024, 4, 1),
            raw_headline=(
                "ECI: Đưa ra khỏi diện bị cảnh báo và Quyết định đưa vào "
                "diện bị hạn chế giao dịch"
            ),
        ),
    ]
    report = audit_classified_ledger([], _t13_ledger(rows))
    assert report["removal_in_first_entry"] == 1
    assert len(report["removal_in_first_entry_examples"]) == 1
    assert (
        "ra khỏi diện bị hạn chế giao dịch"
        in report["removal_in_first_entry_examples"][0]["raw_headline"]
    )


def test_audit_classified_ledger_catches_pure_duy_tri_in_first_entry() -> None:
    """T1.3 Step 1: a FIRST_ENTRY row whose headline is pure duy trì is flagged."""
    audit_classified_ledger, _, _ = _t13_audit_module()
    rows = [
        _t13_ledger_row(raw_headline="ABC: Duy trì diện hạn chế giao dịch"),
        # Composite CVN headline: "duy trì" plus a real entry verb, so it is
        # a genuine entry, not a leftover continuation.
        _t13_ledger_row(
            event_date=date(2024, 4, 1),
            raw_headline=(
                "CVN: Quyết định chuyển cổ phiếu từ diện kiểm soát sang diện "
                "hạn chế giao dịch và duy trì diện cảnh báo"
            ),
        ),
    ]
    report = audit_classified_ledger([], _t13_ledger(rows))
    assert report["pure_duy_tri_in_first_entry"] == 1
    assert len(report["pure_duy_tri_in_first_entry_examples"]) == 1
    assert (
        "Duy trì diện hạn chế giao dịch"
        in report["pure_duy_tri_in_first_entry_examples"][0]["raw_headline"]
    )


def test_audit_classified_ledger_catches_ceo_personal_ban_in_first_entry() -> None:
    """T1.3 Step 1: a FIRST_ENTRY row that is a CEO personal ban is flagged."""
    audit_classified_ledger, _, _ = _t13_audit_module()
    pbc_headline = (
        "Tổng giám đốc Pharbaco (PBC) bị phạt và đình chỉ giao dịch chứng khoán "
        "do không báo cáo dự kiến giao dịch"
    )
    # The classifier itself must exclude this headline (pins the script's
    # mirrored CEO-ban pattern against the real exclusion).
    assert (
        classify_regulatory_headline(pbc_headline, event_date=date(2026, 8, 20)) is None
    )
    rows = [
        _t13_ledger_row(
            event_date=date(2026, 8, 20),
            event_type="SUSPENSION",
            raw_headline=pbc_headline,
        ),
    ]
    report = audit_classified_ledger([], _t13_ledger(rows))
    assert report["ceo_personal_ban_in_first_entry"] == 1
    assert len(report["ceo_personal_ban_in_first_entry_examples"]) == 1


def test_audit_classified_ledger_counts_silent_drop_recovery() -> None:
    """T1.3 Step 1: the five silent-drop recovery groups are counted."""
    audit_classified_ledger, _, _ = _t13_audit_module()
    cands = [
        _t13_cand(
            "ACS: Thông báo về việc hạn chế giao dịch", issuer_id="ACS", ticker="ACS"
        ),
        _t13_cand(
            "AAV: Quyết định đưa cổ phiếu vào diện bị kiểm soát",
            issuer_id="AAV",
            ticker="AAV",
        ),
        _t13_cand(
            "AAT: Chuyển cổ phiếu từ diện cảnh báo sang điện kiểm soát",
            issuer_id="AAT",
            ticker="AAT",
        ),
        _t13_cand(
            "dỡ bỏ diện hạn chế giao dịch đối với cổ phiếu ACM",
            issuer_id="ACM",
            ticker="ACM",
        ),
        _t13_cand(
            "đưa cổ phiếu ra khỏi diện bị kiểm soát", issuer_id="ABC", ticker="ABC"
        ),
    ]
    report = audit_classified_ledger(cands, _t13_ledger([]))
    assert report["silent_drop_recovery"] == {
        "upcom_tr_notification": 1,
        "dien_bi_kiem_soat": 1,
        "dien_typo_dien_kiem_soat": 1,
        "do_bo_resolution": 1,
        "ra_khoi_dien_bi_kiem_soat_resolution": 1,
    }


def test_audit_classified_ledger_reports_unmatched_keyword_headlines() -> None:
    """T1.3 Step 1: keyword headlines the classifier drops are reported by template."""
    audit_classified_ledger, _, _ = _t13_audit_module()
    cands = [
        _t13_cand(
            "ABC: Đại hội đồng cổ đông thông qua kế hoạch kiểm soát chi phí năm 2024"
        ),
        # Excluded by the "kiểm soát nội bộ" pattern: not an unmatched near-miss.
        _t13_cand("ABC: Báo cáo kiểm soát nội bộ năm 2024"),
        # Classified as an EVENT: not unmatched.
        _t13_cand("ABC: Quyết định đưa cổ phiếu vào diện kiểm soát"),
        # T1.1 Fix Round 2: the old fixture here ("Thông báo về việc bổ
        # sung lý do hạn chế giao dịch ...") now classifies as a TR
        # continuation (F1), so it can no longer serve as an unmatched
        # example. Replacement: a real still-unmatched headline from the
        # post-fix corpus — "duy trì trạng thái hạn chế giao dịch"
        # (a TR continuation whose "trạng thái" word the continuation
        # pattern does not accept; recorded as a deferred minor).
        # Lowercase ticker prefix (CafeF style) must still be stripped from
        # the template, or one template fragments per ticker.
        _t13_cand(
            "g20: Quyết định duy trì trạng thái hạn chế giao dịch",
            issuer_id="G20",
            ticker="G20",
        ),
    ]
    report = audit_classified_ledger(cands, _t13_ledger([]))
    assert report["unmatched_keyword_headlines"] == 2
    assert report["unmatched_keyword_by_keyword"] == {
        "kiểm soát": 1,
        "hạn chế giao dịch": 1,
    }
    assert len(report["unmatched_top_templates"]) == 2
    templates = {t["template"] for t in report["unmatched_top_templates"]}
    assert (
        "đại hội đồng cổ đông thông qua kế hoạch kiểm soát chi phí năm 2024"
        in templates
    )
    assert "quyết định duy trì trạng thái hạn chế giao dịch" in templates
    assert not any(
        t["template"].startswith("g20:") for t in report["unmatched_top_templates"]
    )


def test_export_stratified_validation_sample_stratifies_and_is_deterministic() -> None:
    """T1.3 Step 1: 40-per-stratum sample is stratified and seed-deterministic."""
    _, _, export_stratified_validation_sample = _t13_audit_module()
    cands = [
        _t13_cand("ABC: Quyết định đưa cổ phiếu vào diện kiểm soát"),
        _t13_cand(
            "AAV: Quyết định đưa cổ phiếu vào diện bị kiểm soát",
            issuer_id="AAV",
            ticker="AAV",
        ),
        _t13_cand("ABC: Thông báo về việc hạn chế giao dịch"),
        _t13_cand("ABC: Quyết định đưa cổ phiếu vào diện hạn chế giao dịch"),
        _t13_cand("Quyết định đình chỉ giao dịch cổ phiếu XYZ"),
        _t13_cand("Quyết định hủy niêm yết bắt buộc cổ phiếu ABC"),
        _t13_cand("ABC: Đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch"),
        _t13_cand(
            "ABC: Đại hội đồng cổ đông thông qua kế hoạch kiểm soát chi phí năm 2024"
        ),
    ]
    first = export_stratified_validation_sample(cands, n_samples=240, seed=42)
    second = export_stratified_validation_sample(cands, n_samples=240, seed=42)
    assert first.equals(second)
    assert first.height == 8
    assert first["row_id"].n_unique() == first.height
    assert set(first["stratum"].to_list()) == {
        "CONTROL",
        "TRADING_RESTRICTION",
        "SUSPENSION",
        "FORCED_DELISTING",
        "RESOLUTION",
        "UNMATCHED_KEYWORD_NEAR_MISS",
    }
    assert first.filter(pl.col("stratum") == "CONTROL").height == 2
    assert first.filter(pl.col("stratum") == "TRADING_RESTRICTION").height == 2
    assert first.filter(pl.col("stratum") == "UNMATCHED_KEYWORD_NEAR_MISS").height == 1
    # Prediction columns travel with the sample so the coordinator can
    # evaluate hand labels against them (the CLI writes a blinded CSV
    # without these columns for the annotators).
    assert {
        "predicted_kind",
        "predicted_event_type",
        "predicted_is_continuation",
    } <= set(first.columns)


def test_evaluate_hand_labeled_csv_computes_precision_recall_f1(tmp_path: Path) -> None:
    """T1.3 Step 1: per-event-type and FIRST_ENTRY P/R/F1 are exact."""
    _, evaluate_hand_labeled_csv, _ = _t13_audit_module()
    labeled = tmp_path / "labeled.csv"
    labeled.write_text(
        "row_id,ticker,event_date,raw_headline,predicted_kind,predicted_event_type,"
        "predicted_is_continuation,gold_kind,gold_event_type,gold_is_continuation,"
        "confidence\n"
        "r1,ABC,2024-03-01,x,EVENT,CONTROL,false,EVENT,CONTROL,false,HIGH\n"
        "r2,ABC,2024-03-02,x,EVENT,CONTROL,false,EVENT,CONTROL,false,HIGH\n"
        "r3,ABC,2024-03-03,x,EVENT,CONTROL,false,NONE,NONE,false,HIGH\n"
        "r4,ABC,2024-03-04,x,NONE,NONE,false,EVENT,CONTROL,false,HIGH\n"
        "r5,ABC,2024-03-05,x,EVENT,TRADING_RESTRICTION,true,EVENT,TRADING_RESTRICTION,true,HIGH\n"
        "r6,ABC,2024-03-06,x,RESOLUTION,TRADING_RESTRICTION,false,RESOLUTION,TRADING_RESTRICTION,false,HIGH\n",
        encoding="utf-8",
    )
    metrics = evaluate_hand_labeled_csv(labeled)
    assert metrics["total_rows"] == 6
    assert metrics["accuracy_exact"] == pytest.approx(4 / 6)
    control = metrics["per_event_type"]["CONTROL"]
    assert control["precision"] == pytest.approx(2 / 3)
    assert control["recall"] == pytest.approx(2 / 3)
    assert control["f1"] == pytest.approx(2 / 3)
    assert control["support_gold"] == 3
    assert control["support_pred"] == 3
    tr = metrics["per_event_type"]["TRADING_RESTRICTION"]
    assert tr["precision"] == pytest.approx(1.0)
    assert tr["recall"] == pytest.approx(1.0)
    assert tr["f1"] == pytest.approx(1.0)
    none_metrics = metrics["per_event_type"]["NONE"]
    assert none_metrics["precision"] == pytest.approx(0.0)
    assert none_metrics["recall"] == pytest.approx(0.0)
    assert none_metrics["f1"] == pytest.approx(0.0)
    first_entry = metrics["first_entry"]
    assert first_entry["precision"] == pytest.approx(2 / 3)
    assert first_entry["recall"] == pytest.approx(2 / 3)
    assert first_entry["f1"] == pytest.approx(2 / 3)
    assert first_entry["support_gold"] == 3
    assert first_entry["support_pred"] == 3


def test_evaluate_hand_labeled_csv_rejects_bad_input(tmp_path: Path) -> None:
    """T1.3 Step 1: missing gold columns or an empty file fails closed."""
    _, evaluate_hand_labeled_csv, _ = _t13_audit_module()
    missing_gold = tmp_path / "missing_gold.csv"
    missing_gold.write_text(
        "row_id,ticker,event_date,raw_headline,predicted_kind,predicted_event_type,"
        "predicted_is_continuation,gold_kind,gold_is_continuation,confidence\n"
        "r1,ABC,2024-03-01,x,EVENT,CONTROL,false,EVENT,false,HIGH\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractViolationError):
        evaluate_hand_labeled_csv(missing_gold)
    empty = tmp_path / "empty.csv"
    empty.write_text(
        "row_id,ticker,event_date,raw_headline,predicted_kind,predicted_event_type,"
        "predicted_is_continuation,gold_kind,gold_event_type,gold_is_continuation,"
        "confidence\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractViolationError):
        evaluate_hand_labeled_csv(empty)


# ---------------------------------------------------------------------------
# T1.3 Fix Round 1: VERIFIED_FIX_LIST F1–F5 (debate synthesis)
# Each test below was written BEFORE its production fix and watched FAIL
# (RED) — see task-T1.3-fix1-report.md for the per-fix RED evidence.
# ---------------------------------------------------------------------------


def test_main_fails_closed_on_empty_raw_dir(tmp_path: Path) -> None:
    """Fix Round 1 F1: an empty --raw-dir must fail closed, not print AUDIT PASSED."""
    main = _t13_main()
    raw_dir = tmp_path / "empty_raw"
    raw_dir.mkdir()
    out_dir = tmp_path / "out"
    with pytest.raises(ContractViolationError):
        main(["--raw-dir", str(raw_dir), "--output-dir", str(out_dir)])
    assert not (out_dir / "audit_report.json").exists()


def test_main_fails_closed_on_raw_dir_without_archive_subdirs(tmp_path: Path) -> None:
    """Fix Round 1 F1 guard: unrelated files only (no vietcap_iq/cafef_events) fails too."""
    main = _t13_main()
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "notes.txt").write_text("not an archive\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    with pytest.raises(ContractViolationError):
        main(["--raw-dir", str(raw_dir), "--output-dir", str(out_dir)])
    assert not (out_dir / "audit_report.json").exists()


def test_export_stratified_validation_sample_exercises_seeded_path() -> None:
    """Fix Round 1 F2: >40 candidates in one stratum must hit the seeded sample branch."""
    _, _, export_stratified_validation_sample = _t13_audit_module()
    cands = _t13_large_cands()
    first = export_stratified_validation_sample(cands, n_samples=240, seed=42)
    second = export_stratified_validation_sample(cands, n_samples=240, seed=42)
    third = export_stratified_validation_sample(cands, n_samples=240, seed=7)
    assert first.height == 240
    assert first.equals(second)
    assert not first.equals(third)
    assert first.filter(pl.col("stratum") == "CONTROL").height == 40
    assert first.filter(pl.col("stratum") == "TRADING_RESTRICTION").height == 40
    assert first.filter(pl.col("stratum") == "SUSPENSION").height == 40
    assert first.filter(pl.col("stratum") == "FORCED_DELISTING").height == 40
    assert first.filter(pl.col("stratum") == "RESOLUTION").height == 40
    assert first.filter(pl.col("stratum") == "UNMATCHED_KEYWORD_NEAR_MISS").height == 40


def test_audit_classified_ledger_rejects_unknown_event_stage() -> None:
    """Fix Round 1 F3: a typo'd event_stage must fail closed, not be counted."""
    audit_classified_ledger, _, _ = _t13_audit_module()
    rows = [_t13_ledger_row(event_stage="FIRST_ENTYR")]
    with pytest.raises(ContractViolationError):
        audit_classified_ledger([], _t13_ledger(rows))


def test_evaluate_hand_labeled_csv_rejects_duplicate_row_id(tmp_path: Path) -> None:
    """Fix Round 1 F4a: the same row_id twice must fail closed, not double-count."""
    _, evaluate_hand_labeled_csv, _ = _t13_audit_module()
    labeled = tmp_path / "dup.csv"
    labeled.write_text(
        "row_id,ticker,event_date,raw_headline,predicted_kind,predicted_event_type,"
        "predicted_is_continuation,gold_kind,gold_event_type,gold_is_continuation,"
        "confidence\n"
        "r1,ABC,2024-03-01,x,EVENT,CONTROL,false,EVENT,CONTROL,false,HIGH\n"
        "r1,ABC,2024-03-02,x,EVENT,CONTROL,false,EVENT,CONTROL,false,HIGH\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractViolationError):
        evaluate_hand_labeled_csv(labeled)


def test_evaluate_hand_labeled_csv_rejects_unknown_kind(tmp_path: Path) -> None:
    """Fix Round 1 F4b: an out-of-vocabulary gold kind must fail closed."""
    _, evaluate_hand_labeled_csv, _ = _t13_audit_module()
    labeled = tmp_path / "bad_kind.csv"
    labeled.write_text(
        "row_id,ticker,event_date,raw_headline,predicted_kind,predicted_event_type,"
        "predicted_is_continuation,gold_kind,gold_event_type,gold_is_continuation,"
        "confidence\n"
        "r1,ABC,2024-03-01,x,EVENT,CONTROL,false,BOGUS,CONTROL,false,HIGH\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractViolationError):
        evaluate_hand_labeled_csv(labeled)


def test_evaluate_hand_labeled_csv_rejects_none_mismatch(tmp_path: Path) -> None:
    """Fix Round 1 F4c: NONE kind and NONE event_type must agree."""
    _, evaluate_hand_labeled_csv, _ = _t13_audit_module()
    labeled = tmp_path / "none_mismatch.csv"
    labeled.write_text(
        "row_id,ticker,event_date,raw_headline,predicted_kind,predicted_event_type,"
        "predicted_is_continuation,gold_kind,gold_event_type,gold_is_continuation,"
        "confidence\n"
        "r1,ABC,2024-03-01,x,EVENT,NONE,false,EVENT,CONTROL,false,HIGH\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractViolationError):
        evaluate_hand_labeled_csv(labeled)


def test_evaluate_hand_labeled_csv_rejects_non_high_low_confidence(
    tmp_path: Path,
) -> None:
    """Fix Round 1 F4d: a confidence other than HIGH/LOW must fail closed."""
    _, evaluate_hand_labeled_csv, _ = _t13_audit_module()
    labeled = tmp_path / "medium.csv"
    labeled.write_text(
        "row_id,ticker,event_date,raw_headline,predicted_kind,predicted_event_type,"
        "predicted_is_continuation,gold_kind,gold_event_type,gold_is_continuation,"
        "confidence\n"
        "r1,ABC,2024-03-01,x,EVENT,CONTROL,false,EVENT,CONTROL,false,MEDIUM\n",
        encoding="utf-8",
    )
    with pytest.raises(ContractViolationError):
        evaluate_hand_labeled_csv(labeled)


def test_export_stratified_validation_sample_rejects_indivisible_n_samples() -> None:
    """Fix Round 1 F5: n_samples not divisible by 6 must fail closed, not drop rows."""
    _, _, export_stratified_validation_sample = _t13_audit_module()
    cands = _t13_large_cands()
    with pytest.raises(ContractViolationError):
        export_stratified_validation_sample(cands, n_samples=241, seed=42)
    guard = export_stratified_validation_sample(cands, n_samples=240, seed=42)
    assert guard.height == 240


# ---------------------------------------------------------------------------
# T4.5: Dual-Agent Annotation + Cohen's κ for T1.4 (Gilardi et al. 2023 PNAS)
# Each test below was written BEFORE its production code and watched FAIL
# (RED) — see task-T4.5-report.md for the per-test RED evidence.
# ---------------------------------------------------------------------------

_T45_HEADLINES: dict[str, str] = {
    "ANNOT-001": "Quyết định đưa cổ phiếu vào diện kiểm soát",
    "ANNOT-002": "Quyết định đưa cổ phiếu vào diện hạn chế giao dịch",
    "ANNOT-003": "Thông báo về việc đưa cổ phiếu vào diện kiểm soát",
    "ANNOT-004": "Quyết định đình chỉ giao dịch cổ phiếu",
    "ANNOT-005": "Quyết định đưa cổ phiếu ra khỏi diện bị kiểm soát",
    "ANNOT-006": "Quyết định đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch",
    "ANNOT-007": "Thông báo về việc duy trì diện cảnh báo đối với cổ phiếu",
    "ANNOT-008": "Quyết định hủy niêm yết bắt buộc cổ phiếu",
    "ANNOT-009": "Quyết định chuyển cổ phiếu sang diện bị kiểm soát",
    "ANNOT-010": "Báo cáo biện pháp khắc phục tình trạng chứng khoán bị kiểm soát",
}

_T45_ANNOTATOR_SCHEMA = pl.Schema(
    {
        "row_id": pl.String,
        "ticker": pl.String,
        "event_date": pl.Date,
        "raw_headline": pl.String,
        "gold_kind": pl.String,
        "gold_event_type": pl.String,
        "gold_is_continuation": pl.Boolean,
        "confidence": pl.String,
    }
)


def _t45_annotator_frame(
    labels: list[tuple[str, str, str, bool, str]],
) -> pl.DataFrame:
    """Build one annotator's labeled frame from (row_id, kind, event_type,
    is_continuation, confidence) tuples (prompt 06 columns)."""
    rows = [
        {
            "row_id": row_id,
            "ticker": "ABC",
            "event_date": date(2024, 4, 1),
            "raw_headline": _T45_HEADLINES[row_id],
            "gold_kind": kind,
            "gold_event_type": event_type,
            "gold_is_continuation": is_continuation,
            "confidence": confidence,
        }
        for row_id, kind, event_type, is_continuation, confidence in labels
    ]
    return pl.DataFrame(rows, schema=_T45_ANNOTATOR_SCHEMA)


def _t45_agreement_module() -> tuple[Any, Any]:
    from scripts.audit_regulatory_classifier import (
        compute_inter_annotator_agreement,
        export_blinded_annotator_frame,
    )

    return compute_inter_annotator_agreement, export_blinded_annotator_frame


def test_dual_annotator_cohen_kappa_and_disagreement_filter(tmp_path: Path) -> None:
    """T4.5 Step 1: κ matches sklearn to 1e-9; filter keeps exactly A≠B + LOW rows.

    10-row hand-built fixture. Kind agreement 8/10, type agreement 7/10,
    exact (kind, event_type, is_continuation) agreement 7/10. Disagreements:
    ANNOT-003 (kind+type+continuation), ANNOT-006 (kind+type, B LOW),
    ANNOT-009 (type only), ANNOT-010 (labels agree, B LOW — LOW-only row).
    """
    compute_inter_annotator_agreement, export_blinded_annotator_frame = (
        _t45_agreement_module()
    )
    labels_a = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
        ("ANNOT-003", "EVENT", "CONTROL", True, "HIGH"),
        ("ANNOT-004", "EVENT", "SUSPENSION", False, "HIGH"),
        ("ANNOT-005", "RESOLUTION", "CONTROL", False, "HIGH"),
        ("ANNOT-006", "RESOLUTION", "TRADING_RESTRICTION", False, "HIGH"),
        ("ANNOT-007", "NONE", "NONE", False, "HIGH"),
        ("ANNOT-008", "EVENT", "FORCED_DELISTING", False, "HIGH"),
        ("ANNOT-009", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-010", "NONE", "NONE", False, "HIGH"),
    ]
    labels_b = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
        ("ANNOT-003", "RESOLUTION", "SUSPENSION", False, "HIGH"),
        ("ANNOT-004", "EVENT", "SUSPENSION", False, "HIGH"),
        ("ANNOT-005", "RESOLUTION", "CONTROL", False, "HIGH"),
        ("ANNOT-006", "EVENT", "CONTROL", False, "LOW"),
        ("ANNOT-007", "NONE", "NONE", False, "HIGH"),
        ("ANNOT-008", "EVENT", "FORCED_DELISTING", False, "HIGH"),
        ("ANNOT-009", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
        ("ANNOT-010", "NONE", "NONE", False, "LOW"),
    ]
    df_a = _t45_annotator_frame(labels_a)
    df_b = _t45_annotator_frame(labels_b)

    # (a) Cohen's κ matches sklearn to 1e-9 on both dimensions.
    cohen_kappa_score = importlib.import_module("sklearn.metrics").cohen_kappa_score

    kinds_a = [label[1] for label in labels_a]
    kinds_b = [label[1] for label in labels_b]
    types_a = [label[2] for label in labels_a]
    types_b = [label[2] for label in labels_b]
    output = tmp_path / "disagreements_for_human_review.csv"
    result = compute_inter_annotator_agreement(df_a, df_b, output_path=output)
    assert result["cohen_kappa_kind"] == pytest.approx(
        cohen_kappa_score(kinds_a, kinds_b), abs=1e-9
    )
    assert result["cohen_kappa_event_type"] == pytest.approx(
        cohen_kappa_score(types_a, types_b), abs=1e-9
    )
    assert result["total_rows"] == 10
    assert result["exact_agreement_rate"] == pytest.approx(7 / 10)
    assert result["disagreement_count"] == 4

    # (b) The disagreement CSV keeps exactly the A≠B rows + LOW-confidence rows.
    assert output.is_file()
    disagreements = pl.read_csv(output)
    assert disagreements.height == 4
    assert disagreements["row_id"].to_list() == [
        "ANNOT-003",
        "ANNOT-006",
        "ANNOT-009",
        "ANNOT-010",
    ]
    reasons = dict(
        zip(
            disagreements["row_id"].to_list(),
            disagreements["disagreement_reason"].to_list(),
            strict=True,
        )
    )
    assert "kind" in reasons["ANNOT-003"] and "event_type" in reasons["ANNOT-003"]
    assert "is_continuation" in reasons["ANNOT-003"]
    assert "kind" in reasons["ANNOT-006"] and "low_confidence_b" in reasons["ANNOT-006"]
    assert reasons["ANNOT-009"] == "event_type"
    assert reasons["ANNOT-010"] == "low_confidence_b"
    assert "predicted_kind" not in disagreements.columns
    assert "predicted_event_type" not in disagreements.columns

    # (c) The annotator export carries no classifier prediction columns (leak test).
    sample_with_predictions = pl.DataFrame(
        {
            "row_id": ["CONTROL-001"],
            "ticker": ["ABC"],
            "event_date": [date(2024, 4, 1)],
            "raw_headline": ["Quyết định đưa cổ phiếu vào diện kiểm soát"],
            "stratum": ["CONTROL"],
            "predicted_kind": ["EVENT"],
            "predicted_event_type": ["CONTROL"],
            "predicted_is_continuation": [False],
            "source_provider": ["vietcap_iq"],
        }
    )
    blinded = export_blinded_annotator_frame(sample_with_predictions)
    assert blinded.columns == ["row_id", "ticker", "event_date", "raw_headline"]
    assert "predicted_kind" not in blinded.columns
    assert "predicted_event_type" not in blinded.columns


def test_compute_inter_annotator_agreement_rejects_bad_input() -> None:
    """T4.5: duplicate row_ids, mismatched row sets, empty frames, bad labels,
    headline mismatch, and leaked prediction columns all fail closed."""
    compute_inter_annotator_agreement, _ = _t45_agreement_module()
    base_a = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
    ]
    base_b = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
    ]
    df_a = _t45_annotator_frame(base_a)
    df_b = _t45_annotator_frame(base_b)

    duplicate_b = pl.concat([df_b, df_b.slice(0, 1)], how="vertical")
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(df_a, duplicate_b)
    missing_row_b = df_b.slice(0, 1)
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(df_a, missing_row_b)
    empty = df_a.clear()
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(empty, empty)
    bad_kind_b = _t45_annotator_frame(
        [
            ("ANNOT-001", "WARNING", "CONTROL", False, "HIGH"),
            ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
        ]
    )
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(df_a, bad_kind_b)
    none_mismatch_b = _t45_annotator_frame(
        [
            ("ANNOT-001", "EVENT", "NONE", False, "HIGH"),
            ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
        ]
    )
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(df_a, none_mismatch_b)
    medium_conf_b = _t45_annotator_frame(
        [
            ("ANNOT-001", "EVENT", "CONTROL", False, "MEDIUM"),
            ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
        ]
    )
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(df_a, medium_conf_b)
    headline_mismatch_b = _t45_annotator_frame(base_b).with_columns(
        pl.when(pl.col("row_id") == "ANNOT-001")
        .then(pl.lit("Tiêu đề khác"))
        .otherwise(pl.col("raw_headline"))
        .alias("raw_headline")
    )
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(df_a, headline_mismatch_b)
    leaked_a = df_a.with_columns(
        pl.lit("EVENT").alias("predicted_kind"),
        pl.lit("CONTROL").alias("predicted_event_type"),
    )
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(leaked_a, df_b)


def test_cohen_kappa_single_category_perfect_agreement_is_one(
    tmp_path: Path,
) -> None:
    """T4.5: degenerate single-category perfect agreement defines κ = 1.0.

    sklearn returns nan here (expected agreement is 1, so κ is 0/0 — verified
    live in this turn); the implementation defines 1.0 for perfect agreement
    instead of propagating nan into the T1.4 report.
    """
    compute_inter_annotator_agreement, _ = _t45_agreement_module()
    labels = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-003", "EVENT", "CONTROL", False, "HIGH"),
    ]
    output = tmp_path / "disagreements_for_human_review.csv"
    result = compute_inter_annotator_agreement(
        _t45_annotator_frame(labels),
        _t45_annotator_frame(labels),
        output_path=output,
    )
    assert result["cohen_kappa_kind"] == pytest.approx(1.0)
    assert result["cohen_kappa_event_type"] == pytest.approx(1.0)
    assert result["exact_agreement_rate"] == pytest.approx(1.0)
    assert result["disagreement_count"] == 0
    assert pl.read_csv(output).height == 0


# ---------------------------------------------------------------------------
# T4.5 Fix Loop Round 1: F1–F5 (debate task-T4.5-debate.md).
# Each test below was written BEFORE its production fix and watched FAIL
# (RED) — see task-T4.5-fix1-report.md for the per-fix RED evidence.
# ---------------------------------------------------------------------------

_T45_ANNOTATOR_STRING_DATE_SCHEMA = pl.Schema(
    {
        "row_id": pl.String,
        "ticker": pl.String,
        "event_date": pl.String,
        "raw_headline": pl.String,
        "gold_kind": pl.String,
        "gold_event_type": pl.String,
        "gold_is_continuation": pl.Boolean,
        "confidence": pl.String,
    }
)


def _t45_annotator_frame_str_dates(
    labels: list[tuple[str, str, str, bool, str]],
    *,
    event_date: str = "2024-04-01",
) -> pl.DataFrame:
    """Same as _t45_annotator_frame but with event_date as pl.String.

    Used by the F2 RED tests: annotator frames carrying string dates must
    fail closed up front (ContractViolationError) instead of reaching the
    CSV build (raw Polars ComputeError) or passing silently.
    """
    rows = [
        {
            "row_id": row_id,
            "ticker": "ABC",
            "event_date": event_date,
            "raw_headline": _T45_HEADLINES[row_id],
            "gold_kind": kind,
            "gold_event_type": event_type,
            "gold_is_continuation": is_continuation,
            "confidence": confidence,
        }
        for row_id, kind, event_type, is_continuation, confidence in labels
    ]
    return pl.DataFrame(rows, schema=_T45_ANNOTATOR_STRING_DATE_SCHEMA)


def test_fix1_continuation_only_disagreement_is_exported(tmp_path: Path) -> None:
    """F1 (R8 brief correction): a kind+type agreement with an
    is_continuation mismatch is triaged for human review.

    ANNOT-001 agrees on kind+type but A says FIRST_ENTRY (False) while B
    says CONTINUATION (True), both HIGH — it must be exported with
    disagreement_reason containing is_continuation and counted. ANNOT-002
    agrees on all three, both HIGH — it must NOT be exported (guard).
    """
    compute_inter_annotator_agreement, _ = _t45_agreement_module()
    labels_a = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "CONTROL", False, "HIGH"),
    ]
    labels_b = [
        ("ANNOT-001", "EVENT", "CONTROL", True, "HIGH"),
        ("ANNOT-002", "EVENT", "CONTROL", False, "HIGH"),
    ]
    output = tmp_path / "disagreements_for_human_review.csv"
    result = compute_inter_annotator_agreement(
        _t45_annotator_frame(labels_a),
        _t45_annotator_frame(labels_b),
        output_path=output,
    )
    assert result["total_rows"] == 2
    assert result["exact_agreement_rate"] == pytest.approx(1 / 2)
    assert result["disagreement_count"] == 1
    disagreements = pl.read_csv(output)
    assert disagreements.height == 1
    assert disagreements["row_id"].to_list() == ["ANNOT-001"]
    assert disagreements["disagreement_reason"].to_list() == ["is_continuation"]


def test_fix2_string_event_dates_fail_closed() -> None:
    """F2: string event_date dtypes raise ContractViolationError up front.

    (a) string dates + kind disagreement — currently raw Polars
    ComputeError at CSV build, not the module's ContractViolationError;
    (b) string dates + agreeing labels — currently silent success;
    (c) mixed Date/string frames — currently silent, A's value wins;
    (d) garbage string "not-a-date" + disagreement — currently
    ComputeError. Guards: pl.Date frames behave exactly as before
    (covered by the 41-test suite).
    """
    compute_inter_annotator_agreement, _ = _t45_agreement_module()
    disagree_a = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
    ]
    disagree_b = [
        ("ANNOT-001", "RESOLUTION", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
    ]
    agree_a = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
    ]
    agree_b = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
    ]
    # (a) string dates + kind disagreement.
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(
            _t45_annotator_frame_str_dates(disagree_a),
            _t45_annotator_frame_str_dates(disagree_b),
        )
    # (b) string dates + agreeing labels.
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(
            _t45_annotator_frame_str_dates(agree_a),
            _t45_annotator_frame_str_dates(agree_b),
        )
    # (c) mixed Date/string frames.
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(
            _t45_annotator_frame(agree_a),
            _t45_annotator_frame_str_dates(agree_b),
        )
    # (d) garbage string dates + disagreement.
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(
            _t45_annotator_frame_str_dates(disagree_a, event_date="not-a-date"),
            _t45_annotator_frame_str_dates(disagree_b, event_date="not-a-date"),
        )


def test_fix3_any_non_annotator_column_raises() -> None:
    """F3: the leak check is a whitelist — ANY non-annotator column raises.

    A frame carrying predicted_is_continuation / predicted_probability (no
    predicted_kind / predicted_event_type) currently passes silently.
    Guards: the existing leak test (predicted_kind/event_type) still
    raises; a clean 8-column frame still passes (covered by the suite).
    """
    compute_inter_annotator_agreement, _ = _t45_agreement_module()
    labels_a = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
    ]
    labels_b = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
    ]
    df_a = _t45_annotator_frame(labels_a).with_columns(
        pl.lit(False).alias("predicted_is_continuation"),
        pl.lit(0.9).alias("predicted_probability"),
    )
    df_b = _t45_annotator_frame(labels_b)
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(df_a, df_b)


def test_fix4_resolution_or_none_with_continuation_raises(
    tmp_path: Path,
) -> None:
    """F4: rubric rule RESOLUTION/NONE → is_continuation must be False.

    Both annotators submitting RESOLUTION/CONTROL with
    is_continuation=True currently passes and counts as agreement.
    Guards: RESOLUTION/CONTROL with is_continuation=False still passes;
    NONE/NONE with is_continuation=False still passes.
    """
    compute_inter_annotator_agreement, _ = _t45_agreement_module()
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(
            _t45_annotator_frame(
                [("ANNOT-001", "RESOLUTION", "CONTROL", True, "HIGH")]
            ),
            _t45_annotator_frame(
                [("ANNOT-001", "RESOLUTION", "CONTROL", True, "HIGH")]
            ),
        )
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(
            _t45_annotator_frame([("ANNOT-001", "NONE", "NONE", True, "HIGH")]),
            _t45_annotator_frame([("ANNOT-001", "NONE", "NONE", True, "HIGH")]),
        )
    # Guards: the same kinds with is_continuation=False still pass.
    compute_inter_annotator_agreement(
        _t45_annotator_frame([("ANNOT-001", "RESOLUTION", "CONTROL", False, "HIGH")]),
        _t45_annotator_frame([("ANNOT-001", "RESOLUTION", "CONTROL", False, "HIGH")]),
        output_path=tmp_path / "resolution.csv",
    )
    compute_inter_annotator_agreement(
        _t45_annotator_frame([("ANNOT-001", "NONE", "NONE", False, "HIGH")]),
        _t45_annotator_frame([("ANNOT-001", "NONE", "NONE", False, "HIGH")]),
        output_path=tmp_path / "none.csv",
    )


def test_fix5_existing_disagreement_csv_is_not_silently_overwritten(
    tmp_path: Path,
) -> None:
    """F5: refuse to silently overwrite an existing disagreement CSV.

    A pre-existing target file + call without overwrite currently gets
    overwritten silently. After the fix it raises ContractViolationError
    and the pre-existing content is byte-identical afterwards.
    Guards: overwrite=True writes normally; a non-existing target writes
    normally.
    """
    compute_inter_annotator_agreement, _ = _t45_agreement_module()
    labels = [
        ("ANNOT-001", "EVENT", "CONTROL", False, "HIGH"),
        ("ANNOT-002", "EVENT", "TRADING_RESTRICTION", False, "HIGH"),
    ]
    df_a = _t45_annotator_frame(labels)
    df_b = _t45_annotator_frame(labels)
    target = tmp_path / "disagreements_for_human_review.csv"
    target.write_bytes(b"PRE-EXISTING HUMAN ADJUDICATION\n")
    with pytest.raises(ContractViolationError):
        compute_inter_annotator_agreement(df_a, df_b, output_path=target)
    assert target.read_bytes() == b"PRE-EXISTING HUMAN ADJUDICATION\n"
    # Guard: overwrite=True writes normally.
    result = compute_inter_annotator_agreement(
        df_a, df_b, output_path=target, overwrite=True
    )
    assert result["disagreement_count"] == 0
    assert target.read_text().startswith("row_id,")
    # Guard: a non-existing target writes normally.
    fresh = tmp_path / "fresh.csv"
    result = compute_inter_annotator_agreement(df_a, df_b, output_path=fresh)
    assert result["disagreement_count"] == 0
    assert fresh.is_file()


# ---------------------------------------------------------------------------
# T1.1 Fix Loop Round 2: missed templates found by the T1.3 audit (report §6)
# Each test below was written BEFORE its production fix and watched FAIL
# (RED) — see task-T1.1-fix2-report.md for the per-fix RED evidence.
# Step-0 re-derived counts (full unmatched set, audit script's own
# functions): F1 208, F2 41 (+1 VTJ), F3 11, F4 3, F6A 6 TR + 19 CONTROL,
# F6B 14, F7 10 (coordinator-discovered bare "ra khỏi" CONTROL resolution).
# ---------------------------------------------------------------------------


def test_fix2_f1_bo_sung_thay_doi_ly_do_is_tr_continuation() -> None:
    """Fix Round 2 F1: "bổ sung/thay đổi lý do hạn chế giao dịch" (208) is a
    TR restatement — EVENT/TRADING_RESTRICTION is_continuation=True.

    Evidence: 195/208 have a prior TR mention (142 with an open TR
    interval at the headline date); the phrase itself presupposes an
    existing restriction. The 13 with no earlier mention at all become
    orphan CONTINUATIONs (left-censored, per T1.2 design) — deferred minor.
    """
    for headline in (
        "Thông báo về việc bổ sung lý do hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "Thông báo về việc thay đổi lý do hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "bổ sung lý do hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "thay đổi lý do hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "Thông báo bổ sung lý do hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "Thông báo v/v bổ sung lý do hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "ATA: Thông báo về việc bổ sung lý do hạn chế giao dịch trên hệ thống giao dịch Upcom",
        # Diacritic typo variant (exchange misspelling "lí" for "lý", ×2
        # in the post-fix audit top templates): the same restatement.
        "Thông báo về việc bổ sung lí do hạn chế giao dịch trên hệ thống giao dịch Upcom",
        # "bị" variant (×3 in the post-fix audit top templates): the same
        # restatement — "lý do bị hạn chế giao dịch".
        "Thông báo về việc bổ sung lý do bị hạn chế giao dịch trên hệ thống giao dịch Upcom",
    ):
        _t11_assert_event(headline, "TRADING_RESTRICTION", is_continuation=True)
    # Guard: a plain TR notification entry stays a fresh onset.
    _t11_assert_event(
        "Thông báo về việc hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )


def test_fix2_f2_bare_control_continuation_with_dot_date() -> None:
    """Fix Round 2 F2a: bare CONTROL continuations "kiểm soát từ <dot-date>"
    (42: 41 Step-0 + VTJ) are EVENT/CONTROL is_continuation=True."""
    for headline in (
        "duy trì kiểm soát từ 13.5.2026",
        "bị kiểm soát từ 13.5.2026",
        "bị kiểm soát, duy trì cảnh báo từ 19.8.2026",
        "kiểm soát từ 10.7.2026",
        "kiểm soát, duy trì cảnh báo từ 24.9.2026",
        "duy trì cảnh báo, kiểm soát từ 9.4.2024",
        "cổ phiếu bị kiểm soát từ 13.5.2026",
        "hạn chế gd, duy trì kiểm soát từ 30.10.2025",
    ):
        _t11_assert_event(headline, "CONTROL", is_continuation=True)
    # Guards: "hết kiểm soát" stays RESOLUTION; board appointments stay None.
    # Round 3 REVERSAL: the bare "vào diện kiểm soát" form is now a CONTROL
    # entry (Clark's T1.4 gold: SPI-022 "SPI: Cổ phiếu vào diện kiểm soát
    # từ 8.4.2024" is EVENT/CONTROL) — the Round 2 deferral (onset
    # captured same-day by the decision headline) no longer holds.
    _t11_assert_resolution("hết kiểm soát từ 14.9.2026", "CONTROL")
    _t11_assert_resolution("Duy trì cảnh báo, hết kiểm soát từ 6.4.2026", "CONTROL")
    assert (
        _t11_classify(
            "Bổ nhiệm ông Nguyễn Văn A giữ chức vụ Trưởng Ban kiểm soát từ 13.5.2026"
        )
        is None
    )
    _t11_assert_event(
        "Cổ phiếu vào diện kiểm soát từ 8.4.2024", "CONTROL", is_continuation=False
    )


def test_fix2_f2b_bare_duy_tri_kiem_soat_without_dien() -> None:
    """Fix Round 2 F2b: bare "duy trì kiểm soát" (no diện, no date tail) is a
    CONTROL continuation — the _CONTROL_RE continuation form must not
    require (diện|điện). ~17 newly classified; remediation commentary
    stays excluded and TR-entry composites still win."""
    for headline in (
        "Quyết định duy trì kiểm soát và Thông báo về tình trạng chứng khoán",
        "Duy trì kiểm soát cổ phiếu AMV",
        "Duy trì kiểm soát đối với cổ phiếu API",
        "Quyết định duy trì kiểm soát",
        "Thông báo về việc duy trì cảnh báo và duy trì kiểm soát",
        "Quyết định duy trì cảnh báo, duy trì kiểm soát và Thông báo trạng thái chứng khoán",
    ):
        _t11_assert_event(headline, "CONTROL", is_continuation=True)
    # Guards: remediation commentary stays excluded; a TR-entry composite
    # still returns the TR entry, not the CONTROL continuation.
    assert (
        _t11_classify(
            "Công văn lộ trình khắc phục tình trạng chứng khoán bị duy trì kiểm soát"
        )
        is None
    )
    _t11_assert_event(
        "CVN: Quyết định chuyển sang diện bị hạn chế giao dịch, duy trì kiểm soát "
        "và Thông báo tình trạng chứng khoán",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )


def test_fix2_f3_control_to_warning_with_bi_is_resolution() -> None:
    """Fix Round 2 F3: CONTROL→WARNING transfer with "bị" (11) is
    RESOLUTION/CONTROL — the transfer alternative must allow (bị )? before
    "cảnh báo". The TR transfer pattern is untouched (no evidence)."""
    _t11_assert_resolution(
        "chuyển cổ phiếu VHL từ diện kiểm soát sang diện bị cảnh báo", "CONTROL"
    )
    _t11_assert_resolution(
        "chuyển cổ phiếu từ diện bị kiểm soát sang diện bị cảnh báo", "CONTROL"
    )
    # Guard: a TR removal that merely mentions the warning transfer stays
    # RESOLUTION/TRADING_RESTRICTION via the "ra khỏi" alternative.
    _t11_assert_resolution(
        "đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch và chuyển sang diện bị cảnh báo",
        "TRADING_RESTRICTION",
    )


def test_fix2_f4_abbreviated_tb_notification_is_tr_entry() -> None:
    """Fix Round 2 F4: abbreviated "TB về việc hạn chế giao dịch" (3: DCH /
    DLD / DUS, 2021-07-26) is a TR entry. The "tb" is word-bound so it
    cannot match inside another word."""
    for headline in (
        "DCH: TB về việc hạn chế giao dịch trên hệ thống UpCom",
        "DLD: TB về việc hạn chế giao dịch trên hệ thống UpCom",
        "DUS: TB về việc hạn chế giao dịch trên hệ thống UpCom",
    ):
        _t11_assert_event(headline, "TRADING_RESTRICTION", is_continuation=False)
    # Guard: "tb" inside another word (CTB) must not fire the entry.
    assert _t11_classify("CTB về việc hạn chế giao dịch trên hệ thống UpCom") is None


def test_fix2_f5_nguy_co_roi_vao_kiem_soat_is_excluded() -> None:
    """Fix Round 2 F5: "nguy cơ rơi vào diện kiểm soát" (PNC 2018-02-07,
    the 1 false positive among 76 "nguy cơ" headlines) is excluded —
    a risk warning, not an onset. Genuine "rơi vào" entries still classify."""
    assert _t11_classify("PNC: Thông báo nguy cơ rơi vào diện kiểm soát") is None
    assert _t11_classify("Thông báo nguy cơ rơi vào diện bị kiểm soát") is None
    # Guards: a genuine "rơi vào" entry still classifies as CONTROL onset.
    _t11_assert_event(
        "Cổ phiếu rơi vào diện kiểm soát và duy trì diện cảnh báo",
        "CONTROL",
        is_continuation=False,
    )


def test_fix2_f6a_dual_listing_warning_plus_tr_is_tr_continuation() -> None:
    """Fix Round 2 F6A-TR: "duy trì diện cảnh báo, hạn chế giao dịch" (6)
    is a TR continuation — the TR check runs before CONTROL, so the
    heavier state wins the single return."""
    _t11_assert_event(
        "Duy trì diện cảnh báo, hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=True,
    )
    _t11_assert_event(
        "Duy trì diện bị cảnh báo, hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=True,
    )
    # Guard: a suspension entry verb in the same headline wins (ECI) —
    # and the row carries is_continuation=False because the suspension
    # is imposed by a NEW decision in the same headline: the "duy trì"
    # phrase attaches to TR, not to SUSPENSION.
    # T1.1 Fix Round 3 REVERSAL: the old expectation (True) encoded the
    # over-broad "duy trì anywhere" rule. Clark's T1.4 gold row ECI-040
    # ("duy trì cảnh báo, kiểm soát, hạn chế giao dịch, đình chỉ giao
    # dịch từ 12.10.2026" → SUSPENSION cont=False) has the same
    # structure — maintain lower states, enter suspension — and proves
    # the suspension is a new entry, not a continuation.
    _t11_assert_event(
        "Quyết định duy trì diện cảnh báo, hạn chế giao dịch; Quyết định đình chỉ giao dịch cổ phiếu",
        "SUSPENSION",
        is_continuation=False,
    )


def test_fix2_f6a_dual_listing_warning_plus_control_is_control_continuation() -> None:
    """Fix Round 2 F6A-CONTROL: "duy trì diện cảnh báo, kiểm soát" (19,
    diện optional) is a CONTROL continuation. Evidence: 5/7 of the
    diện-required subset have an open CONTROL interval at the headline
    date; the 2 VTJ headlines without one are orphan continuations
    (left-censored, per T1.2 design)."""
    for headline in (
        "Duy trì diện cảnh báo, kiểm soát",
        "Duy trì diện bị cảnh báo, kiểm soát",
        "Duy trì cảnh báo, kiểm soát",
        "Duy trì cảnh báo, kiểm soát đối với cổ phiếu DDG",
        "Quyết định duy trì cảnh báo, kiểm soát và Thông báo tình trạng chứng khoán",
    ):
        _t11_assert_event(headline, "CONTROL", is_continuation=True)
    # Guards: "kiểm soát nội bộ" stays excluded; the TR dual listing
    # still returns TR (TR check precedes CONTROL).
    assert _t11_classify("Duy trì cảnh báo, kiểm soát nội bộ") is None
    _t11_assert_event(
        "Duy trì diện cảnh báo, hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=True,
    )


def test_fix2_f6b_bare_restriction_statements_are_tr_continuation() -> None:
    """Fix Round 2 F6B: bare restriction status lines (14) are TR
    continuations — but only when headline-anchored, so remediation
    commentary and mid-headline mentions cannot match."""
    for headline in (
        "ALV: Hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "Hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "Bị hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "Hạn chế giao dịch trên HTGD Upcom",
        "AME: Chứng khoán bị hạn chế giao dịch",
        "Chứng khoán bị hạn chế giao dịch",
        "TNA: Bị hạn chế giao dịch",
        "Bị hạn chế giao dịch",
    ):
        _t11_assert_event(headline, "TRADING_RESTRICTION", is_continuation=True)
    # Guards: the same phrase with a "thông báo" prefix is a fresh entry,
    # not a continuation; remediation commentary stays excluded.
    _t11_assert_event(
        "Thông báo về việc hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    assert _t11_classify("Lộ trình khắc phục chứng khoán bị hạn chế giao dịch") is None


def test_fix2_f7_bare_ra_khoi_kiem_soat_is_control_resolution() -> None:
    """Fix Round 2 F7 (coordinator-discovered, probe 5): bare "ra khỏi
    (diện|điện) (bị )?kiểm soát" (10) is a RESOLUTION/CONTROL. The TR
    pattern has had this bare alternative since T1.1; CONTROL lacked it
    — a pattern asymmetry, not a new rule. The FID "ra khỏidiện" typo
    (missing space) is covered by \\s*."""
    for headline in (
        "Quyết định về việc ra khỏi diện bị kiểm soát",
        "Thông báo cổ phiếu ra khỏi diện kiểm soát do đã khắc phục chậm nộp BCTC kiểm toán",
        "Cổ phiếu PVC được ra khỏi diện bị kiểm soát từ 29/3",
        "Ra khỏi diện bị kiểm soát",
        "Quyết định duy trì diện bị cảnh báo, ra khỏidiện bị kiểm soát và Thông báo tính trạng chứng khoán",
        "Quyết định ra khỏi diện bị cảnh báo, ra khỏi diện bị kiểm soát",
        "Cổ phiếu ra khỏi diện kiểm soát, cảnh báo từ 15.12.2025",
    ):
        _t11_assert_resolution(headline, "CONTROL")
    # Guard: a composite that also enters a Port-1 state still returns
    # the entry (F2 Fix Round 1 rule).
    _t11_assert_event(
        "Đưa cổ phiếu ra khỏi diện bị kiểm soát và chuyển sang diện hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )


# ---------------------------------------------------------------------------
# T1.1 Fix Loop Round 3 (T1.4 gold): exclusions for remediation / petition /
# press-question false positives, continuation-attachment fix, dual-form
# false-negative coverage. Every test below was written FIRST and watched
# FAIL before any production change (TDD, prompts/05 Part B).
# ---------------------------------------------------------------------------


def test_fix3_remediation_resolution_nghi_quyet_khac_phuc_is_excluded() -> None:
    """Fix Round 3 (1): AUDIT-007 TOP — a board remediation-plan resolution
    ("Nghị quyết HĐQT khắc phục tình trạng ... kiểm toán từ chối cho ý kiến")
    is NOT an audit event. The "nghị quyết … khắc phục" family is excluded.

    Evidence: exactly 1 corpus match for the family (TOP itself); genuine
    audit-disclaimer headlines carry no "nghị quyết … khắc phục" phrase.
    """
    assert (
        _t11_classify(
            "TOP: Nghị quyết HĐQT khắc phục tình trạng Tổ chức Kiểm toán "
            "từ chối cho ý kiến trong Báo cáo tài chính"
        )
        is None
    )
    # Guard: a genuine audit-disclaimer headline still classifies (QBS,
    # gold EVENT/ADVERSE_OR_DISCLAIMER_AUDIT — news affirming the fact
    # that the auditor refused an opinion, per Clark's principle).
    _t11_assert_event(
        "Lỗ đã giảm nhưng kiểm toán từ chối đưa ra ý kiến, QBS sẽ bị huỷ "
        "niêm yết trên HoSE",
        "ADVERSE_OR_DISCLAIMER_AUDIT",
        is_continuation=False,
    )


def test_fix3_company_reply_phuc_dap_cong_van_is_excluded() -> None:
    """Fix Round 3 (1): FORCED_DELISTING-030 SJF — "Phúc đáp công văn về
    việc hủy niêm yết bắt buộc" is a company REPLY letter, not an exchange
    decision. Evidence: 10 corpus matches for "phúc đáp công văn", only
    SJF currently classified."""
    assert _t11_classify("SJF: Phúc đáp công văn về việc hủy niêm yết bắt buộc") is None
    # Guard: a genuine official letter still classifies (GMC, gold
    # EVENT/FORCED_DELISTING — "Công văn về việc hủy bỏ niêm yết bắt buộc").
    _t11_assert_event(
        "GMC: Công văn về việc hủy bỏ niêm yết bắt buộc",
        "FORCED_DELISTING",
        is_continuation=False,
    )


def test_fix3_petition_don_de_nghi_xem_xet_is_excluded() -> None:
    """Fix Round 3 (1): RESOLUTION-020 VGP — "Đơn đề nghị xem xét đưa cổ
    phiếu VGP ra khỏi diện bị đình chỉ giao dịch" is a company PETITION;
    no exchange decision exists yet. Evidence: exactly 1 corpus match for
    "đơn đề nghị xem xét" (VGP itself)."""
    assert (
        _t11_classify(
            "VGP: Đơn đề nghị xem xét đưa cổ phiếu VGP ra khỏi diện bị "
            "đình chỉ giao dịch"
        )
        is None
    )
    # Guard: a genuine suspension removal (same removal phrase, no
    # petition) still resolves.
    _t11_assert_resolution(
        "đưa cổ phiếu ra khỏi diện bị đình chỉ giao dịch", "SUSPENSION"
    )


def test_fix3_press_questions_are_excluded() -> None:
    """Fix Round 3 (1): press questions / post-decision commentary are
    NONE, not events — a question mark, "vì sao", "nói gì", "ra sao", or
    "sau quyết định" marks press, not a decision.

    Evidence (full corpus): trailing "?" newly excludes 7 headlines, all
    press (DNM, DRH, PVC, TIE, KPF, TCD, VMD); "vì sao" 4, "nói gì" 3,
    "ra sao" 1, "sau quyết định" 1 — every one press, zero genuine
    decisions among them.
    """
    for headline in (
        # DNM: news question about a forced delisting.
        'Ngành dược "lên đời", vì sao cổ phiếu DNM sẽ bị hủy niêm yết bắt buộc?',
        # DRH: "nói gì" interview question.
        "DRH nói gì trước thông tin cổ phiếu bị đình chỉ giao dịch?",
        # VMD: "ra sao" question about post-decision remediation.
        "Vimedimex khắc phục tình trạng chứng khoán bị đình chỉ giao dịch ra sao?",
        # AGM: post-decision commentary ("biến động lãnh đạo sau quyết định").
        "Angimex (AGM) biến động lãnh đạo sau quyết định đình chỉ giao dịch cổ phiếu",
        # Extra corpus press rows caught by the same family (probe E1).
        "Vì sao cổ phiếu PVC bị đưa vào diện kiểm soát?",
        "Cổ phiếu rơi vào diện kiểm soát, chủ thương hiệu Bút bi Bến Nghé nói gì?",
        "Vì sao cổ phiếu từng tăng 700% giờ bị đình chỉ giao dịch?",
        "Long Hậu (LHG) nói gì về quyết định của HoSE chuyển cổ phiếu sang "
        "diện kiểm soát từ ngày 6/10",
    ):
        assert _t11_classify(headline) is None, headline
    # Guards: genuine decision headlines (no question form) still classify.
    _t11_assert_event(
        "Thông báo về việc đình chỉ giao dịch cổ phiếu X",
        "SUSPENSION",
        is_continuation=False,
    )
    _t11_assert_event(
        "Quyết định đình chỉ giao dịch cổ phiếu X",
        "SUSPENSION",
        is_continuation=False,
    )


def test_fix3_partial_lot_registration_change_halt_is_excluded() -> None:
    """Fix Round 3 (1): SUSPENSION-004 ALV — "đình chỉ giao dịch … đối với
    2.500.000 cổ phiếu thay đổi đăng ký giao dịch" is a PARTIAL-LOT
    technical halt for a registration change, not a full Port-1 suspension.

    Evidence: 370 corpus matches for "thay đổi đăng ký giao dịch", only 2
    currently classified — ALV 2019-08-22 (this FP) and ALV 2019-11-05 (a
    TR transfer, unaffected: the tech-halt list is consulted only by the
    suspension branch).
    """
    assert (
        _t11_classify(
            "ALV: Thông báo về việc đình chỉ giao dịch trên hệ thống giao "
            "dịch UPCoM đối với 2.500.000 cổ phiếu thay đổi đăng ký giao dịch"
        )
        is None
    )
    # Guards: a genuine full suspension still classifies; the ALV
    # 2019-11-05 transfer (suspension removal + TR entry) stays EVENT/TR.
    _t11_assert_event(
        "Thông báo về việc đình chỉ giao dịch trên hệ thống giao dịch UPCoM",
        "SUSPENSION",
        is_continuation=False,
    )
    _t11_assert_event(
        "ALV: Thông báo về việc đưa cổ phiếu ra khỏi diện bị đình chỉ giao "
        "dịch chuyển sang diện bị hạn chế giao dịch đối với 2.500.000 cổ "
        "phiếu thay đổi đăng ký giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )


def test_fix3_continuation_requires_duy_tri_attachment_to_classified_state() -> None:
    """Fix Round 3 (2): a "duy trì" / "giữ nguyên" phrase marks a
    CONTINUATION only when it attaches to the CLASSIFIED event's state.
    The old rule matched "duy trì" anywhere in the headline.

    False continuations (gold cont=False, pred cont=True):
    - GKM-033: "duy trì" attaches to "cảnh báo"; the CONTROL clause
      ("bị kiểm soát từ <date>") is a NEW onset.
    - GKM-037: the SUSPENSION mention precedes "duy trì" (which governs TR).
    - ECI-040: "duy trì" governs a list whose first Port-1 state is
      CONTROL, not the classified SUSPENSION.
    - HTT-009: the F6B bare TR line carries a trailing reason clause
      ("đối với cổ phiếu … không công bố thông tin …") — an entry
      notification, not a bare status listing.
    """
    _t11_assert_event(
        "GKM: Duy trì cảnh báo, bị kiểm soát từ 22.9.2025",
        "CONTROL",
        is_continuation=False,
    )
    _t11_assert_event(
        "GKM: Đình chỉ giao dịch, duy trì hạn chế giao dịch từ 3.9.2026",
        "SUSPENSION",
        is_continuation=False,
    )
    _t11_assert_event(
        "ECI: Duy trì cảnh báo, kiểm soát, hạn chế giao dịch, đình chỉ "
        "giao dịch từ 12.10.2026",
        "SUSPENSION",
        is_continuation=False,
    )
    _t11_assert_event(
        "HTT: Bị hạn chế giao dịch trên hệ thống giao dịch UPCoM đối với "
        "cổ phiếu của tổ chức đăng ký giao dịch không công bố thông tin "
        "hop Đại hội đồng cổ đông thường niên năm 2021",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    # Guards: true continuations are preserved — "duy trì" directly
    # governing the classified state, or a bare F6B status line.
    _t11_assert_event(
        "duy trì diện cảnh báo, hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=True,
    )
    _t11_assert_event(
        "duy trì diện cảnh báo, kiểm soát",
        "CONTROL",
        is_continuation=True,
    )
    _t11_assert_event("duy trì kiểm soát từ 13.5.2026", "CONTROL", is_continuation=True)
    _t11_assert_event(
        "duy trì hạn chế giao dịch", "TRADING_RESTRICTION", is_continuation=True
    )
    _t11_assert_event(
        "Hạn chế giao dịch trên hệ thống giao dịch Upcom",
        "TRADING_RESTRICTION",
        is_continuation=True,
    )
    _t11_assert_event(
        "ALV: Bị hạn chế giao dịch trên hệ thống giao dịch UPCoM",
        "TRADING_RESTRICTION",
        is_continuation=True,
    )


def test_fix3_entry_dual_listing_control_plus_tr_is_tr() -> None:
    """Fix Round 3 (3): CONTROL-032 AMV — ENTRY-form dual listing "đưa …
    vào diện kiểm soát, hạn chế giao dịch" takes the heavier state (TR).
    Round 2 F6A covered only the "duy trì" dual form; the entry form was
    missing. Evidence: exactly 1 corpus match (AMV itself)."""
    _t11_assert_event(
        "AMV: Thông báo đưa chứng khoán vào diện kiểm soát, hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    # Guard: the single-state entry stays CONTROL.
    _t11_assert_event(
        "Thông báo đưa chứng khoán vào diện kiểm soát",
        "CONTROL",
        is_continuation=False,
    )


def test_fix3_hnx_notice_with_missing_date_is_forced_delisting() -> None:
    """Fix Round 3 (3): UNMATCHED-015 S74 — the official HNX notice form
    "Ngày , ngày hủy niêm yết cổ phiếu …" has an EMPTY date slot; the
    pattern must accept it. Evidence: 2 corpus matches (S74, SD2)."""
    _t11_assert_event(
        "S74: Ngày , ngày hủy niêm yết cổ phiếu của Công ty cổ phần Sông Đà 7.04",
        "FORCED_DELISTING",
        is_continuation=False,
    )
    _t11_assert_event(
        "SD2: Ngày , ngày hủy niêm yết cổ phiếu của CTCP Sông Đà 2",
        "FORCED_DELISTING",
        is_continuation=False,
    )
    # Guard: the voluntary-delisting guard is NOT weakened (Clark, T1.4) —
    # SD8's bare "Hủy niêm yết cổ phiếu SD8" (2013, no "bị", no date,
    # no exchange) stays unmatched.
    assert _t11_classify("Hủy niêm yết cổ phiếu SD8") is None
    assert _t11_classify("Thông báo về việc hủy niêm yết tự nguyện") is None


def test_fix3_abbreviated_gd_dual_resolution_is_suspension() -> None:
    """Fix Round 3 (3): UNMATCHED-035 AMV — dual RESOLUTION in abbreviated
    "GD" form ("Hết hạn chế GD, hết đình chỉ GD từ 12.2.2026") takes the
    heavier state (SUSPENSION). Evidence: exactly 1 corpus match (AMV
    itself) for each "hết … GD" form; zero full-word "hết hạn chế giao
    dịch" / "hết đình chỉ giao dịch" headlines exist."""
    _t11_assert_resolution(
        "AMV: Hết hạn chế GD, hết đình chỉ GD từ 12.2.2026", "SUSPENSION"
    )
    # Guards: each "hết" form alone resolves its own state; the heavier
    # state wins only when both are present.
    _t11_assert_resolution("Hết hạn chế GD từ 12.2.2026", "TRADING_RESTRICTION")
    _t11_assert_resolution("Hết đình chỉ GD từ 12.2.2026", "SUSPENSION")
    _t11_assert_resolution(
        "Hết hạn chế giao dịch, hết đình chỉ giao dịch", "SUSPENSION"
    )


def test_fix3_dual_resolution_warning_plus_tr_is_tr_resolution() -> None:
    """Fix Round 3 (3): UNMATCHED-036 TH1 — "đưa ra khỏi diện cảnh báo,
    hạn chế giao dịch" resolves TR (the dual-resolution form of F6A).
    Evidence: 2 corpus matches (the same TH1 headline twice)."""
    _t11_assert_resolution(
        "TH1: Quyết định đưa ra khỏi diện cảnh báo, hạn chế giao dịch và "
        "Thông báo về trạng thái chứng khoán",
        "TRADING_RESTRICTION",
    )
    # Guard: removing WARNING alone is not a Port-1 resolution.
    assert _t11_classify("Quyết định đưa ra khỏi diện cảnh báo") is None


def test_fix3_bare_dual_decision_warning_plus_control_is_control_entry() -> None:
    """Fix Round 3 (3): UNMATCHED-037 GKM — bare dual decision "Quyết định
    cảnh báo, kiểm soát" is a CONTROL entry. Evidence: 2 corpus matches
    (the same GKM headline twice)."""
    _t11_assert_event(
        "GKM: Quyết định cảnh báo, kiểm soát", "CONTROL", is_continuation=False
    )
    # Guard: a WARNING-only decision is not a Port-1 event.
    assert _t11_classify("Quyết định cảnh báo") is None


def test_fix3_bare_vao_dien_kiem_soat_entry() -> None:
    """Fix Round 3 (3): headline-anchored bare "vào diện kiểm soát" is a
    CONTROL entry (CDO/HNG/ITA/SPI + LEC/PVX/VPG/AGF/NVT/MAS).

    Evidence: the tight anchored form matches exactly 14 corpus headlines
    — 11 currently-None (all genuine entries, listed below) and 3 already
    EVENT/CONTROL. The Round 2 deferral (bare "vào" would pick up
    news-article duplicates) is reversed by Clark's T1.4 gold (SPI-022 is
    gold EVENT/CONTROL); mid-headline news mentions stay unmatched
    (the form is headline-anchored).
    """
    for headline in (
        "CDO vào diện kiểm soát đặc biệt",
        "Cổ phiếu HNG vào diện kiểm soát, HAG tiếp tục bị cảnh báo",
        "Cổ phiếu Tân Tạo (ITA) vào diện kiểm soát từ ngày 22/6",
        "SPI: Cổ phiếu vào diện kiểm soát từ 8.4.2024",
        "Cổ phiếu LEC của Bất động sản Điện lực miền Trung vào diện kiểm soát từ 9/5",
        "Cổ phiếu PVX vào diện kiểm soát, chỉ được giao dịch phiên thứ Sáu hàng tuần",
        "Cổ phiếu VPG của Xuất nhập khẩu Việt Phát vào diện kiểm soát",
        "AGF vào diện kiểm soát đặc biệt từ ngày 7/3",
        "NVT vào diện kiểm soát kể từ ngày 03/4",
        "Cổ phiếu của Dịch vụ hàng không sân bay Đà Nẵng (MAS) vào diện bị kiểm soát",
        "Cổ phiếu Gỗ Trường Thành (TTF) vào diện kiểm soát do chậm nộp "
        "Báo cáo tài chính bán niên năm 2026",
    ):
        _t11_assert_event(headline, "CONTROL", is_continuation=False)
    # Guards: mid-headline news mentions stay unmatched; explanations
    # ("giải trình") stay excluded.
    assert (
        _t11_classify(
            "Lỗ lũy kế vượt vốn chủ sở hữu, cổ phiếu L61 vào diện kiểm soát "
            "và bị cắt margin"
        )
        is None
    )
    assert _t11_classify("Giải trình cổ phiếu bị đưa vào diện kiểm soát") is None


def test_fix3_dua_tu_sang_transfer_is_control_entry() -> None:
    """Fix Round 3 (3): UNMATCHED-008 PXT — "đưa … từ … sang" is an entry
    verb like "chuyển … sang". The _ENTRY_VERB fragment only had "đưa …
    vào" and "chuyển … (từ …) sang"; "đưa cổ phiếu từ diện cảnh báo sang
    diện kiểm soát" matched neither."""
    _t11_assert_event(
        "PXT: Quyết định về việc đưa cổ phiếu từ diện cảnh báo sang diện kiểm soát",
        "CONTROL",
        is_continuation=False,
    )
    # Guard: the CONTROL→WARNING transfer still resolves (the "đưa … sang"
    # extension must not turn a "sang diện cảnh báo" transfer into an
    # entry — the gate still requires a Port-1 state word after "sang").
    _t11_assert_resolution(
        "chuyển cổ phiếu VHL từ diện kiểm soát sang diện bị cảnh báo", "CONTROL"
    )
    _t11_assert_event(
        "đưa cổ phiếu từ diện kiểm soát sang diện hạn chế giao dịch",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )


def test_fix3_cbtt_notification_prefix_is_entry() -> None:
    """Fix Round 3 (3): "CBTT" (công bố thông tin) is a notification prefix
    like "thông báo"/"TB". Evidence: narrow "CBTT + hạn chế giao dịch"
    matches exactly 1 corpus headline (DLR-009); narrow "CBTT + hủy niêm
    yết" matches 3 (APC already FD, PDV-031, VIC bonds)."""
    _t11_assert_event(
        "DLR: CBTT Hạn chế giao dịch trên hệ thống UpCom của CP DLR",
        "TRADING_RESTRICTION",
        is_continuation=False,
    )
    _t11_assert_event(
        "PDV: CBTT hủy niêm yết cổ phiếu PDV",
        "FORCED_DELISTING",
        is_continuation=False,
    )
    # Guard: CBTT about bonds stays excluded.
    assert (
        _t11_classify("CBTT hủy niêm yết trái phiếu quốc tế năm 2021 trên SGX-ST")
        is None
    )


def test_fix3_forced_delisting_notice_forms() -> None:
    """Fix Round 3 (3): forced-delisting notice families the strong pattern
    missed — "sẽ bị hủy niêm yết trên <exchange> từ ngày" (HNM-012),
    "hủy niêm yết trên sàn <exchange>" (HHP-014, 16 corpus rows), bare
    "bị hủy niêm yết" with an exchange/date tail, and headline-final bare
    "bị hủy niêm yết" (HNM-004).

    The bare-final form is guarded by lookbehinds: a preceding "sẽ"/"sắp"/
    "có thể"/"không"/"sau khi"/"diện"/"hủy" (future, possibility,
    negation, post-event recall, warning-status, garbled double-"hủy")
    defeats it — those are news predictions/recalls, not events.
    """
    for headline in (
        # HNM-012: "sẽ bị … trên HNX từ ngày".
        "Cổ phiếu HNM của Hanoimilk sẽ bị hủy niêm yết trên HNX từ ngày 12/6",
        # HHP-014 + family: "Công ty …: TICKER - Hủy niêm yết trên sàn HNX".
        "Công ty Cổ phần Giấy Hoàng Hà Hải Phòng: HHP - Hủy niêm yết trên sàn HNX",
        "Công ty Cổ phần An Trường An: ATG - Hủy niêm yết trên sàn HOSE",
        # Bare "bị hủy niêm yết" + exchange/date tail.
        "Cổ phiếu AGM bị hủy niêm yết từ ngày 9/5",
        "15,2 triệu cổ phiếu ATG bị huỷ niêm yết trên HOSE từ ngày 29/4",
        "DLR, DCS và PVV bị hủy niêm yết trên HNX từ ngày 24/5",
        "Cổ phiếu Sông Đà 10 (SDT) bị hủy niêm yết trên sàn HNX từ ngày 24/1",
        "Hơn 78 triệu cổ phiếu TAR bị huỷ niêm yết từ ngày 21/05",
        "L35 và LM7 cùng bị huỷ niêm yết vào ngày 19/5 tới",
        # Headline-final bare "bị hủy niêm yết" (factual report, no marker).
        "Hanoimilk bị hủy niêm yết",
        "Lỗ 3 năm liên tiếp, HNG bị huỷ niêm yết",
        "Lỗ 3 năm liên tiếp, KVC bị huỷ niêm yết",
        "Lỗ lớn liên tiếp, cổ phiếu của công ty Shark Vương bị hủy niêm yết",
    ):
        _t11_assert_event(headline, "FORCED_DELISTING", is_continuation=False)
    # Guards: news predictions / recalls / warnings / negations stay None.
    for headline in (
        # PVE-021 (gold NONE): future prediction, no date tail.
        "Chậm nộp báo cáo 3 năm, PVE sẽ bị hủy niêm yết cổ phiếu",
        # CTX/TTZ: "sắp bị" prediction (even with an exchange tail).
        "Không phát sinh giao dịch trong 12 tháng, thêm 1 cổ phiếu sắp bị "
        "huỷ niêm yết trên HNX",
        # CDO: "có thể bị" possibility.
        "Chây ỳ công bố thông tin, cổ phiếu CDO có thể bị huỷ niêm yết",
        # SD6-024 (gold NONE): recall of a delisting 4 months earlier
        # ("bị hủy niêm yết do …" — not headline-final).
        "Một doanh nghiệp nhà nước lại ‘khất’ cổ tức sau hơn 8 năm không "
        "trả được, bị hủy niêm yết do thua lỗ 3 năm liên tiếp",
        # HVN: "nguy cơ" warning.
        "Nguy cơ Vietnam Airlines bị hủy niêm yết trên sàn HoSE rất lớn",
        # ALV: garbled "chính thức hủy bị hủy niêm yết" (future "Tháng 6 tới").
        "Tháng 6 tới, cổ phiếu ALV và KHB chính thức hủy bị hủy niêm yết",
        # TTF: "Sẽ không bị" negation.
        "Gỗ Trường Thành (TTF): Sẽ không bị huỷ niêm yết, xử lý xong nợ xấu "
        "ở Đông Á trong năm 2021",
        # PXS: "thuộc diện bị hủy niêm yết" is a status mention, not an event.
        "PXS: Tin vắn về việc thuộc diện bị hủy niêm yết",
    ):
        assert _t11_classify(headline) is None, headline


def test_fix3_suspension_without_official_marker_is_event_when_factual() -> None:
    """Fix Round 3 (3): UNMATCHED-029 SPI — "Tiếp tục không công bố thông
    tin, SPI bị đình chỉ giao dịch" is a factual suspension report; the
    suspension branch's officialness condition was too strict. A bare
    "bị đình chỉ giao dịch" / "bị tạm ngừng giao dịch" now suffices —
    guarded by the personal-penalty exclusion (extended: "người nhà",
    "người liên quan", "công ty liên quan", "vợ"/"chồng") and the
    "sau khi" / "trước khi" tech-halt guards, so personal bans and
    post/pre-event mentions still stay out."""
    _t11_assert_event(
        "Tiếp tục không công bố thông tin, SPI bị đình chỉ giao dịch",
        "SUSPENSION",
        is_continuation=False,
    )
    # Guards: personal bans, post-event and pre-event mentions stay None.
    assert (
        _t11_classify(
            "Mua bán không báo cáo, người nhà lãnh đạo DHM bị phạt tiền và "
            "đình chỉ giao dịch"
        )
        is None
    )
    assert (
        _t11_classify(
            "Mua 'chui', công ty liên quan đến lãnh đạo KOS bị phạt tiền và "
            "bị đình chỉ giao dịch 4,5 tháng"
        )
        is None
    )
    assert (
        _t11_classify(
            "Đầu tư Hải Phát (HPX) thông qua kế hoạch tái cơ cấu toàn diện "
            "sau khi bị đình chỉ giao dịch"
        )
        is None
    )
    assert (
        _t11_classify(
            "Chủ tịch và Phó tổng giám đốc Hải Phát bị bán giải chấp hơn "
            "1,78 triệu cổ phiếu trước khi cổ phiếu HPX bị đình chỉ giao dịch"
        )
        is None
    )


def test_fix3_tr_resolution_danh_sach_and_dua_ra_forms() -> None:
    """Fix Round 3 (3): TR resolution forms — "đưa ra khỏi danh sách hạn
    chế giao dịch" (PAT-038, Round 2 deferred micro-family) and "đưa ra
    diện hạn chế giao dịch" without "khỏi" (PLO-025). Evidence: "danh
    sách hạn chế giao dịch" matches 2 corpus headlines (PAT + 1 already
    classified); "đưa … ra diện hạn chế giao dịch" matches exactly 1 (PLO)."""
    _t11_assert_resolution(
        "Cổ phiếu Apatit Việt Nam (PAT) được đưa ra khỏi danh sách hạn chế giao dịch",
        "TRADING_RESTRICTION",
    )
    _t11_assert_resolution(
        "PLO: Quyết định về việc đưa vào diện cảnh báo, Quyết định về việc "
        "đưa ra diện hạn chế giao dịch và Thông báo về trạng thái chứng khoán",
        "TRADING_RESTRICTION",
    )
    # Guard: the standard "ra khỏi" form still resolves.
    _t11_assert_resolution(
        "đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch", "TRADING_RESTRICTION"
    )


def test_fix3_sap_bi_bat_buoc_is_forced_delisting() -> None:
    """Fix Round 3 (3), regression fix: "sắp bị huỷ niêm yết BẮT BUỘC" is a
    scheduled MANDATORY delisting, not a vague prediction — the "sắp bị"
    warning must not block it. HOT FD-017 was correct in the T1.4 baseline
    (EVENT/FORCED_DELISTING) and regressed to NONE when the "sắp bị"
    warning was added. Evidence: "sắp bị hủy niêm yết" matches 13 corpus
    headlines; exactly 4 carry "bắt buộc" (HOT, SCJ, DPC — all scheduled
    forced delistings — plus TCD "Vì sao …?", which stays None via the
    press-question exclusion)."""
    _t11_assert_event(
        "8 triệu cổ phiếu HOT sắp bị huỷ niêm yết bắt buộc trên HoSE",
        "FORCED_DELISTING",
        is_continuation=False,
    )
    _t11_assert_event(
        "SCJ, SDD và CMI sắp bị hủy niêm yết bắt buộc trên HNX",
        "FORCED_DELISTING",
        is_continuation=False,
    )
    _t11_assert_event(
        "Hơn 2 triệu cổ phiếu DPC của Nhựa Đà Nẵng sắp bị huỷ niêm yết bắt buộc",
        "FORCED_DELISTING",
        is_continuation=False,
    )
    # Guards: dateless "sắp bị" predictions stay None, and the press
    # question stays None even with "bắt buộc" in it.
    assert (
        _t11_classify(
            "Không phát sinh giao dịch trong 12 tháng, thêm 1 cổ phiếu sắp bị huỷ niêm yết trên HNX"
        )
        is None
    )
    assert (
        _t11_classify("Vừa bị ngừng sử dụng hoá đơn, TTZ sắp bị huỷ niêm yết trên HNX")
        is None
    )
    assert (
        _t11_classify(
            "Vì sao 2 cổ phiếu từng gắn với ông Nguyễn Hồ Nam sắp bị huỷ niêm yết bắt buộc?"
        )
        is None
    )


def test_fix3_sau_khi_retrospective_is_not_forced_delisting() -> None:
    """Fix Round 3 (3), regression fix: a headline STARTING with "Sau khi"
    is a retrospective news narrative, not a delisting event. TCD-039 was
    correct in the T1.4 baseline (NONE) and regressed to FORCED_DELISTING
    when the headline-final bare "bị hủy niêm yết" alt was added (the
    narrative happens to end with the delisting). Evidence: exactly 1
    corpus headline starts with "Sau khi" and mentions a delisting (TCD
    itself); 27 headlines start with "Sau khi" at all."""
    assert (
        _t11_classify(
            "Sau khi cựu lãnh đạo bị khởi tố, một công ty điều chỉnh lợi nhuận từ lãi 111 tỷ thành lỗ 1.450 tỷ đồng, cổ phiếu bị hủy niêm yết"
        )
        is None
    )
    # Guard: a genuine headline-final bare delisting still classifies
    # (HNM-004, gold EVENT/FORCED_DELISTING).
    _t11_assert_event(
        "Hanoimilk bị hủy niêm yết", "FORCED_DELISTING", is_continuation=False
    )


def test_cohen_kappa_rejects_empty_and_mismatched_lengths() -> None:
    """Action 8 (T4.5-D1): _cohen_kappa fails closed with ContractViolationError."""
    from scripts.audit_regulatory_classifier import _cohen_kappa

    with pytest.raises(ContractViolationError):
        _cohen_kappa([], [])
    with pytest.raises(ContractViolationError):
        _cohen_kappa(["EVENT"], ["EVENT", "NONE"])


def test_audit_personal_ban_regex_imported_from_collector_no_drift() -> None:
    """Action 8 (T1.3-D5): audit script imports collector's personal-ban regex directly (zero drift)."""
    from finintel.ingestion.regulatory_events_collector import (
        _EXECUTIVE_PERSONAL_BAN_RE,
    )
    from scripts.audit_regulatory_classifier import (
        _CEO_PERSONAL_BAN_RE,
        audit_classified_ledger,
    )

    assert _CEO_PERSONAL_BAN_RE is _EXECUTIVE_PERSONAL_BAN_RE

    relative_headlines = (
        "Người nhà lãnh đạo công ty ABC bị phạt và đình chỉ giao dịch cổ phiếu",
        "Vợ Chủ tịch HĐQT bị phạt do giao dịch không công bố thông tin",
        "Công ty liên quan cổ đông lớn bị phạt và đình chỉ giao dịch chứng khoán",
    )
    for headline in relative_headlines:
        assert (
            classify_regulatory_headline(headline, event_date=date(2025, 5, 1)) is None
        )
        assert _CEO_PERSONAL_BAN_RE.search(headline) is not None

    rows = [
        _t13_ledger_row(
            event_date=date(2025, 5, 1),
            event_type="SUSPENSION",
            raw_headline=relative_headlines[0],
        )
    ]
    report = audit_classified_ledger([], _t13_ledger(rows))
    assert report["ceo_personal_ban_in_first_entry"] == 1
    assert len(report["ceo_personal_ban_in_first_entry_examples"]) == 1
