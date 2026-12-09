"""Unit tests for Group A remediation Task 8: A16, A17, and A18."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import tomllib
from typing import Any

import pytest

from finintel.analytics import build_analytics_tables
from finintel.domain.schemas import (
    AuditOpinion,
    AuditStatus,
    FilingMetadata,
    PeriodType,
    StatementScope,
    StatementType,
)
from finintel.normalization import map_restatement
from finintel.normalization.mapper import TaxonomyMapper
from finintel.pipeline.state_store import StateStore

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_has_archived_filing_on_or_after_uses_gte_date_comparison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FININTEL_APP_PG_DSN", "postgresql://u:p@127.0.0.1:5432/app")
    store = StateStore(data_root=tmp_path / "data")
    captured_sql: list[str] = []

    def _fake_one(query: str, params: tuple[Any, ...]) -> dict[str, int] | None:
        captured_sql.append(query)
        tk, iso_dt = params
        if tk == "HPG" and "2026-04-20" >= str(iso_dt):
            return {"hit": 1}
        return None

    monkeypatch.setattr(store, "table_exists", lambda _tbl: True)
    monkeypatch.setattr(store, "_one", _fake_one)

    assert store.has_archived_filing_on_or_after("HPG", date(2026, 4, 19)) is True
    assert store.has_archived_filing_on_or_after("HPG", date(2026, 4, 20)) is True
    assert store.has_archived_filing_on_or_after("HPG", date(2026, 4, 21)) is False
    assert any("LEFT(published_at, 10) >= %s" in q for q in captured_sql)


def test_tt99_code_21_maps_fhsc_slug_to_investment_property_disposal_gain_loss() -> (
    None
):
    mapper = TaxonomyMapper(REPO_ROOT / "config")
    tt99_filing = FilingMetadata(
        issuer_id="FPT",
        ticker_at_filing="FPT",
        statement_type=StatementType.INCOME_STATEMENT,
        statement_scope=StatementScope.CONSOLIDATED,
        period_type=PeriodType.QUARTER,
        fiscal_year=2026,
        fiscal_quarter=1,
        fiscal_year_start_date=date(2026, 1, 1),
        period_start_date=date(2026, 1, 1),
        period_end_date=date(2026, 3, 31),
        published_at=date(2026, 4, 20),
        audit_status=AuditStatus.UNAUDITED,
        audit_opinion=AuditOpinion.NOT_APPLICABLE,
    )
    mapped, unmapped = mapper.map_metrics(
        {"lailocuahoatdongbanthanhlybatdongsandautu": 12_500_000_000.0},
        tt99_filing,
        filing_id="f_tt99_q1",
        source_provider="fhsc",
    )
    assert unmapped.is_empty()
    assert mapped.height == 1
    assert mapped["metric_id"][0] == "IS_INVESTMENT_PROPERTY_DISPOSAL_GAIN_LOSS"
    assert mapped["value"][0] == 12_500_000_000.0


def test_pyproject_removes_dead_easyocr_group_and_packages_export_batch_facades() -> (
    None
):
    pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    pyproject = tomllib.loads(pyproject_text)
    dep_groups = pyproject.get("dependency-groups", {})
    assert "ocr" not in dep_groups
    assert "easyocr" not in pyproject_text
    assert callable(map_restatement)
    assert callable(build_analytics_tables)
