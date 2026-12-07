"""Strict behavioral, anti-leakage & PIT causality tests for leading disclosure signals (Task T5.2)."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from finintel.analytics.disclosure_signals import (
    DISCLOSURE_SIGNAL_FEATURES,
    LEADING_DISCLOSURE_EVENTS_SCHEMA,
    LEADING_SIGNAL_TYPES,
    WINDOW_4Q_DAYS,
    WINDOW_8Q_DAYS,
    attach_pit_disclosure_signals,
    extract_leading_disclosure_events,
    load_leading_disclosure_events_from_raw_dir,
    summarize_leading_disclosure_events,
    validate_leading_disclosure_events,
)
from finintel.exceptions import ContractViolationError
from finintel.ingestion.regulatory_events_collector import (
    RawHeadlineCandidate,
    classify_regulatory_headline,
    write_raw_receipt,
)

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def _cand(
    ticker: str,
    event_date: date,
    headline: str,
    *,
    provider: str = "vietcap_iq",
    sha: str = _SHA_A,
) -> RawHeadlineCandidate:
    return RawHeadlineCandidate(
        issuer_id=ticker,
        ticker=ticker,
        event_date=event_date,
        raw_headline=headline,
        source_provider=provider,
        source_url=(
            f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={ticker}"
            if provider == "vietcap_iq"
            else f"https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol={ticker}"
        ),
        payload_sha256=sha,
    )


def _event_frame(rows: list[dict[str, Any]]) -> pl.DataFrame:
    if not rows:
        return pl.DataFrame(schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)
    return pl.DataFrame(rows, schema=LEADING_DISCLOSURE_EVENTS_SCHEMA)


def test_extract_leading_disclosure_events_real_vn_headlines_positive_and_negative() -> (
    None
):
    """Positive real VN headlines across all 6 signal types match; routine noise is excluded."""
    positives = [
        # EXCHANGE_WARNING_ENTRY (including typo "điện cảnh báo" & "diện bị cảnh báo")
        (
            _cand(
                "AAM",
                date(2021, 3, 12),
                "AAM: Thông báo về việc đưa cổ phiếu vào điện cảnh báo",
            ),
            "EXCHANGE_WARNING_ENTRY",
        ),
        (
            _cand(
                "AAV",
                date(2024, 4, 8),
                "AAV: Quyết định đưa vào diện bị cảnh báo và Thông báo tình trạng chứng khoán",
            ),
            "EXCHANGE_WARNING_ENTRY",
        ),
        (
            _cand(
                "POM",
                date(2020, 9, 16),
                "POM: Tiếp tục duy trì diện cảnh báo đối với cổ phiếu POM",
            ),
            "EXCHANGE_WARNING_ENTRY",
        ),
        # EXCHANGE_WARNING_RESOLUTION (must NOT also emit EXCHANGE_WARNING_ENTRY!)
        (
            _cand(
                "A32",
                date(2024, 8, 16),
                "A32: Quyết định đưa cổ phiếu A32 ra khỏi diện bị cảnh báo và Thông báo trạng thái chứng khoán",
            ),
            "EXCHANGE_WARNING_RESOLUTION",
        ),
        (
            _cand(
                "AAM",
                date(2022, 8, 16),
                "AAM: Quyết định về việc đưa cổ phiếu ra khỏi diện cảnh báo",
            ),
            "EXCHANGE_WARNING_RESOLUTION",
        ),
        # AUDIT_EXCEPT_FOR_OR_GC
        (
            _cand(
                "DHM",
                date(2020, 6, 1),
                "DHM: Ý kiến ngoại trừ của kiểm toán BCTC năm 2019",
            ),
            "AUDIT_EXCEPT_FOR_OR_GC",
        ),
        (
            _cand(
                "HAG",
                date(2024, 8, 30),
                "Hoàng Anh Gia Lai (HAG) bị kiểm toán nghi ngờ khả năng hoạt động liên tục",
            ),
            "AUDIT_EXCEPT_FOR_OR_GC",
        ),
        # FILING_EXTENSION_OR_REMINDER
        (
            _cand(
                "ABS",
                date(2023, 4, 4),
                "ABS: Xin gia hạn thời gian nộp BCTC năm 2022 kiểm toán",
            ),
            "FILING_EXTENSION_OR_REMINDER",
        ),
        (
            _cand(
                "AAT",
                date(2024, 4, 3),
                "AAT: Nhắc nhở chậm nộp BCTC kiểm toán năm 2023",
            ),
            "FILING_EXTENSION_OR_REMINDER",
        ),
        (
            _cand(
                "ABR",
                date(2026, 4, 17),
                "ABR: Nhắc nhở chậm công bố thông tin",
            ),
            "FILING_EXTENSION_OR_REMINDER",
        ),
        # AUDITOR_CHANGE
        (
            _cand(
                "AAT",
                date(2023, 6, 16),
                "AAT: Nghị quyết HĐQT về việc thay đổi đơn vị kiểm toán BCTC năm 2023",
            ),
            "AUDITOR_CHANGE",
        ),
        (
            _cand(
                "AME",
                date(2022, 12, 15),
                "AME: Hủy Hợp đồng kiểm toán",
            ),
            "AUDITOR_CHANGE",
        ),
        (
            _cand(
                "HPX",
                date(2023, 4, 6),
                "HPX: Thông báo ký thỏa thuận chấm dứt hợp đồng kiểm toán, soát xét BCTC năm 2022",
            ),
            "AUDITOR_CHANGE",
        ),
        # KEY_EXEC_TURNOVER
        (
            _cand(
                "AAV",
                date(2025, 5, 19),
                "AAV: CBTT Đơn từ nhiệm chức danh Kế toán trưởng",
            ),
            "KEY_EXEC_TURNOVER",
        ),
        (
            _cand(
                "HBC",
                date(2025, 11, 2),
                "Tổng giám đốc HBC xin từ nhiệm",
            ),
            "KEY_EXEC_TURNOVER",
        ),
        (
            _cand(
                "AAM",
                date(2026, 1, 12),
                "AAM: Thông báo thay đổi nhân sự - Miễn nhiệm và bổ nhiệm Chủ tịch HĐQT",
            ),
            "KEY_EXEC_TURNOVER",
        ),
        (
            _cand(
                "ABR",
                date(2023, 3, 24),
                "ABR: Thông báo đơn xin từ nhiệm - Tổng Giám đốc kiêm người đại diện theo pháp luật",
            ),
            "KEY_EXEC_TURNOVER",
        ),
    ]

    negatives = [
        # Routine annual auditor selection & contract signing
        _cand(
            "FPT",
            date(2024, 6, 15),
            "FPT: Nghị quyết HĐQT về việc lựa chọn công ty kiểm toán năm 2024",
        ),
        _cand(
            "VNM",
            date(2024, 6, 20),
            "VNM: Ký hợp đồng kiểm toán BCTC năm 2024 với PwC",
        ),
        # Internal audit staff / committee turnover (NOT external auditor)
        _cand(
            "ADG",
            date(2022, 12, 28),
            "ADG: Thông báo thay đổi nhân sự - Thành viên Ủy ban kiểm toán",
        ),
        _cand(
            "AGG",
            date(2026, 5, 14),
            "AGG: Thông báo thay đổi nhân sự và Quyết định bổ nhiệm Trưởng Ban kiểm toán nội bộ",
        ),
        # Deputy CEO / routine appointment / withdrawn resignation
        _cand(
            "AAA",
            date(2020, 8, 19),
            "AAA: Nghị quyết HĐQT thông qua việc miễn nhiệm chức danh Phó Tổng Giám đốc",
        ),
        _cand(
            "PET",
            date(2024, 6, 18),
            "PET: Thông báo đơn từ nhiệm của P.TGĐ",
        ),
        _cand(
            "LGL",
            date(2025, 2, 28),
            "LGL: Nghị quyết HĐQT về việc bổ nhiệm chức vụ Tổng Giám đốc và miễn nhiệm chức vụ Phó Tổng Giám đốc",
        ),
        _cand(
            "FPT",
            date(2024, 1, 10),
            "FPT: Nghị quyết HĐQT về việc bổ nhiệm Tổng Giám đốc nhiệm kỳ 2024-2029",
        ),
        _cand(
            "ACS",
            date(2024, 12, 10),
            "ACS: Đơn xin rút lại Đơn từ nhiệm của ông Đặng Lê Dũng - Chủ tịch Hội đồng quản trị",
        ),
        # Warning commentary / remediation plan / petition / negation (NOT warning entry)
        _cand(
            "AAM",
            date(2022, 7, 21),
            "AAM: Biện pháp và lộ trình khắc phục tình trạng chứng khoán bị cảnh báo",
        ),
        _cand(
            "A32",
            date(2024, 7, 16),
            "A32: Giải trình nguyên nhân và phương án khắc phục tình trạng cổ phiếu đưa vào diện cảnh báo.",
        ),
        _cand(
            "ABC",
            date(2024, 2, 1),
            "ABC: Đề nghị đưa cổ phiếu ra khỏi diện cảnh báo",
        ),
        _cand(
            "API",
            date(2024, 4, 5),
            "API: Quyết định chưa vào diện bị cảnh báo và tình trạng chứng khoán",
        ),
        # Routine post-audit acceptance & settlement minutes (NOT auditor termination)
        _cand(
            "NXT",
            date(2026, 4, 2),
            "NXT: CBTT Biên bản nghiệm thu và thanh lý hợp đồng kiểm toán năm 2025",
        ),
        # Non-BCTC extensions (AGM / bond)
        _cand(
            "VNM",
            date(2024, 4, 1),
            "VNM: Gia hạn thời gian tổ chức Đại hội đồng cổ đông thường niên năm 2024",
        ),
        _cand(
            "NVL",
            date(2024, 5, 1),
            "NVL: Thông báo gia hạn kỳ hạn trái phiếu mã NVLH2123010",
        ),
        # Qualified audit opinion resolved (not a new exception)
        _cand(
            "QBS",
            date(2023, 4, 10),
            "QBS: Công văn của đơn vị kiểm toán về không còn ý kiến ngoại trừ trên BCTC kiểm toán 2022",
        ),
    ]

    # Duplicate candidate on same (issuer_id, event_date, signal_type) with different sha
    dup_cand = _cand(
        "AAM",
        date(2021, 3, 12),
        "AAM: Quyết định chuyển cổ phiếu sang diện cảnh báo",
        provider="cafef_events",
        sha=_SHA_B,
    )

    all_cands = [c for c, _ in positives] + negatives + [dup_cand]
    out_fwd = extract_leading_disclosure_events(all_cands)
    out_rev = extract_leading_disclosure_events(list(reversed(all_cands)))

    assert out_fwd.schema == LEADING_DISCLOSURE_EVENTS_SCHEMA
    assert_frame_equal(out_fwd, out_rev)

    got_keys = {
        (r["issuer_id"], r["event_date"], r["signal_type"]) for r in out_fwd.to_dicts()
    }
    expected_keys = {(c.issuer_id, c.event_date, sig) for c, sig in positives}
    assert got_keys == expected_keys
    assert out_fwd.height == len(expected_keys)

    # Specifically assert resolution headline never emits EXCHANGE_WARNING_ENTRY
    assert ("A32", date(2024, 8, 16), "EXCHANGE_WARNING_ENTRY") not in got_keys
    assert ("AAM", date(2022, 8, 16), "EXCHANGE_WARNING_ENTRY") not in got_keys


def test_anti_leakage_excludes_all_mode_b_events_and_disclaimer_adverse_audits() -> (
    None
):
    """STRICT ANTI-LEAKAGE: ZERO Mode B events or DISCLAIMER/ADVERSE audits may enter any feature."""
    forbidden_cands = [
        # DISCLAIMER & ADVERSE audit opinions (Mode B ADVERSE_OR_DISCLAIMER_AUDIT)
        _cand(
            "PVX",
            date(2021, 9, 4),
            "PVX giảm lỗ sau soát xét, kiểm toán từ chối đưa ra kết luận",
        ),
        _cand(
            "DCS",
            date(2019, 4, 4),
            "Báo cáo tài chính của Tập đoàn Đại Châu bị kiểm toán từ chối cho ý kiến",
        ),
        _cand(
            "XYZ",
            date(2023, 4, 1),
            "XYZ: Kiểm toán đưa ra ý kiến kiểm toán trái ngược trên BCTC hợp nhất năm 2022",
        ),
        # Mode B CONTROL / TRADING_RESTRICTION / SUSPENSION / FORCED_DELISTING
        _cand(
            "POM",
            date(2023, 4, 11),
            "POM: Quyết định đưa cổ phiếu vào diện kiểm soát",
        ),
        _cand(
            "DLG",
            date(2024, 4, 5),
            "DLG: Quyết định về việc chuyển cổ phiếu từ diện cảnh báo sang điện kiểm soát (ý kiến ngoại trừ 2 năm)",
        ),
        _cand(
            "EVG",
            date(2024, 4, 3),
            "EVG: Thông báo về việc chuyển cổ phiếu từ diện cảnh báo sang điện kiểm soát do ý kiến ngoại trừ 2 năm",
        ),
        _cand(
            "QBS",
            date(2024, 5, 22),
            "QBS: Quyết định đưa cổ phiếu vào diện hạn chế giao dịch do chậm nộp BCTC kiểm toán năm 2023",
        ),
        _cand(
            "AAV",
            date(2025, 4, 3),
            "AAV: Quyết định về việc duy trì cảnh báo, đưa vào diện bị kiểm soát và Thông báo về tình trạng của cổ phiếu AAV",
        ),
        _cand(
            "PPI",
            date(2019, 10, 1),
            "PPI: Thông báo về việc tạm dừng giao dịch trên hệ thống giao dịch UPCoM đối với cổ phiếu chậm công bố BCTC",
        ),
        _cand(
            "POM",
            date(2024, 4, 11),
            "POM: Quyết định hủy niêm yết bắt buộc cổ phiếu trên HOSE",
        ),
        # Control-to-warning downgrade mentions kiểm soát -> must NOT enter warning entry
        _cand(
            "HNG",
            date(2020, 9, 4),
            "HNG: Quyết định chuyển cổ phiếu từ diện kiểm soát sang điện cảnh báo",
        ),
        # Warning headline also mentioning delisting -> must NOT enter warning entry
        _cand(
            "AAM",
            date(2018, 8, 27),
            "AAM: Đưa cổ phiếu AAM vào diện cảnh báo và khả năng bị hủy niêm yết",
        ),
    ]

    # Sanity check that the Mode B examples genuinely classify as Mode B EVENT
    for c in forbidden_cands[:8]:
        cls = classify_regulatory_headline(c.raw_headline, event_date=c.event_date)
        assert cls is not None and cls.kind == "EVENT", (
            f"Expected Mode B EVENT for {c.raw_headline!r}"
        )

    extracted = extract_leading_disclosure_events(forbidden_cands)
    assert extracted.is_empty(), (
        f"Mode B / DISCLAIMER / ADVERSE leaked into leading signals: {extracted.to_dicts()}"
    )


def test_pit_causality_future_events_and_exact_rolling_window_boundaries() -> None:
    """Events at a_t+1 leave all 5 features 100% invariant; exact [a_t-W, a_t] boundaries enforced."""
    a_t = date(2024, 4, 30)
    periods = pl.DataFrame(
        {
            "issuer_id": ["AAA", "BBB"],
            "period_end_date": [date(2024, 3, 31), date(2024, 3, 31)],
            "_period_available_at": [a_t, a_t],
        }
    )

    def _ev(iss: str, dt: date, sig: str) -> dict[str, Any]:
        return {
            "issuer_id": iss,
            "ticker": iss,
            "event_date": dt,
            "signal_type": sig,
            "source_provider": "vietcap_iq",
            "source_url": f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={iss}",
            "raw_headline": f"{iss} {sig} {dt.isoformat()}",
            "payload_sha256": _SHA_A,
        }

    # Exact boundary events for AAA:
    # - 4Q window = 365d: a_t - 366d OUT, a_t - 365d IN, a_t IN
    # - 8Q window = 730d: a_t - 731d OUT, a_t - 730d IN, a_t IN
    # - Duplicate same-day event must count once (distinct (issuer_id, event_date))
    base_events = _event_frame(
        [
            # Outside windows
            _ev(
                "AAA",
                a_t - timedelta(days=WINDOW_4Q_DAYS + 1),
                "FILING_EXTENSION_OR_REMINDER",
            ),
            _ev(
                "AAA",
                a_t - timedelta(days=WINDOW_4Q_DAYS + 1),
                "KEY_EXEC_TURNOVER",
            ),
            _ev(
                "AAA",
                a_t - timedelta(days=WINDOW_8Q_DAYS + 1),
                "AUDIT_EXCEPT_FOR_OR_GC",
            ),
            _ev(
                "AAA",
                a_t - timedelta(days=WINDOW_8Q_DAYS + 1),
                "AUDITOR_CHANGE",
            ),
            # Exact left boundary (inclusive)
            _ev(
                "AAA",
                a_t - timedelta(days=WINDOW_4Q_DAYS),
                "FILING_EXTENSION_OR_REMINDER",
            ),
            _ev(
                "AAA",
                a_t - timedelta(days=WINDOW_4Q_DAYS),
                "KEY_EXEC_TURNOVER",
            ),
            _ev(
                "AAA",
                a_t - timedelta(days=WINDOW_8Q_DAYS),
                "AUDIT_EXCEPT_FOR_OR_GC",
            ),
            _ev(
                "AAA",
                a_t - timedelta(days=WINDOW_8Q_DAYS),
                "AUDITOR_CHANGE",
            ),
            # Exact right boundary (a_t) + duplicate row on same date
            _ev("AAA", a_t, "FILING_EXTENSION_OR_REMINDER"),
            _ev("AAA", a_t, "FILING_EXTENSION_OR_REMINDER"),
            _ev("AAA", a_t, "AUDIT_EXCEPT_FOR_OR_GC"),
            # Warning entry on AAA before a_t
            _ev("AAA", a_t - timedelta(days=20), "EXCHANGE_WARNING_ENTRY"),
        ]
    )

    # Inject post-availability (a_t + 1d) events for ALL 5 categories on BOTH AAA and BBB
    future_events = pl.concat(
        [
            base_events,
            _event_frame(
                [
                    _ev("AAA", a_t + timedelta(days=1), "EXCHANGE_WARNING_RESOLUTION"),
                    _ev("AAA", a_t + timedelta(days=1), "AUDIT_EXCEPT_FOR_OR_GC"),
                    _ev("AAA", a_t + timedelta(days=1), "FILING_EXTENSION_OR_REMINDER"),
                    _ev("AAA", a_t + timedelta(days=1), "AUDITOR_CHANGE"),
                    _ev("AAA", a_t + timedelta(days=1), "KEY_EXEC_TURNOVER"),
                    _ev("BBB", a_t + timedelta(days=1), "EXCHANGE_WARNING_ENTRY"),
                    _ev("BBB", a_t + timedelta(days=1), "AUDIT_EXCEPT_FOR_OR_GC"),
                    _ev("BBB", a_t + timedelta(days=1), "FILING_EXTENSION_OR_REMINDER"),
                    _ev("BBB", a_t + timedelta(days=1), "AUDITOR_CHANGE"),
                    _ev("BBB", a_t + timedelta(days=1), "KEY_EXEC_TURNOVER"),
                ]
            ),
        ],
        how="vertical",
    )

    out_base = attach_pit_disclosure_signals(periods, base_events)
    out_future = attach_pit_disclosure_signals(periods, future_events)

    assert_frame_equal(out_base, out_future)

    row_a = out_base.filter(pl.col("issuer_id") == "AAA").row(0, named=True)
    assert row_a["prior_warning_active_at_t"] == 1.0
    assert row_a["audit_qualified_or_gc_count_8q"] == 2.0
    assert row_a["filing_extension_notice_count_4q"] == 2.0
    assert row_a["auditor_change_count_8q"] == 1.0
    assert row_a["key_exec_turnover_count_4q"] == 1.0

    row_b = out_base.filter(pl.col("issuer_id") == "BBB").row(0, named=True)
    for feat in DISCLOSURE_SIGNAL_FEATURES:
        assert row_b[feat] == 0.0

    # Verify as_of cutoff strictly excludes events > as_of even if <= a_t
    out_as_of = attach_pit_disclosure_signals(
        periods, base_events, as_of=a_t - timedelta(days=1)
    )
    row_a_cutoff = out_as_of.filter(pl.col("issuer_id") == "AAA").row(0, named=True)
    assert row_a_cutoff["filing_extension_notice_count_4q"] == 1.0
    assert row_a_cutoff["audit_qualified_or_gc_count_8q"] == 1.0


def test_warning_interval_open_close_reentry_and_same_day_resolution() -> None:
    """Warning intervals open on ENTRY, close on RESOLUTION [entry, res), reopen on 2nd ENTRY."""
    t1 = date(2021, 4, 1)
    t2 = date(2022, 4, 1)
    t3 = date(2023, 4, 1)
    t4 = date(2024, 4, 1)

    events = _event_frame(
        [
            {
                "issuer_id": "AAA",
                "ticker": "AAA",
                "event_date": t1,
                "signal_type": "EXCHANGE_WARNING_ENTRY",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=AAA",
                "raw_headline": "AAA entry 1",
                "payload_sha256": _SHA_A,
            },
            {
                "issuer_id": "AAA",
                "ticker": "AAA",
                "event_date": t2,
                "signal_type": "EXCHANGE_WARNING_RESOLUTION",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=AAA",
                "raw_headline": "AAA resolution 1",
                "payload_sha256": _SHA_A,
            },
            {
                "issuer_id": "AAA",
                "ticker": "AAA",
                "event_date": t3,
                "signal_type": "EXCHANGE_WARNING_ENTRY",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=AAA",
                "raw_headline": "AAA entry 2",
                "payload_sha256": _SHA_A,
            },
            # Same-day ENTRY + RESOLUTION -> RESOLUTION closes deterministically (0.0)
            {
                "issuer_id": "SAME",
                "ticker": "SAME",
                "event_date": t4,
                "signal_type": "EXCHANGE_WARNING_ENTRY",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=SAME",
                "raw_headline": "SAME entry",
                "payload_sha256": _SHA_A,
            },
            {
                "issuer_id": "SAME",
                "ticker": "SAME",
                "event_date": t4,
                "signal_type": "EXCHANGE_WARNING_RESOLUTION",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=SAME",
                "raw_headline": "SAME resolution",
                "payload_sha256": _SHA_A,
            },
            # Orphan resolution with no prior entry stays 0.0
            {
                "issuer_id": "ORPHAN",
                "ticker": "ORPHAN",
                "event_date": t1,
                "signal_type": "EXCHANGE_WARNING_RESOLUTION",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=ORPHAN",
                "raw_headline": "ORPHAN resolution",
                "payload_sha256": _SHA_A,
            },
        ]
    )

    periods = pl.DataFrame(
        {
            "issuer_id": [
                "AAA",
                "AAA",
                "AAA",
                "AAA",
                "AAA",
                "AAA",
                "AAA",
                "SAME",
                "ORPHAN",
            ],
            "_period_available_at": [
                t1 - timedelta(days=1),
                t1,
                t2 - timedelta(days=1),
                t2,
                t3 - timedelta(days=1),
                t3,
                t3 + timedelta(days=90),
                t4,
                t1 + timedelta(days=30),
            ],
        }
    )

    out = attach_pit_disclosure_signals(periods, events)
    got = out["prior_warning_active_at_t"].to_list()
    assert got == [0.0, 1.0, 1.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.0]


def test_attach_pit_disclosure_signals_edge_cases_and_fail_closed_guards() -> None:
    """Fail-closed guards, null a_t handling, empty inputs, idempotency, and exact row-order preservation."""
    empty_events = _event_frame([])
    base_periods = pl.DataFrame(
        {
            "issuer_id": ["ZZZ", "AAA", "MMM", "AAA"],
            "row_tag": [10, 20, 30, 40],
            "_period_available_at": [
                date(2024, 4, 20),
                None,
                date(2023, 7, 20),
                date(2024, 4, 25),
            ],
        }
    )

    # 1. Post-distress_target guard
    with pytest.raises(ContractViolationError, match="build_distress_targets"):
        attach_pit_disclosure_signals(
            base_periods.with_columns(pl.lit(0).alias("distress_target")),
            empty_events,
        )

    # 2. Missing required period columns
    with pytest.raises(ContractViolationError, match="issuer_id"):
        attach_pit_disclosure_signals(
            pl.DataFrame({"_period_available_at": [date(2024, 1, 1)]}),
            empty_events,
        )

    # 3. Unknown signal_type rejected fail-closed even when periods is empty
    bad_events = _event_frame(
        [
            {
                "issuer_id": "AAA",
                "ticker": "AAA",
                "event_date": date(2024, 1, 1),
                "signal_type": "CONTROL",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=AAA",
                "raw_headline": "bad",
                "payload_sha256": _SHA_A,
            }
        ]
    )
    with pytest.raises(ContractViolationError, match="signal_type"):
        attach_pit_disclosure_signals(base_periods.head(0), bad_events)
    with pytest.raises(ContractViolationError, match="signal_type"):
        validate_leading_disclosure_events(bad_events)

    # 4. Missing leading_events columns rejected
    with pytest.raises(ContractViolationError, match="missing required columns"):
        validate_leading_disclosure_events(pl.DataFrame({"issuer_id": ["AAA"]}))

    # 5. Empty periods -> empty frame with all 5 Float64 columns
    empty_out = attach_pit_disclosure_signals(base_periods.head(0), empty_events)
    assert empty_out.height == 0
    for feat in DISCLOSURE_SIGNAL_FEATURES:
        assert empty_out.schema[feat] == pl.Float64

    # 6. Empty leading_events -> 0.0 for non-null a_t, None for null a_t, preserving exact order
    zero_out = attach_pit_disclosure_signals(base_periods, empty_events)
    assert zero_out["row_tag"].to_list() == [10, 20, 30, 40]
    for feat in DISCLOSURE_SIGNAL_FEATURES:
        assert zero_out.schema[feat] == pl.Float64
        assert zero_out[feat].to_list() == [0.0, None, 0.0, 0.0]

    # 7. Idempotent re-attachment & exact row-order preservation with active events
    active_events = _event_frame(
        [
            {
                "issuer_id": "AAA",
                "ticker": "AAA",
                "event_date": date(2024, 3, 1),
                "signal_type": "AUDITOR_CHANGE",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=AAA",
                "raw_headline": "AAA: Thay đổi đơn vị kiểm toán",
                "payload_sha256": _SHA_A,
            }
        ]
    )
    once = attach_pit_disclosure_signals(base_periods, active_events)
    twice = attach_pit_disclosure_signals(once, active_events)
    assert_frame_equal(once, twice)
    assert once["row_tag"].to_list() == [10, 20, 30, 40]
    assert once["auditor_change_count_8q"].to_list() == [0.0, None, 0.0, 1.0]


def test_load_leading_disclosure_events_from_raw_dir_and_summarize(
    tmp_path: Path,
) -> None:
    """Raw directory loader reuses Vietcap + CafeF parsers cleanly and excludes Mode B events."""
    with pytest.raises(ContractViolationError):
        load_leading_disclosure_events_from_raw_dir(tmp_path / "does_not_exist")

    vci_payload = json.dumps(
        {
            "successful": True,
            "data": {
                "totalPages": 1,
                "content": [
                    {
                        "newsTitle": "AAA: Quyết định đưa cổ phiếu vào diện cảnh báo",
                        "publicDate": "2023-04-05T10:00:00",
                    },
                    {
                        "newsTitle": "AAA: Kiểm toán từ chối đưa ra ý kiến trên BCTC năm 2022",
                        "publicDate": "2023-04-06T10:00:00",
                    },
                    {
                        "newsTitle": "AAA: Nghị quyết HĐQT về việc thay đổi đơn vị kiểm toán BCTC năm 2023",
                        "publicDate": "2023-06-10T10:00:00",
                    },
                ],
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    write_raw_receipt(tmp_path, "vietcap_iq/AAA_news_p0.json", vci_payload)

    cafef_html = (
        '<div id="divEvents"><ul>'
        '<li><span class="timeTitle">15/08/2023 14:00</span>'
        '<a href="/du-lieu/AAA/aaa-ra-khoi-canh-bao.chn" '
        'title="AAA: Quyết định đưa cổ phiếu ra khỏi diện cảnh báo">AAA</a></li>'
        '<li><span class="timeTitle">18/08/2023 09:00</span>'
        '<a href="/du-lieu/AAA/aaa-ktt.chn" '
        'title="AAA: CBTT Đơn từ nhiệm chức danh Kế toán trưởng">AAA</a></li>'
        "</ul></div>"
    ).encode("utf-8")
    write_raw_receipt(tmp_path, "cafef_events/AAA_events_p1.html", cafef_html)

    events = load_leading_disclosure_events_from_raw_dir(tmp_path)
    assert events.schema == LEADING_DISCLOSURE_EVENTS_SCHEMA
    assert set(events["signal_type"].to_list()) == {
        "EXCHANGE_WARNING_ENTRY",
        "AUDITOR_CHANGE",
        "EXCHANGE_WARNING_RESOLUTION",
        "KEY_EXEC_TURNOVER",
    }
    assert events.height == 4

    summary = summarize_leading_disclosure_events(events)
    assert summary["total_events"] == 4
    assert summary["unique_issuers"] == 1
    assert set(summary["by_signal_type"].keys()) == set(LEADING_SIGNAL_TYPES)
    assert summary["by_signal_type"]["EXCHANGE_WARNING_ENTRY"]["events"] == 1
    assert summary["by_signal_type"]["AUDIT_EXCEPT_FOR_OR_GC"]["events"] == 0


def test_e2e_pit_two_way_split_and_train_with_disclosure_leading_features() -> None:
    """E2E: build_pit_two_way_split attaches disclosure signals PIT-causally and trains 28-feat XGBoost."""
    from finintel.ml.supervised.temporal_split import build_pit_two_way_split
    from finintel.ml.supervised.train import (
        DISCLOSURE_LEADING_ABLATION_FEATURES,
        score_distress_model,
        train_distress_model,
    )
    from tests.real_financial import AS_OF, SOURCE, VN30_CORPORATES

    tickers = (
        *VN30_CORPORATES,
        "HBC",
        "HVN",
        "PVX",
        "TTF",
        "HNG",
        "POM",
        "QBS",
        "DLG",
        "NVL",
        "SMC",
        "SJF",
        "ITA",
        "OGC",
        "HAG",
        "AAM",
        "AAT",
    )
    facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(pl.col("issuer_id").is_in(tickers) & (pl.col("fiscal_year") >= 2018))
        .collect()
    )
    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(tickers)
    )
    regulatory_events = pl.read_parquet(
        SOURCE / "regulatory_ledger/regulatory_events.parquet"
    )
    issuer_ids = sorted(issuers["issuer_id"].to_list())

    # Inject leading disclosure signals across issuers: some before test_start (2024-01-01)
    # and some strictly after test_start (must NOT leak into train fold!).
    ev_rows: list[dict[str, Any]] = []
    for idx, iss in enumerate(issuer_ids):
        if idx % 3 == 0:
            ev_rows.append(
                {
                    "issuer_id": iss,
                    "ticker": iss,
                    "event_date": date(2020, 4, 15),
                    "signal_type": "EXCHANGE_WARNING_ENTRY",
                    "source_provider": "vietcap_iq",
                    "source_url": f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={iss}",
                    "raw_headline": f"{iss}: Quyết định đưa cổ phiếu vào diện cảnh báo",
                    "payload_sha256": _SHA_A,
                }
            )
            ev_rows.append(
                {
                    "issuer_id": iss,
                    "ticker": iss,
                    "event_date": date(2021, 5, 1),
                    "signal_type": "FILING_EXTENSION_OR_REMINDER",
                    "source_provider": "vietcap_iq",
                    "source_url": f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={iss}",
                    "raw_headline": f"{iss}: Nhắc nhở chậm nộp BCTC kiểm toán năm 2020",
                    "payload_sha256": _SHA_A,
                }
            )
        if idx % 4 == 0:
            ev_rows.append(
                {
                    "issuer_id": iss,
                    "ticker": iss,
                    "event_date": date(2021, 6, 15),
                    "signal_type": "AUDITOR_CHANGE",
                    "source_provider": "vietcap_iq",
                    "source_url": f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={iss}",
                    "raw_headline": f"{iss}: Thay đổi đơn vị kiểm toán BCTC năm 2021",
                    "payload_sha256": _SHA_A,
                }
            )
            ev_rows.append(
                {
                    "issuer_id": iss,
                    "ticker": iss,
                    "event_date": date(2022, 3, 10),
                    "signal_type": "KEY_EXEC_TURNOVER",
                    "source_provider": "vietcap_iq",
                    "source_url": f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={iss}",
                    "raw_headline": f"{iss}: Đơn từ nhiệm chức danh Kế toán trưởng",
                    "payload_sha256": _SHA_A,
                }
            )
    leading_pre = _event_frame(ev_rows)
    leading_with_future = pl.concat(
        [
            leading_pre,
            _event_frame(
                [
                    {
                        "issuer_id": issuer_ids[0],
                        "ticker": issuer_ids[0],
                        "event_date": date(2024, 6, 1),
                        "signal_type": "AUDIT_EXCEPT_FOR_OR_GC",
                        "source_provider": "vietcap_iq",
                        "source_url": f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={issuer_ids[0]}",
                        "raw_headline": f"{issuer_ids[0]}: Ý kiến ngoại trừ của kiểm toán",
                        "payload_sha256": _SHA_A,
                    }
                ]
            ),
        ],
        how="vertical",
    )

    test_start = date(2024, 1, 1)
    splits_pre = build_pit_two_way_split(
        facts,
        issuers,
        test_start=test_start,
        as_of=AS_OF,
        require_exact_filing=False,
        regulatory_events=regulatory_events,
        leading_disclosure_events=leading_pre,
    )
    splits_fut = build_pit_two_way_split(
        facts,
        issuers,
        test_start=test_start,
        as_of=AS_OF,
        require_exact_filing=False,
        regulatory_events=regulatory_events,
        leading_disclosure_events=leading_with_future,
    )

    # Future event after test_start leaves train fold bit-for-bit invariant
    assert_frame_equal(splits_pre["train"], splits_fut["train"])
    for feat in DISCLOSURE_SIGNAL_FEATURES:
        assert feat in splits_fut["train"].columns
        assert feat in splits_fut["test"].columns

    # Train & score 28-feature DISCLOSURE_LEADING_ABLATION_FEATURES model end-to-end
    assert len(DISCLOSURE_LEADING_ABLATION_FEATURES) == 28
    trained = train_distress_model(
        splits_fut["train"],
        None,
        features=DISCLOSURE_LEADING_ABLATION_FEATURES,
        min_unique_positive_issuers=2,
    )
    assert trained.preprocessor.features == DISCLOSURE_LEADING_ABLATION_FEATURES
    scored = score_distress_model(trained, splits_fut["test"])
    assert scored.height == splits_fut["test"].height
    assert scored["calibrated_distress_prob"].null_count() == 0


def test_temporal_split_precomputed_merton_only_disclosure_parity() -> None:
    """Precomputed Merton-only scored frame must re-materialize so disclosure signals run before Merton DTD."""
    from finintel.analytics.intermediates import prepare_periods
    from finintel.analytics.merton_dtd import attach_merton_dtd_to_periods
    from finintel.analytics.ratios import calculate_ratios
    from finintel.ml.classical_scores import add_classical_scores
    from finintel.ml.supervised.temporal_split import build_pit_two_way_split
    from tests.real_financial import AS_OF, SOURCE

    tickers = ("FPT", "VNM", "HAG", "HVN", "HBC", "HPG")
    facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(pl.col("issuer_id").is_in(tickers) & (pl.col("fiscal_year") >= 2022))
        .collect()
    )
    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(tickers)
    )
    reg_events = pl.read_parquet(SOURCE / "regulatory_ledger/regulatory_events.parquet")
    prices = (
        pl.scan_parquet(SOURCE / "market_prices/market_prices.parquet")
        .filter(pl.col("issuer_id").is_in(tickers))
        .collect()
    )

    scored_as_of = add_classical_scores(
        calculate_ratios(
            prepare_periods(facts, issuers, as_of=AS_OF, include_ml_inputs=True)
        )
    )
    scored_merton_only = attach_merton_dtd_to_periods(
        scored_as_of, prices, financial_facts=facts, as_of=AS_OF
    )
    assert "merton_dtd" in scored_merton_only.columns
    assert not set(DISCLOSURE_SIGNAL_FEATURES).issubset(scored_merton_only.columns)

    # Find a weekend/holiday _period_available_at in 2024 whose merton_effective_trade_date
    # advances past _period_available_at (keeping _period_available_at immutable), and place
    # a disclosure event on that forward trade date (strictly AFTER original a_t!).
    orig_dates = scored_as_of.filter(
        (pl.col("statement_scope") == "CONSOLIDATED")
        & (pl.col("period_type") == "QUARTER")
        & (pl.col("period_end_date") >= date(2024, 1, 1))
    ).select(
        "issuer_id", "period_end_date", pl.col("_period_available_at").alias("orig_a_t")
    )
    merton_dates = scored_merton_only.filter(
        (pl.col("statement_scope") == "CONSOLIDATED")
        & (pl.col("period_type") == "QUARTER")
        & (pl.col("period_end_date") >= date(2024, 1, 1))
    ).select(
        "issuer_id",
        "period_end_date",
        pl.col("_period_available_at").alias("merton_preserved_a_t"),
        pl.col("merton_effective_trade_date").alias("merton_a_t"),
    )
    joined_dates = orig_dates.join(
        merton_dates, on=["issuer_id", "period_end_date"], how="inner"
    )
    assert (
        joined_dates["merton_preserved_a_t"].to_list()
        == joined_dates["orig_a_t"].to_list()
    )
    shifted = joined_dates.filter(pl.col("merton_a_t") > pl.col("orig_a_t"))
    assert shifted.height > 0, "Expected at least one weekend/holiday shifted filing"
    sample_shift = shifted.row(0, named=True)
    # Place event on merton_a_t (> orig_a_t): fresh run MUST NOT see it on that row!
    boundary_events = _event_frame(
        [
            {
                "issuer_id": str(sample_shift["issuer_id"]),
                "ticker": str(sample_shift["issuer_id"]),
                "event_date": sample_shift["merton_a_t"],
                "signal_type": "EXCHANGE_WARNING_ENTRY",
                "source_provider": "vietcap_iq",
                "source_url": f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={sample_shift['issuer_id']}",
                "raw_headline": "Boundary warning entry",
                "payload_sha256": _SHA_A,
            }
        ]
    )

    fresh = build_pit_two_way_split(
        facts,
        issuers,
        test_start=date(2024, 1, 1),
        test_end=None,
        as_of=AS_OF,
        require_exact_filing=False,
        regulatory_events=reg_events,
        precomputed_as_of_scored=None,
        market_prices=prices,
        leading_disclosure_events=boundary_events,
    )
    with_pre = build_pit_two_way_split(
        facts,
        issuers,
        test_start=date(2024, 1, 1),
        test_end=None,
        as_of=AS_OF,
        require_exact_filing=False,
        regulatory_events=reg_events,
        precomputed_as_of_scored=scored_merton_only,
        market_prices=prices,
        leading_disclosure_events=boundary_events,
    )
    key_and_sigs = ("issuer_id", "period_end_date", *DISCLOSURE_SIGNAL_FEATURES)
    assert_frame_equal(
        fresh["test"].select(*key_and_sigs).sort(["issuer_id", "period_end_date"]),
        with_pre["test"].select(*key_and_sigs).sort(["issuer_id", "period_end_date"]),
    )


def test_run_ml_eval_685_disclosure_cli_and_markdown_rendering() -> None:
    """run_ml_eval_685 CLI accepts --leading-disclosure-events-path and renders counts cleanly."""
    import scripts.run_ml_eval_685 as eval_mod

    default_args = eval_mod._parse_args([])
    assert default_args.leading_disclosure_events_path is None

    custom_args = eval_mod._parse_args(
        ["--leading-disclosure-events-path", "sandbox/leading.parquet"]
    )
    assert custom_args.leading_disclosure_events_path == Path("sandbox/leading.parquet")

    # Minimal valid summary matching render_report_markdown's contract
    tiers_ok = [
        {
            "risk_tier": f"R{i}",
            "count": 100,
            "positive_count": i,
            "empirical_event_rate": 0.01 * i,
        }
        for i in range(1, 6)
    ]
    m_ok = {
        "roc_auc": 0.78,
        "pr_auc": 0.22,
        "brier_score": 0.04,
        "brier_skill_score": 0.10,
        "f2_score": 0.40,
        "recall_at_top_5_percent": 0.28,
        "recall_at_top_10_percent": 0.46,
    }
    boot_ok = {
        m: {
            "point": dict(m_ok),
            "ci95": {
                "roc_auc": [0.72, 0.84],
                "pr_auc": [0.16, 0.28],
                "brier_skill_score": [0.05, 0.15],
                "f2_score": [0.35, 0.45],
            },
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    yr_sum = {
        m: {
            "roc_auc": {"mean": 0.78, "std": 0.03},
            "pr_auc": {"mean": 0.22, "std": 0.04},
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    wf_stub = {
        "evaluated_years": [2022, 2023, 2024, 2025],
        "skipped_years": [2021],
        "skipped_year_reasons": {"2021": "insufficient history"},
        "per_year": {},
        "yearly_summary_all_oos": yr_sum,
        "yearly_summary_true_unseen": yr_sum,
        "pooled_oos_cluster_bootstrap": boot_ok,
        "pooled_true_unseen_cluster_bootstrap": boot_ok,
        "pooled_oos_risk_tier_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
    }
    psi_ok = {
        "base_rows": 100,
        "target_rows": 50,
        "max_feature_psi": 0.05,
        "overall_status": "GREEN",
        "features": {},
        "score_psi": {"psi": 0.02, "r4_r5_share_delta": 0.01},
    }
    base_summary: dict[str, Any] = {
        "run_id": "test_run",
        "model_version": "xgboost-layer4b-v3",
        "code_commit_sha": "abcdef123456",
        "generated_at": "2026-12-05T00:00:00Z",
        "as_of": "2026-11-22",
        "issuers_count": 10,
        "exchange_counts": {"HOSE": 10},
        "facts_raw_rows": 100,
        "stub_harmonized_rows": 0,
        "qg1_clean_facts": 100,
        "qg1_critical_issuers": 0,
        "qg1_critical_ratio": 0.0,
        "reg_events_count": 5,
        "reg_positive_issuers": 2,
        "reg_provenance_complete": True,
        "industry_snapshot_backdated_count": 0,
        "onset_by_year": [],
        "walk_forward_exact": wf_stub,
        "walk_forward_expanded": wf_stub,
        "walk_forward_mode_a": wf_stub,
        "psi_exact": psi_ok,
        "psi_expanded": psi_ok,
        "production_oof_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "reliability_exact_2022_2025": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "case_studies": [],
        "walk_forward_t25_ablations": {
            "disclosure_leading": {
                "features": list(DISCLOSURE_SIGNAL_FEATURES),
                "pooled_oos_cluster_bootstrap": {
                    "XGBoost": {
                        "point": {"pr_auc": 0.2350},
                        "ci95": {"pr_auc": [0.1800, 0.2950]},
                    }
                },
                "paired_delta_pr_auc_vs_base_xgb": {
                    "point": 0.0172,
                    "ci95": [0.0020, 0.0320],
                },
            }
        },
        "leading_disclosure_event_counts": {
            "total_events": 120,
            "unique_issuers": 45,
            "by_signal_type": {
                sig: {"events": 20, "unique_issuers": 10}
                for sig in sorted(LEADING_SIGNAL_TYPES)
            },
        },
    }
    md = eval_mod.render_report_markdown(base_summary)
    assert "`disclosure_leading`" in md
    assert "PASS (improves)" in md
    assert "EXCHANGE_WARNING_ENTRY" in md
    assert "AUDIT_EXCEPT_FOR_OR_GC" in md

    # Backward-compatible when leading_disclosure_event_counts is absent
    summary_no_disc = {
        k: v for k, v in base_summary.items() if k != "leading_disclosure_event_counts"
    }
    md_no_disc = eval_mod.render_report_markdown(summary_no_disc)
    assert "### 9.2." not in md_no_disc


def test_fix_round1_f1_mode_b_session_limits_and_audit_remediation_excluded() -> None:
    """Fix Round 1 (F1 / C1 / M2 / M3): reject Mode B session-limit paraphrases, audit remediation & mixed DISCLAIMER/ADVERSE."""
    blocked_cands = [
        # 5 real 685-universe C1 Mode B leaks
        _cand(
            "VFG",
            date(2023, 1, 19),
            "VFG: CBTT về việc khắc phục diện kiểm soát do có ý kiến ngoại trừ",
        ),
        _cand(
            "LHG",
            date(2022, 10, 18),
            "Cổ phiếu Long Hậu (LHG) chỉ được giao dịch phiên chiều từ ngày 24/10 do chậm nộp báo cáo tài chính soát xét bán niên năm 2022",
        ),
        _cand(
            "DGC",
            date(2026, 5, 20),
            "Cổ phiếu Hoá chất Đức Giang (DGC) chỉ giao dịch phiên chiều do chậm nộp Báo cáo kiểm toán năm 2025",
        ),
        _cand(
            "PAT",
            date(2026, 6, 9),
            "Cổ phiếu Apatit Việt Nam (PAT) chỉ được giao dịch phiên thứ Sáu hàng tuần do chậm nộp Báo cáo kiểm toán năm 2025",
        ),
        _cand(
            "HNG",
            date(2020, 4, 20),
            "HAGL Agrico (HNG): Cổ phiếu bị đưa vào diện cảnh báo, chỉ được giao dịch nửa phiên từ ngày 23/4",
        ),
        # Mixed DISCLAIMER/ADVERSE headlines also carrying audit/non-audit leading triggers (kills deletion of _AUDIT_DISCLAIMER_RE/_AUDIT_ADVERSE_RE)
        _cand(
            "MIX1",
            date(2023, 4, 2),
            "MIX1: Giải trình việc kiểm toán từ chối đưa ra ý kiến và thay đổi đơn vị kiểm toán năm 2023",
        ),
        _cand(
            "MIX2",
            date(2023, 4, 3),
            "MIX2: Giải trình ý kiến kiểm toán trái ngược và đơn từ nhiệm Kế toán trưởng",
        ),
        _cand(
            "MIX3",
            date(2023, 4, 4),
            "MIX3: Kiểm toán từ chối cho ý kiến, nêu ý kiến ngoại trừ và nghi ngờ khả năng hoạt động liên tục",
        ),
        _cand(
            "MIX4",
            date(2023, 4, 5),
            "MIX4: Ý kiến kiểm toán trái ngược kèm nghi ngờ khả năng hoạt động liên tục",
        ),
        # Audit remediation repeat commentary (M3)
        _cand(
            "OGC",
            date(2020, 5, 8),
            "Ocean Group nêu phuơng án khắc phục ý kiến ngoại trừ và nhấn mạnh của kiểm toán",
        ),
        _cand(
            "OGC",
            date(2021, 4, 19),
            "OGC: Phương án khắc phục ý kiến ngoại trừ của kiểm toán",
        ),
        _cand(
            "BNA",
            date(2024, 9, 4),
            "BNA: Báo cáo tình hình thực hiện khắc phục ý kiến ngoại trừ báo cáo tài chính kiểm toán năm 2023 hàng quý",
        ),
    ]
    blocked_out = extract_leading_disclosure_events(blocked_cands)
    assert blocked_out.is_empty(), (
        f"Expected 0 extracted rows for F1 blocked cases, got: {blocked_out.to_dicts()}"
    )

    # Genuine going-concern headline mentioning prior loss recovery MUST still match
    smc_true = _cand(
        "SMC",
        date(2026, 4, 1),
        "SMC đã khắc phục được lỗ lũy kế nhưng vẫn bị kiểm toán nghi ngờ khả năng hoạt động liên tục",
    )
    smc_out = extract_leading_disclosure_events([smc_true])
    assert smc_out.height == 1
    assert smc_out.row(0, named=True)["signal_type"] == "AUDIT_EXCEPT_FOR_OR_GC"


def test_fix_round1_f2_warning_resolution_negation_proposal_and_maintenance() -> None:
    """Fix Round 1 (F2 / C2): negated/proposal/maintenance warning headlines never falsely close prior_warning_active_at_t."""
    cands = [
        # Same-day tie: official maintenance ENTRY + negated press headline -> ENTRY must stay 1.0!
        _cand(
            "HNG",
            date(2019, 9, 11),
            "HNG: Tiếp tục duy trì diện cảnh báo đối với cổ phiếu HNG",
        ),
        _cand(
            "HNG",
            date(2019, 9, 11),
            "Cặp đôi cổ phiếu của bầu Đức vẫn chưa thoát khỏi diện cảnh báo",
        ),
        _cand(
            "LAF",
            date(2018, 8, 15),
            "LAF: Giữ nguyên diện bị cảnh báo đối với cổ phiếu LAF",
        ),
        _cand(
            "LAF",
            date(2018, 8, 15),
            "Cổ phiếu LAF chưa thoát khỏi diện cảnh báo",
        ),
        _cand(
            "YEG",
            date(2020, 8, 19),
            "YEG: Tiếp tục duy trì diện cảnh báo đối với cổ phiếu YEG",
        ),
        _cand(
            "YEG",
            date(2020, 8, 19),
            "Cổ phiếu Yeah1 chưa thể ra khỏi diện cảnh báo sau kiểm toán",
        ),
        # Composite maintenance + removal clause -> must fall through to ENTRY (NOT RESOLUTION)
        _cand(
            "JVC",
            date(2019, 7, 19),
            "JVC: Thông báo về việc duy trì diện cảnh báo do lỗ lỹ kế và Quyết định đưa cổ phiếu ra khỏi diện cảnh báo",
        ),
        _cand(
            "JVC",
            date(2019, 7, 22),
            "Cổ phiếu JVC vẫn chưa thoát diện cảnh báo sau soát xét",
        ),
        # Proposals & solution commentary -> must emit NOTHING
        _cand(
            "CKG",
            date(2024, 9, 20),
            "CKG: Công văn đề xuất HOSE đưa cổ phiếu ra khỏi diện cảnh báo và kiểm soát",
        ),
        _cand(
            "NVL",
            date(2023, 10, 30),
            "NVL: Biện pháp nguyên nhân và đề xuất đưa cổ phiếu NVL ra khỏi diện cảnh báo",
        ),
        _cand(
            "TNI",
            date(2025, 10, 13),
            "TNI: Công văn nêu các giải pháp đưa cổ phiếu thoát khỏi tình trạng bị cảnh báo",
        ),
    ]
    extracted = extract_leading_disclosure_events(cands)
    res_rows = extracted.filter(pl.col("signal_type") == "EXCHANGE_WARNING_RESOLUTION")
    assert res_rows.is_empty(), (
        f"False EXCHANGE_WARNING_RESOLUTION emitted: {res_rows.to_dicts()}"
    )
    got_entries = {
        (r["issuer_id"], r["event_date"])
        for r in extracted.filter(
            pl.col("signal_type") == "EXCHANGE_WARNING_ENTRY"
        ).to_dicts()
    }
    assert got_entries == {
        ("HNG", date(2019, 9, 11)),
        ("LAF", date(2018, 8, 15)),
        ("YEG", date(2020, 8, 19)),
        ("JVC", date(2019, 7, 19)),
    }
    # Verify prior_warning_active_at_t stays 1.0 for HNG/LAF/YEG/JVC after those dates
    periods = pl.DataFrame(
        {
            "issuer_id": ["HNG", "LAF", "YEG", "JVC", "CKG", "NVL", "TNI"],
            "_period_available_at": [
                date(2019, 10, 30),
                date(2019, 4, 1),
                date(2021, 4, 1),
                date(2019, 10, 30),
                date(2024, 10, 30),
                date(2023, 11, 1),
                date(2025, 11, 1),
            ],
        }
    )
    attached = attach_pit_disclosure_signals(periods, extracted)
    assert attached["prior_warning_active_at_t"].to_list() == [
        1.0,
        1.0,
        1.0,
        1.0,
        0.0,
        0.0,
        0.0,
    ]


def test_fix_round1_f4_exec_turnover_and_filing_extension_fp_hardening() -> None:
    """Fix Round 1 (F4 / I2 / A-M1): block deputy space/dot forms, role-swapped appointments, rejected resignations, branch managers & warning-exit filing FP."""
    exec_fps = [
        _cand("PET", date(2024, 6, 18), "P. TGĐ PET xin từ nhiệm"),
        _cand("PET", date(2024, 6, 19), "P. Tổng Giám đốc PET xin từ nhiệm"),
        _cand("PET", date(2024, 6, 20), "P. Chủ tịch HĐQT PET xin từ nhiệm"),
        _cand(
            "AST", date(2020, 12, 31), "AST: Nghị quyết HĐQT về việc miễn nhiệm Phó.TGĐ"
        ),
        _cand(
            "SMC",
            date(2019, 9, 30),
            "SMC: Nghị quyết HĐQT về việc miễn nhiệm thành viên HĐQT , đồng thời bổ nhiệm TGĐ",
        ),
        _cand(
            "CRE",
            date(2022, 10, 21),
            "CRE: Nghị quyết HĐQT về việc bầu Chủ tịch HĐQT và thôi giữ chức vụ Phó TGĐ",
        ),
        _cand(
            "TLH",
            date(2021, 6, 1),
            "TLH: Nghị quyết HĐQT về việc không chấp thuận đơn từ nhiệm Tổng Giám đốc",
        ),
        _cand(
            "POM",
            date(2023, 3, 10),
            "POM: Quyết định của HĐQT về việc miễn nhiệm Tổng giám đốc chi nhánh",
        ),
        _cand(
            "VNY",
            date(2023, 1, 19),
            "VNY: Thông báo miễn nhiệm Kế toán trưởng Chi nhánh Đà Nẵng",
        ),
    ]
    out_exec_fps = extract_leading_disclosure_events(exec_fps)
    assert out_exec_fps.is_empty(), (
        f"Unexpected exec-turnover FP: {out_exec_fps.to_dicts()}"
    )

    # Genuine comma-paired dismissal+appointment of Chief Accountant still matches
    dgw_true = _cand(
        "DGW",
        date(2020, 4, 3),
        "DGW: Nghị quyết HĐQT về việc miễn nhiệm, bổ nhiệm Kế toán trưởng vả bổ nhiệm Trưởng phòng Kế toán",
    )
    dgw_out = extract_leading_disclosure_events([dgw_true])
    assert dgw_out.height == 1
    assert dgw_out.row(0, named=True)["signal_type"] == "KEY_EXEC_TURNOVER"

    # VMD warning-exit remediation must emit EXCHANGE_WARNING_RESOLUTION only, NOT FILING_EXTENSION_OR_REMINDER
    vmd = _cand(
        "VMD",
        date(2024, 4, 3),
        "VMD: Quyết định đưa cổ phiếu ra khỏi diện cảnh báo do khắc phục chậm nộp BCTC",
    )
    vmd_out = extract_leading_disclosure_events([vmd])
    assert vmd_out["signal_type"].to_list() == ["EXCHANGE_WARNING_RESOLUTION"]


def test_fix_round1_f5_normalization_null_issuer_temp_col_and_as_of_exact_boundary(
    tmp_path: Path,
) -> None:
    """Fix Round 1 (F5 / I3 / I4a / M1 / M4): whitespace stripping, lowercase map keys, null issuer -> None, temp col collision, unparseable date & exact as_of boundary."""
    # 1. Unparseable event_date raises ContractViolationError (not raw Polars InvalidOperationError)
    bad_date_df = pl.DataFrame(
        {
            "issuer_id": ["AAA"],
            "event_date": ["not-a-valid-date"],
            "signal_type": ["AUDITOR_CHANGE"],
        }
    )
    with pytest.raises(ContractViolationError, match="event_date"):
        validate_leading_disclosure_events(bad_date_df)

    # 2. Whitespace issuer_id in leading_events & periods matches cleanly; event ON as_of included (kills <= -> <)
    as_of_exact = date(2024, 4, 29)
    padded_events = pl.DataFrame(
        {
            "issuer_id": [" AAA ", "AAA"],
            "event_date": [as_of_exact, as_of_exact + timedelta(days=1)],
            "signal_type": ["AUDITOR_CHANGE", "AUDITOR_CHANGE"],
        }
    )
    validated_padded = validate_leading_disclosure_events(padded_events)
    assert validated_padded["issuer_id"].to_list() == ["AAA", "AAA"]

    # Include caller column '__disc_row_idx' + null/blank issuer_id rows
    periods_edge = pl.DataFrame(
        {
            "issuer_id": ["  AAA  ", None, "   "],
            "__disc_row_idx": [999, 888, 777],
            "_period_available_at": [
                date(2024, 4, 30),
                date(2024, 4, 30),
                date(2024, 4, 30),
            ],
        }
    )
    attached = attach_pit_disclosure_signals(
        periods_edge, padded_events, as_of=as_of_exact
    )
    assert attached["__disc_row_idx"].to_list() == [999, 888, 777]
    # Event ON as_of_exact is included (= 1.0); event on as_of_exact + 1d excluded; null/blank issuer -> None
    assert attached["auditor_change_count_8q"].to_list() == [1.0, None, None]
    assert attached["prior_warning_active_at_t"].to_list() == [0.0, None, None]

    # Empty events must ALSO emit None (not 0.0) for null/blank issuer_id
    attached_empty = attach_pit_disclosure_signals(periods_edge, _event_frame([]))
    assert attached_empty["__disc_row_idx"].to_list() == [999, 888, 777]
    assert attached_empty["prior_warning_active_at_t"].to_list() == [0.0, None, None]

    # 3. Lowercase/padded issuer_id_by_ticker keys normalize cleanly in raw loader
    vci_payload = json.dumps(
        {
            "successful": True,
            "data": {
                "totalPages": 1,
                "content": [
                    {
                        "newsTitle": "AAA: Quyết định đưa cổ phiếu vào diện cảnh báo",
                        "publicDate": "2023-04-05T10:00:00",
                    }
                ],
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    write_raw_receipt(tmp_path, "vietcap_iq/AAA_news_p0.json", vci_payload)
    loaded = load_leading_disclosure_events_from_raw_dir(
        tmp_path, issuer_id_by_ticker={" aaa ": " VN:AAA "}
    )
    assert loaded.height == 1
    assert loaded.row(0, named=True)["issuer_id"] == "VN:AAA"


def test_fix_round1_f3_run_ml_eval_685_in_universe_as_of_filter_and_heading() -> None:
    """Fix Round 1 (F3 / I1 / A-M2 / M4): run_ml_eval_685 builds issuer map, filters in-universe & <= as_of, and titles Section 9."""
    import scripts.run_ml_eval_685 as eval_mod

    issuers = pl.DataFrame(
        {
            "issuer_id": ["VN:AAA", "VN:BBB"],
            "ticker": ["aaa", "BBB"],
            "exchange": ["HOSE", "HNX"],
        }
    )
    id_map = eval_mod._build_issuer_id_by_ticker(issuers)
    assert id_map == {"AAA": "VN:AAA", "BBB": "VN:BBB"}

    events = _event_frame(
        [
            {
                "issuer_id": "VN:AAA",
                "ticker": "AAA",
                "event_date": date(2024, 5, 1),
                "signal_type": "EXCHANGE_WARNING_ENTRY",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=AAA",
                "raw_headline": "in-universe <= as_of",
                "payload_sha256": _SHA_A,
            },
            {
                "issuer_id": "VN:AAA",
                "ticker": "AAA",
                "event_date": date(2026, 12, 1),
                "signal_type": "AUDITOR_CHANGE",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=AAA",
                "raw_headline": "in-universe > as_of",
                "payload_sha256": _SHA_A,
            },
            {
                "issuer_id": "VN:OUTSIDE",
                "ticker": "OUTSIDE",
                "event_date": date(2024, 5, 1),
                "signal_type": "EXCHANGE_WARNING_ENTRY",
                "source_provider": "vietcap_iq",
                "source_url": "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=OUTSIDE",
                "raw_headline": "out-of-universe",
                "payload_sha256": _SHA_A,
            },
        ]
    )
    filtered = eval_mod._filter_leading_disclosure_events_for_universe(
        events, issuers, as_of=date(2026, 11, 22)
    )
    assert filtered.height == 1
    assert filtered["issuer_id"].to_list() == ["VN:AAA"]
    assert filtered["event_date"].to_list() == [date(2024, 5, 1)]

    # Verify Section 9 heading includes DISCLOSURE-LEADING
    import inspect

    render_src = inspect.getsource(eval_mod.render_report_markdown)
    assert "DISCLOSURE-LEADING" in render_src
