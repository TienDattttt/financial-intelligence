"""Security Audit Group 3 tests for issuer metadata sanitization in issuer_bootstrap."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
import json
from pathlib import Path
from typing import Any, cast

import polars as pl
import pytest

from finintel.exceptions import ContractViolationError
from finintel.ingestion import issuer_bootstrap
from finintel.ingestion.issuer_bootstrap import bootstrap_issuer_reference
from finintel.pipeline.state_store import StateStore


class _StubStateStore:
    def initialize(self) -> None:
        return None

    def acquire_host_pacing_slot(
        self, host: str, *, min_interval_seconds: float
    ) -> None:
        del host, min_interval_seconds


def _stub_state() -> StateStore:
    return cast(StateStore, _StubStateStore())


def test_bootstrap_issuer_reference_strips_html_tags_angle_brackets_and_control_chars(
    tmp_path: Path,
) -> None:
    """Archived FHSC catalog metadata is stripped of HTML tags, angle brackets, and ASCII control chars."""
    catalog_path = tmp_path / "fhsc_malicious_catalog.json"
    catalog_payload = {
        "tickers": {
            "DUM1": {
                "ticker": "DUM1",
                "exchange": "HOSE",
                "company_name_vn": (
                    'Cổ phiếu DUM1 - CTCP <span data-audit-marker="company">DummyCo</span> '
                    "<img src=x onerror=alert(1)>"
                ),
                "icb_code_level2": "real-estate",
                "icb_name_level2": (
                    'Ngành <span data-audit-marker="sector">DummySec</span>\x00\x07\x1f\x7f'
                ),
                "icb_code_level3": "real-estate-services",
                "icb_name_level3": (
                    "Nhóm <<script>evil</script>> Xây dựng & Đầu tư \"Thăng Long\" 'A'"
                ),
            },
            "DUM2": {
                "ticker": "DUM2",
                "exchange": "HNX",
                "company_name_vn": "CTCP <img src=x onerror=alert(1)",
                "icb_code_level2": "industrials",
                "icb_name_level2": "Công nghiệp\r\nChế tạo\tNặng",
                "icb_code_level3": "heavy-machinery",
                "icb_name_level3": "Máy móc > Thiết bị < Công nghiệp",
            },
        }
    }
    catalog_path.write_text(
        json.dumps(catalog_payload, ensure_ascii=False), encoding="utf-8"
    )

    output_path = tmp_path / "curated" / "issuers.parquet"
    seeded = bootstrap_issuer_reference(
        output_path,
        tickers=("DUM1", "DUM2"),
        state=_stub_state(),
        archived_catalog=catalog_path,
        archive_as_of=date(2026, 3, 31),
    )

    assert seeded == ("DUM1", "DUM2")
    df = pl.read_parquet(output_path).sort("ticker")
    rows = df.to_dicts()
    assert len(rows) == 2

    dum1, dum2 = rows[0], rows[1]
    assert dum1["company_name_vn"] == "Cổ phiếu DUM1 - CTCP DummyCo"
    assert dum1["icb_name_level2"] == "Ngành DummySec"
    assert dum1["icb_name_level3"] == "Nhóm Xây dựng & Đầu tư \"Thăng Long\" 'A'"

    assert dum2["company_name_vn"] == "CTCP img src=x onerror=alert(1)"
    assert dum2["icb_name_level2"] == "Công nghiệp Chế tạo Nặng"
    assert dum2["icb_name_level3"] == "Máy móc Thiết bị Công nghiệp"

    for row in rows:
        for field in ("company_name_vn", "icb_name_level2", "icb_name_level3"):
            val = str(row[field])
            assert "<" not in val
            assert ">" not in val
            assert all(ord(ch) >= 0x20 and ord(ch) != 0x7F for ch in val)


def test_bootstrap_issuer_reference_rejects_html_only_empty_metadata(
    tmp_path: Path,
) -> None:
    """Metadata consisting solely of HTML tags fails closed with ContractViolationError."""
    catalog_path = tmp_path / "fhsc_empty_after_strip.json"
    catalog_payload = {
        "tickers": {
            "DUM1": {
                "ticker": "DUM1",
                "exchange": "HOSE",
                "company_name_vn": "<img src=x onerror=alert(1)>",
                "icb_code_level2": "real-estate",
                "icb_name_level2": "Bất động sản",
                "icb_code_level3": "real-estate-services",
                "icb_name_level3": "Dịch vụ BĐS",
            }
        }
    }
    catalog_path.write_text(
        json.dumps(catalog_payload, ensure_ascii=False), encoding="utf-8"
    )

    with pytest.raises(ContractViolationError):
        bootstrap_issuer_reference(
            tmp_path / "curated" / "issuers.parquet",
            tickers=("DUM1",),
            state=_stub_state(),
            archived_catalog=catalog_path,
            archive_as_of=date(2026, 3, 31),
        )


def test_bootstrap_issuer_reference_sanitizes_live_fhsc_download_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live FHSC download path (<= 5 tickers profile/listing) also strips HTML and control chars."""

    class _FakeEnvelope:
        def __init__(self, body: dict[str, Any]) -> None:
            self.body = body
            self.status_code = 200
            self.headers: dict[str, str] = {}

    class _FakeFhscSource:
        def raw(
            self, operation: str, *, only_page: int | None = None, **params: Any
        ) -> list[_FakeEnvelope]:
            del only_page, params
            if operation == "stocks/{symbol}/profile":
                return [
                    _FakeEnvelope(
                        {
                            "error_code": "0",
                            "data": {
                                "symbol": "DUM1",
                                "name_vn": (
                                    'CTCP <span data-audit-marker="live">LiveCo</span>\x00'
                                ),
                                "sector": [
                                    {
                                        "level": 1,
                                        "slug": "industrials",
                                        "name": "Công nghiệp <b>Nặng</b>",
                                    },
                                    {
                                        "level": 3,
                                        "slug": "industrial-engineering",
                                        "name": "Cơ khí <img src=x onerror=alert(1)> Chế tạo",
                                    },
                                ],
                            },
                        }
                    )
                ]
            if operation == "stocks/{symbol}/listing":
                return [
                    _FakeEnvelope(
                        {
                            "error_code": "0",
                            "data": {
                                "symbol": "DUM1",
                                "exchange": "HOSE",
                            },
                        }
                    )
                ]
            raise AssertionError(f"Unexpected FHSC operation: {operation}")

    @contextmanager
    def _fake_load_fhsc_source() -> Iterator[_FakeFhscSource]:
        yield _FakeFhscSource()

    monkeypatch.setattr(issuer_bootstrap, "load_fhsc_source", _fake_load_fhsc_source)
    monkeypatch.setattr(issuer_bootstrap, "fhsc_retried_rate_limit", lambda _env: False)

    output_path = tmp_path / "curated" / "issuers.parquet"
    seeded = bootstrap_issuer_reference(
        output_path,
        tickers=("DUM1",),
        state=_stub_state(),
    )

    assert seeded == ("DUM1",)
    row = pl.read_parquet(output_path).to_dicts()[0]
    assert row["company_name_vn"] == "CTCP LiveCo"
    assert row["icb_name_level2"] == "Công nghiệp Nặng"
    assert row["icb_name_level3"] == "Cơ khí Chế tạo"


def test_bootstrap_issuer_reference_preserves_archived_fhsc_catalog_compat(
    tmp_path: Path,
) -> None:
    """Real archived FHSC catalog (when present) continues to bootstrap FPT and VIC cleanly."""
    archive_path = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "live_fhsc_universe"
        / "fhsc_sector_catalog.json"
    )
    if not archive_path.is_file():
        return
    output_path = tmp_path / "curated" / "issuers.parquet"
    seeded = bootstrap_issuer_reference(
        output_path,
        tickers=("FPT", "VIC", "SHS"),
        state=_stub_state(),
        archived_catalog=archive_path,
        archive_as_of=date(2026, 11, 19),
    )
    assert seeded == ("FPT", "VIC")
    df = pl.read_parquet(output_path)
    assert set(df["ticker"]) == {"FPT", "VIC"}
