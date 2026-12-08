"""TDD unit tests for Phase 0 Wave 1B serving, repository cache opt-out, ports, and SSRF hardening."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import socket
import sys
import time
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import httpcore
import httpx
import polars as pl
import pytest

from finintel.exceptions import ContractViolationError
from finintel.ingestion import ssrf_guard
from finintel.serving import observability
from finintel.serving.queries import DashboardQueryService
from finintel.storage.repository import (
    _SNAPSHOT_TABLE_DATA_CACHE,
    ParquetRepository,
    clear_repository_caches,
)
from finintel.storage.schemas import RATIOS_TABLE

REPO_ROOT = Path(__file__).resolve().parents[2]


def _publish_minimal_snapshot(
    data_root: Path,
    *,
    monkeypatch: pytest.MonkeyPatch,
    snapshot_id: str = "snap_phase0_1b_001",
    include_tt99_cols: bool = False,
) -> tuple[Path, str]:
    monkeypatch.delenv("FININTEL_STATE_PG_DSN", raising=False)
    monkeypatch.delenv("FININTEL_APP_PG_DSN", raising=False)
    monkeypatch.delenv("FININTEL_DUCKLAKE_PG_DSN", raising=False)

    issuers = pl.DataFrame(
        {
            "issuer_id": ["FPT", "HPG"],
            "ticker": ["FPT", "HPG"],
            "exchange": ["HOSE", "HOSE"],
            "company_name_vn": ["Công ty Cổ phần FPT", "Tập đoàn Hòa Phát"],
            "accounting_regime": ["CORPORATE", "CORPORATE"],
            "icb_code_level2": ["9500", "1700"],
            "icb_name_level2": ["Công nghệ thông tin", "Tài nguyên cơ bản"],
            "icb_code_level3": ["9530", "1750"],
            "icb_name_level3": ["Phần mềm", "Kim loại"],
            "industry_snapshot_date": [date(2025, 1, 1), date(2025, 1, 1)],
            "delisted_date": [None, None],
        }
    )
    ratio_data: dict[str, list[object]] = {
        "issuer_id": ["FPT", "HPG"],
        "ticker": ["FPT", "HPG"],
        "accounting_regime": ["CORPORATE", "CORPORATE"],
        "statement_scope": ["CONSOLIDATED", "CONSOLIDATED"],
        "period_type": ["QUARTER", "QUARTER"],
        "fiscal_year": [2026, 2026],
        "fiscal_quarter": [1, 1],
        "period_end_date": [date(2026, 3, 31), date(2026, 3, 31)],
        "filing_id": ["FPT_2026Q1_r1", "HPG_2026Q1_r1"],
        "taxonomy_version": ["VAS_TT99_2025", "VAS_TT99_2025"],
        "cash_ratio": [0.85, 0.42],
        "net_debt": [-1_000.0, 5_000.0],
    }
    if include_tt99_cols:
        ratio_data["net_debt_pure_cash"] = [200.0, 6_000.0]
        ratio_data["pure_cash_ratio"] = [0.55, 0.30]
        ratio_data["pure_cash_ratio_flag"] = ["VALID", "VALID"]
        ratio_data["tt99_st_inv_reclass_flag"] = [True, False]

    ratios = pl.DataFrame(ratio_data)
    facts = pl.DataFrame(
        {
            "issuer_id": ["FPT"],
            "statement_scope": ["CONSOLIDATED"],
            "period_type": ["QUARTER"],
            "period_end_date": [date(2026, 3, 31)],
            "metric_id": ["BS_TOTAL_ASSETS"],
            "value": [100_000.0],
        }
    )

    snap_dir = data_root / "published" / "snapshots" / snapshot_id
    snap_dir.mkdir(parents=True, exist_ok=True)
    issuers.write_parquet(snap_dir / "issuers.parquet")
    ratios.write_parquet(snap_dir / RATIOS_TABLE)
    facts.write_parquet(snap_dir / "financial_facts.parquet")
    (snap_dir / "_snapshot_meta.json").write_text(
        json.dumps(
            {"snapshot_id": snapshot_id, "published_at": "2026-12-08T00:00:00Z"}
        ),
        encoding="utf-8",
    )
    return data_root, snapshot_id


def _load_catalog_builder_module() -> Any:
    script_path = REPO_ROOT / "scripts" / "build_disclosure_pdf_catalog.py"
    assert script_path.is_file(), f"Missing {script_path}"
    spec = importlib.util.spec_from_file_location(
        "build_disclosure_pdf_catalog", script_path
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_disclosure_pdf_catalog"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_repository_l1_table_cache_opt_out_param_env_and_pin_propagation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Req 1a: FININTEL_REPO_L1_TABLE_CACHE=0 and enable_table_data_cache=False prevent L1 table caching."""
    data_root, snap_id = _publish_minimal_snapshot(
        tmp_path / "data_cache", monkeypatch=monkeypatch
    )
    clear_repository_caches()

    # Explicit opt-out never populates _SNAPSHOT_TABLE_DATA_CACHE, including across pinned sessions.
    repo_no_cache = ParquetRepository(
        data_root=data_root, enable_table_data_cache=False
    )
    assert repo_no_cache.enable_table_data_cache is False
    df1 = repo_no_cache.read_table(RATIOS_TABLE, filters={"issuer_id": "FPT"})
    assert df1.height == 1
    assert len(_SNAPSHOT_TABLE_DATA_CACHE) == 0

    with repo_no_cache.snapshot_session() as session_repo:
        assert session_repo.enable_table_data_cache is False
        assert session_repo.read_table("issuers.parquet").height == 2
        assert len(_SNAPSHOT_TABLE_DATA_CACHE) == 0

    pinned_active = repo_no_cache.pin_active_snapshot()
    assert pinned_active.enable_table_data_cache is False
    assert pinned_active.read_table(RATIOS_TABLE).height == 2
    assert len(_SNAPSHOT_TABLE_DATA_CACHE) == 0

    pinned_explicit = repo_no_cache.pin_snapshot(snap_id)
    assert pinned_explicit is not None
    assert pinned_explicit.enable_table_data_cache is False
    assert pinned_explicit.read_table("issuers.parquet").height == 2
    assert len(_SNAPSHOT_TABLE_DATA_CACHE) == 0

    # Env var opt-out ("0" / "false") disables L1 caching by default (including from_runtime_config).
    from finintel.config import resolve_runtime_config

    for env_val in ("0", "false"):
        monkeypatch.setenv("FININTEL_REPO_L1_TABLE_CACHE", env_val)
        repo_env = ParquetRepository(data_root=data_root)
        assert repo_env.enable_table_data_cache is False
        assert repo_env.read_table(RATIOS_TABLE).height == 2
        assert len(_SNAPSHOT_TABLE_DATA_CACHE) == 0

        repo_cfg = ParquetRepository.from_runtime_config(
            resolve_runtime_config(data_root=data_root)
        )
        assert repo_cfg.enable_table_data_cache is False
        assert repo_cfg.read_table("issuers.parquet").height == 2
        assert len(_SNAPSHOT_TABLE_DATA_CACHE) == 0

    # Explicit enable_table_data_cache=True overrides env var and populates cache.
    monkeypatch.setenv("FININTEL_REPO_L1_TABLE_CACHE", "0")
    repo_override = ParquetRepository(data_root=data_root, enable_table_data_cache=True)
    assert repo_override.enable_table_data_cache is True
    assert repo_override.read_table(RATIOS_TABLE).height == 2
    assert len(_SNAPSHOT_TABLE_DATA_CACHE) >= 1
    clear_repository_caches()


@pytest.mark.parametrize("enable_cache", [False, True])
def test_repository_read_table_gracefully_handles_v9_missing_tt99_columns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enable_cache: bool
) -> None:
    """Req 1b: Requesting additive TT99 diagnostic columns on v9 snapshots yields typed NULLs."""
    data_root, _ = _publish_minimal_snapshot(
        tmp_path / f"v9_cache_{enable_cache}",
        monkeypatch=monkeypatch,
        include_tt99_cols=False,
    )
    clear_repository_caches()
    repo = ParquetRepository(data_root=data_root, enable_table_data_cache=enable_cache)

    cols = [
        "issuer_id",
        "cash_ratio",
        "net_debt_pure_cash",
        "pure_cash_ratio",
        "pure_cash_ratio_flag",
        "tt99_st_inv_reclass_flag",
    ]
    df = repo.read_table(RATIOS_TABLE, columns=cols, filters={"issuer_id": "FPT"})
    assert df.columns == cols
    assert df.height == 1
    assert df.schema["net_debt_pure_cash"] == pl.Float64
    assert df.schema["pure_cash_ratio"] == pl.Float64
    assert df.schema["pure_cash_ratio_flag"] == pl.String
    assert df.schema["tt99_st_inv_reclass_flag"] == pl.Boolean
    row = df.row(0, named=True)
    assert row["cash_ratio"] == pytest.approx(0.85)
    assert row["net_debt_pure_cash"] is None
    assert row["pure_cash_ratio"] is None
    assert row["pure_cash_ratio_flag"] is None
    assert row["tt99_st_inv_reclass_flag"] is None

    # Requesting ONLY missing additive TT99 columns preserves row count and typed NULLs.
    only_tt99 = repo.read_table(
        RATIOS_TABLE,
        columns=["pure_cash_ratio", "tt99_st_inv_reclass_flag"],
    )
    assert only_tt99.columns == ["pure_cash_ratio", "tt99_st_inv_reclass_flag"]
    assert only_tt99.height == 2
    assert only_tt99["pure_cash_ratio"].null_count() == 2

    # Filtering on missing optional boolean evaluates NULL semantics safely.
    filtered_true = repo.read_table(
        RATIOS_TABLE,
        columns=["issuer_id", "tt99_st_inv_reclass_flag"],
        filters={"tt99_st_inv_reclass_flag": True},
    )
    assert filtered_true.height == 0
    assert filtered_true.columns == ["issuer_id", "tt99_st_inv_reclass_flag"]

    filtered_null = repo.read_table(
        RATIOS_TABLE,
        columns=["issuer_id", "tt99_st_inv_reclass_flag"],
        filters={"tt99_st_inv_reclass_flag": None},
    )
    assert filtered_null.height == 2

    # Unknown non-TT99 columns MUST still be rejected strictly.
    with pytest.raises(ValueError, match="Unknown column"):
        repo.read_table(RATIOS_TABLE, columns=["issuer_id", "does_not_exist_col"])
    clear_repository_caches()


def test_disclosures_mixin_leading_events_and_pdf_catalog_strict_pit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Req 2: DisclosuresQueryMixin reads Extension Port Parquets with strict PIT & UNDATED guards."""
    data_root, _ = _publish_minimal_snapshot(
        tmp_path / "data_ports", monkeypatch=monkeypatch
    )
    ledger_dir = data_root / "regulatory_ledger"
    ledger_dir.mkdir(parents=True, exist_ok=True)

    pl.DataFrame(
        {
            "issuer_id": ["FPT", "FPT", "FPT", "HPG"],
            "ticker": ["FPT", "FPT", "FPT", "HPG"],
            "event_date": [
                date(2025, 3, 10),
                date(2026, 4, 15),
                date(2026, 5, 1),
                date(2026, 4, 10),
            ],
            "signal_type": [
                "FILING_EXTENSION_OR_REMINDER",
                "AUDIT_EXCEPT_FOR_OR_GC",
                "EXCHANGE_WARNING_ENTRY",
                "AUDIT_EXCEPT_FOR_OR_GC",
            ],
            "source_provider": ["vietcap_iq"] * 4,
            "source_url": [f"https://iq.vietcap.com.vn/news/{i}" for i in range(4)],
            "raw_headline": [f"Headline {i}" for i in range(4)],
            "payload_sha256": ["a" * 64] * 4,
        }
    ).write_parquet(ledger_dir / "leading_disclosure_events_685.parquet")

    pl.DataFrame(
        {
            "issuer_id": ["FPT", "FPT", "FPT", "HPG"],
            "ticker": ["FPT", "FPT", "FPT", "HPG"],
            "doc_type": [
                "BCTC_WITH_EXPLANATION",
                "FINANCIAL_STATEMENT",
                "FINANCIAL_STATEMENT",
                "EXPLANATION_LETTER",
            ],
            "title_vn": [
                "Báo cáo tài chính hợp nhất quý 1 năm 2026",
                "Báo cáo tài chính hợp nhất quý 2 năm 2026",
                "Báo cáo tài chính năm 2021 (đã kiểm toán)",
                "Công văn giải trình chênh lệch LNST",
            ],
            "period_type": ["QUARTER", "QUARTER", "ANNUAL", "QUARTER"],
            "fiscal_year": pl.Series([2026, 2026, 2021, 2026], dtype=pl.Int32),
            "fiscal_quarter": pl.Series([1, 2, None, 1], dtype=pl.Int32),
            "statement_scope": [
                "CONSOLIDATED",
                "CONSOLIDATED",
                "CONSOLIDATED",
                "UNKNOWN",
            ],
            "published_at": pl.Series(
                [date(2026, 4, 29), date(2026, 7, 30), None, date(2026, 4, 25)],
                dtype=pl.Date,
            ),
            "published_at_basis": [
                "EXACT_FILENAME_DATE",
                "EXACT_FILENAME_DATE",
                "UNDATED",
                "EXACT_FILENAME_DATE",
            ],
            "source_provider": ["cafef_bctc"] * 4,
            "source_url": [
                "https://cafefnew.mediacdn.vn/2026/fpt_q1_giai_trinh.pdf",
                "https://cafefnew.mediacdn.vn/2026/fpt_q2.pdf",
                "https://cafefnew.mediacdn.vn/2021/FPT_21CN_BCTC_KT.pdf",
                "https://cafefnew.mediacdn.vn/2026/hpg_giai_trinh.pdf",
            ],
            "url_host": ["cafefnew.mediacdn.vn"] * 4,
            "filename": [
                "fpt_q1_giai_trinh.pdf",
                "fpt_q2.pdf",
                "FPT_21CN_BCTC_KT.pdf",
                "hpg_giai_trinh.pdf",
            ],
        }
    ).write_parquet(ledger_dir / "disclosure_pdf_catalog.parquet")

    svc = DashboardQueryService(
        ParquetRepository(data_root=data_root, enable_table_data_cache=False)
    )

    events = svc.get_leading_disclosure_events("fpt", as_of=date(2026, 4, 20))
    assert events["event_date"].to_list() == [date(2026, 4, 15), date(2025, 3, 10)]
    events_filtered = svc.get_leading_disclosure_events(
        "FPT",
        as_of=date(2026, 4, 20),
        signal_types=["AUDIT_EXCEPT_FOR_OR_GC"],
    )
    assert events_filtered.height == 1

    # Strict PIT excludes BOTH future dated PDFs and UNDATED rows.
    pdfs_strict = svc.get_disclosure_pdf_catalog(
        "FPT", as_of=date(2026, 4, 30), strict_pit=True
    )
    assert pdfs_strict.height == 1
    assert pdfs_strict["doc_type"].to_list() == ["BCTC_WITH_EXPLANATION"]
    assert pdfs_strict["published_at"].to_list() == [date(2026, 4, 29)]

    # Non-strict mode includes UNDATED archival PDFs while still blocking future dated PDFs.
    pdfs_non_strict = svc.get_disclosure_pdf_catalog(
        "FPT", as_of=date(2026, 4, 30), strict_pit=False
    )
    assert pdfs_non_strict.height == 2
    assert set(pdfs_non_strict["published_at_basis"].to_list()) == {
        "EXACT_FILENAME_DATE",
        "UNDATED",
    }

    # Missing port files degrade cleanly to empty typed schemas.
    empty_svc = DashboardQueryService(
        ParquetRepository(
            data_root=_publish_minimal_snapshot(
                tmp_path / "empty_ports", monkeypatch=monkeypatch
            )[0],
            enable_table_data_cache=False,
        )
    )
    assert empty_svc.get_leading_disclosure_events("FPT").is_empty()
    assert empty_svc.get_disclosure_pdf_catalog("FPT").is_empty()

    # Schema-degraded port parquets missing PIT/filter columns MUST fail closed (never fail open or crash).
    degraded_root, _ = _publish_minimal_snapshot(
        tmp_path / "degraded_ports", monkeypatch=monkeypatch
    )
    degraded_ledger = degraded_root / "regulatory_ledger"
    degraded_ledger.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(
        {
            "issuer_id": ["FPT"],
            "ticker": ["FPT"],
            "signal_type": ["AUDIT_EXCEPT_FOR_OR_GC"],
        }
    ).write_parquet(degraded_ledger / "leading_disclosure_events_685.parquet")
    pl.DataFrame(
        {
            "issuer_id": ["FPT"],
            "ticker": ["FPT"],
            "doc_type": ["BCTC_WITH_EXPLANATION"],
            "source_url": ["https://cafefnew.mediacdn.vn/2026/fpt.pdf"],
        }
    ).write_parquet(degraded_ledger / "disclosure_pdf_catalog.parquet")

    degraded_svc = DashboardQueryService(
        ParquetRepository(data_root=degraded_root, enable_table_data_cache=False)
    )
    assert degraded_svc.get_leading_disclosure_events(
        "FPT", as_of=date(2026, 4, 30)
    ).is_empty()
    assert degraded_svc.get_disclosure_pdf_catalog(
        "FPT", as_of=date(2026, 4, 30), strict_pit=True
    ).is_empty()
    assert degraded_svc.get_disclosure_pdf_catalog(
        "FPT", as_of=date(2026, 4, 30), strict_pit=False
    ).is_empty()
    assert degraded_svc.get_disclosure_pdf_catalog(
        "FPT", strict_pit=False, fiscal_year=2026
    ).is_empty()

    # Mechanical LOC contract check on queries/__init__.py & disclosures.py.
    init_loc = len(
        (REPO_ROOT / "src" / "finintel" / "serving" / "queries" / "__init__.py")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    disc_loc = len(
        (REPO_ROOT / "src" / "finintel" / "serving" / "queries" / "disclosures.py")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    assert init_loc < 1000
    assert disc_loc <= 250


def test_strict_snapshot_pinning_410_gone_and_cors_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Req 3 & 4: X-Pin-Snapshot-Strict: 1 fails closed with HTTP 410 + SNAPSHOT_EXPIRED; CORS exposes V4 headers."""
    from fastapi.testclient import TestClient

    from finintel.serving.api import create_app
    from finintel.serving.dependencies import (
        PIN_SNAPSHOT_STRICT_HEADER_NAME,
        SnapshotPinExpiredError,
        require_pinned_snapshot_strict,
    )

    data_root, snap_id = _publish_minimal_snapshot(
        tmp_path / "data_pin", monkeypatch=monkeypatch
    )
    origin = "https://app.finintel.vn"
    app = create_app(data_root=data_root, cors_origins=[origin])

    repo = ParquetRepository(data_root=data_root, enable_table_data_cache=False)
    pinned_ok = require_pinned_snapshot_strict(repo, snap_id)
    assert pinned_ok.snapshot_id == snap_id
    with pytest.raises(SnapshotPinExpiredError) as exc_info:
        require_pinned_snapshot_strict(repo, "snap_expired_999")
    assert exc_info.value.status_code == 410
    assert exc_info.value.error_code == "SNAPSHOT_EXPIRED"

    with TestClient(app) as client:
        # Without strict header: V1-V3 graceful fallback remains unchanged (200 OK).
        r_fallback = client.get(
            "/api/v1/snapshot/overview",
            headers={"X-Pin-Snapshot-ID": "snap_expired_999"},
        )
        assert r_fallback.status_code == 200

        # With strict header + expired pin: HTTP 410 Gone with Cache-Control: no-store.
        r_strict_expired = client.get(
            "/api/v1/snapshot/overview",
            headers={
                "X-Pin-Snapshot-ID": "snap_expired_999",
                PIN_SNAPSHOT_STRICT_HEADER_NAME: "1",
            },
        )
        assert r_strict_expired.status_code == 410
        assert r_strict_expired.headers.get("cache-control") == "no-store"
        body = r_strict_expired.json()
        assert body["error_code"] == "SNAPSHOT_EXPIRED"
        assert isinstance(body["detail"], str) and len(body["detail"]) > 10
        assert "BS_" not in body["detail"] and "finintel_" not in body["detail"]

        # With strict header + present-but-whitespace X-Pin-Snapshot-ID: fails closed 410.
        r_strict_blank = client.get(
            "/api/v1/snapshot/overview",
            headers={
                "X-Pin-Snapshot-ID": "   ",
                PIN_SNAPSHOT_STRICT_HEADER_NAME: "1",
            },
        )
        assert r_strict_blank.status_code == 410
        assert r_strict_blank.headers.get("cache-control") == "no-store"
        assert r_strict_blank.json()["error_code"] == "SNAPSHOT_EXPIRED"

        # Non-strict present-but-whitespace X-Pin-Snapshot-ID keeps legacy fallback (200 OK).
        r_non_strict_blank = client.get(
            "/api/v1/snapshot/overview",
            headers={"X-Pin-Snapshot-ID": "   "},
        )
        assert r_non_strict_blank.status_code == 200

        # With strict header + valid pin: 200 OK.
        r_strict_ok = client.get(
            "/api/v1/snapshot/overview",
            headers={
                "X-Pin-Snapshot-ID": snap_id,
                PIN_SNAPSHOT_STRICT_HEADER_NAME: "1",
            },
        )
        assert r_strict_ok.status_code == 200
        assert r_strict_ok.json()["snapshot_id"] == snap_id

        # CORS preflight allows X-Pin-Snapshot-Strict & Idempotency-Key and exposes Retry-After.
        r_preflight = client.options(
            "/api/v1/snapshot/overview",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": (
                    "X-Pin-Snapshot-Strict, Idempotency-Key, X-Requested-With"
                ),
            },
        )
        assert r_preflight.status_code == 200
        allow_hdrs = {
            h.strip().lower()
            for h in r_preflight.headers.get("access-control-allow-headers", "").split(
                ","
            )
            if h.strip()
        }
        assert "x-pin-snapshot-strict" in allow_hdrs
        assert "idempotency-key" in allow_hdrs

        r_cors = client.get("/api/v1/health", headers={"Origin": origin})
        assert r_cors.status_code == 200
        expose_hdrs = {
            h.strip().lower()
            for h in r_cors.headers.get("access-control-expose-headers", "").split(",")
            if h.strip()
        }
        assert "retry-after" in expose_hdrs


def test_observability_includes_agent_worker_entry_point() -> None:
    """Req 5: VALID_ENTRY_POINTS includes agent_worker."""
    assert "agent_worker" in observability.VALID_ENTRY_POINTS
    with observability.bind_telemetry_context(
        entry_point="agent_worker", run_id="agent_run_01", snapshot_id="snap_01"
    ) as ctx:
        assert ctx["entry_point"] == "agent_worker"
        assert observability.get_telemetry_context()["entry_point"] == "agent_worker"


def test_ssrf_guard_agent_allowlists_control_chars_ip_cap_and_deadline_streaming(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Req 6: Hardened allowlists, control-char rejection, IP[:2] cap, total deadline, and file streaming."""
    assert "cafefnew.mediacdn.vn" in ssrf_guard.DEFAULT_ALLOWED_HOSTS
    assert "rdp.ssc.gov.vn" in ssrf_guard.DEFAULT_ALLOWED_HOSTS
    assert ssrf_guard.AGENT_PDF_ALLOWED_HOSTS == frozenset(
        {
            "cafefnew.mediacdn.vn",
            "staticfile.hsx.vn",
            "hsx.vn",
            "hnx.vn",
            "congbothongtin.ssc.gov.vn",
            "rdp.ssc.gov.vn",
            "static2.vietstock.vn",
        }
    )
    assert ssrf_guard.AGENT_HTML_FALLBACK_ALLOWED_HOSTS == frozenset(
        {"s.cafef.vn", "cafef.vn", "iq.vietcap.com.vn"}
    )
    assert ssrf_guard.AGENT_MAX_PDF_BYTES == 20_971_520

    # Reject ASCII control characters (< 0x20 or 0x7f).
    for ctrl in ("\x00", "\x07", "\x0a", "\x0d", "\x1f", "\x7f"):
        with pytest.raises(ContractViolationError):
            ssrf_guard.validate_https_allowlisted_url(
                f"https://cafefnew.mediacdn.vn/a{ctrl}b.pdf",
                allowed_hosts=ssrf_guard.AGENT_PDF_ALLOWED_HOSTS,
            )

    # Validate ALL DNS IPs before capping connection attempts to validated_ips[:2].
    mixed_backend = ssrf_guard._GlobalIpSyncBackend(
        resolver=lambda host, port, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.35", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
        ]
    )
    with pytest.raises(ContractViolationError, match="non-global"):
        mixed_backend.connect_tcp("cafefnew.mediacdn.vn", 443)

    attempted_ips: list[str] = []

    def _fake_connect(
        self: httpcore.SyncBackend,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.NetworkStream:
        _ = (self, port, timeout, local_address, socket_options)
        attempted_ips.append(host)
        raise httpcore.ConnectError("simulated connect failure")

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", _fake_connect)
    four_ip_backend = ssrf_guard._GlobalIpSyncBackend(
        resolver=lambda host, port, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.35", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.36", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.37", 443)),
        ]
    )
    with pytest.raises(httpcore.ConnectError):
        four_ip_backend.connect_tcp("cafefnew.mediacdn.vn", 443)
    assert attempted_ips == ["93.184.216.34", "93.184.216.35"]

    # Total deadline enforcement during slow streaming.
    class _SlowStream(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            yield b"%PDF-1.7\n"
            time.sleep(0.08)
            yield b"late-chunk"

    def _public_resolver(
        host: str, port: int, **kw: object
    ) -> list[tuple[object, ...]]:
        _ = (host, port, kw)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    with httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, stream=_SlowStream())
        ),
        follow_redirects=False,
    ) as slow_client:
        with pytest.raises(httpx.ReadTimeout):
            ssrf_guard.fetch_guarded_https_bytes(
                "https://cafefnew.mediacdn.vn/slow.pdf",
                allowed_hosts=ssrf_guard.AGENT_PDF_ALLOWED_HOSTS,
                max_bytes=1024,
                total_timeout_s=0.04,
                client=slow_client,
                resolver=_public_resolver,
            )

    # Stream directly to file without doubling RAM and verify SHA-256 + cleanup on oversize.
    pdf_bytes = b"%PDF-1.7\nhello forensic world\n%%EOF"
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=pdf_bytes)
        ),
        follow_redirects=False,
    ) as ok_client:
        dest = tmp_path / "downloaded.pdf"
        written, digest = ssrf_guard.stream_guarded_https_to_file(
            "https://cafefnew.mediacdn.vn/ok.pdf",
            dest,
            allowed_hosts=ssrf_guard.AGENT_PDF_ALLOWED_HOSTS,
            max_bytes=1024,
            total_timeout_s=5.0,
            client=ok_client,
            resolver=_public_resolver,
        )
        assert written == len(pdf_bytes)
        assert digest == hashlib.sha256(pdf_bytes).hexdigest()
        assert dest.read_bytes() == pdf_bytes

        oversize_dest = tmp_path / "oversize.pdf"
        with pytest.raises(ContractViolationError, match="exceeds"):
            ssrf_guard.stream_guarded_https_to_file(
                "https://cafefnew.mediacdn.vn/ok.pdf",
                oversize_dest,
                allowed_hosts=ssrf_guard.AGENT_PDF_ALLOWED_HOSTS,
                max_bytes=8,
                total_timeout_s=5.0,
                client=ok_client,
                resolver=_public_resolver,
            )
        assert not oversize_dest.exists()

    # Declared Content-Length > max_bytes rejects BEFORE touching/truncating pre-existing dest_path.
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                headers={"Content-Length": "999999"},
                content=b"%PDF-1.7\n",
            )
        ),
        follow_redirects=False,
    ) as cl_client:
        existing_dest = tmp_path / "keep_me.pdf"
        existing_dest.write_bytes(b"pre-existing-content")
        with pytest.raises(ContractViolationError, match="Content-Length"):
            ssrf_guard.stream_guarded_https_to_file(
                "https://cafefnew.mediacdn.vn/huge.pdf",
                existing_dest,
                allowed_hosts=ssrf_guard.AGENT_PDF_ALLOWED_HOSTS,
                max_bytes=1024,
                total_timeout_s=5.0,
                client=cl_client,
                resolver=_public_resolver,
            )
        assert existing_dest.read_bytes() == b"pre-existing-content"

    # Deadline-bound SSRF client disables keep-alive pooling so _DeadlineStream sockets are never reused.
    with ssrf_guard.build_ssrf_safe_httpx_client(total_timeout_s=5.0) as dl_client:
        transport = getattr(dl_client, "_transport")
        pool = getattr(transport, "_pool")
        assert getattr(pool, "_max_keepalive_connections") == 0

    # _DeadlineStream clamps remaining timeout and fails immediately once deadline passes.
    recorded_timeouts: list[float | None] = []

    class _FakeNetworkStream(httpcore.NetworkStream):
        def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
            _ = max_bytes
            recorded_timeouts.append(timeout)
            return b"ok"

        def write(self, buffer: bytes, timeout: float | None = None) -> None:
            _ = buffer
            recorded_timeouts.append(timeout)

        def close(self) -> None:
            return None

    now_box = [100.0]
    ds = ssrf_guard._DeadlineStream(
        _FakeNetworkStream(), deadline=102.5, clock=lambda: now_box[0]
    )
    assert ds.read(16, timeout=10.0) == b"ok"
    ds.write(b"hi", timeout=1.0)
    assert recorded_timeouts == [2.5, 1.0]
    now_box[0] = 103.0
    with pytest.raises(httpcore.ReadTimeout):
        ds.read(16, timeout=1.0)
    with pytest.raises(httpcore.WriteTimeout):
        ds.write(b"hi", timeout=1.0)


def test_build_disclosure_pdf_catalog_filters_classifies_and_writes_parquet(
    tmp_path: Path,
) -> None:
    """Req 7: PDF catalog builder strictly keeps allowlisted HTTPS .pdf URLs, classifies doc_type & dates."""
    mod = _load_catalog_builder_module()
    html_dir = tmp_path / "cafef_bctc"
    html_dir.mkdir(parents=True, exist_ok=True)
    out_parquet = tmp_path / "regulatory_ledger" / "disclosure_pdf_catalog.parquet"

    fpt_html = """
    <table>
      <tr>
        <td>Báo cáo tài chính hợp nhất quý 1 năm 2026</td>
        <td>Q1/2026</td>
        <td><a href="https://cafefnew.mediacdn.vn/BCTC/20260429_-_FPT_-_BCTC_hop_nhat_q1.2026_va_giai_trinh_chenh_lech_1777451844.pdf">Tải</a></td>
      </tr>
      <tr>
        <td>Công văn giải trình chênh lệch lợi nhuận quý 1 năm 2026</td>
        <td>Q1/2026</td>
        <td><a href="https://cafefnew.mediacdn.vn/BCTC/FPT_20260430_Giai_trinh_LNST.pdf">Tải</a></td>
      </tr>
      <tr>
        <td>Thuyết minh Báo cáo tài chính quý 1 năm 2026</td>
        <td>Q1/2026</td>
        <td><a href="https://cafefnew.mediacdn.vn/BCTC/FPT_26Q1_BCTC_TM_20260428101500.pdf">Tải</a></td>
      </tr>
      <tr>
        <td>Báo cáo tài chính năm 2021 (đã kiểm toán)</td>
        <td>CN/2021</td>
        <td><a href="https://cafefnew.mediacdn.vn/2021/FPT_21CN_BCTC_KT.pdf">Tải</a></td>
      </tr>
      <tr>
        <td>Báo cáo tài chính nén RAR</td>
        <td>Q1/2026</td>
        <td><a href="https://cafefnew.mediacdn.vn/2026/FPT_26Q1_BCTC.rar">Tải</a></td>
      </tr>
      <tr>
        <td>Báo cáo tài chính Excel</td>
        <td>Q1/2026</td>
        <td><a href="https://cafefnew.mediacdn.vn/2026/FPT_26Q1_BCTC.xls">Tải</a></td>
      </tr>
      <tr>
        <td>Báo cáo tài chính JS link</td>
        <td>Q1/2026</td>
        <td><a href="javascript:void(0);">Tải</a></td>
      </tr>
      <tr>
        <td>Báo cáo tài chính non-allowlisted host</td>
        <td>Q1/2026</td>
        <td><a href="https://evil.example.com/FPT_26Q1.pdf">Tải</a></td>
      </tr>
      <tr>
        <td>Báo cáo tài chính HTTP insecure</td>
        <td>Q1/2026</td>
        <td><a href="http://cafefnew.mediacdn.vn/2026/FPT_26Q1.pdf">Tải</a></td>
      </tr>
      <tr>
        <td>Báo cáo tài chính nhầm mã cổ phiếu</td>
        <td>Q1/2026</td>
        <td><a href="https://cafefnew.mediacdn.vn/2026/20260429_-_HPG_-_BCTC_Q1_2026.pdf">Tải</a></td>
      </tr>
    </table>
    """
    ace_html = """
    <table>
      <tr>
        <td>Báo cáo tài chính năm 2023 (đã kiểm toán)</td>
        <td>CN/2023</td>
        <td><a href="https://cafefnew.mediacdn.vn/BCTC/0006422924901185771cng-ty-cp-b-tng-ly-tm-an-giang20032024-000000bo-co-ti-chnh-nm-2023.pdf">Tải</a></td>
      </tr>
    </table>
    """
    ptm_html = """
    <table>
      <tr>
        <td>Báo cáo tài chính hợp nhất quý 3 năm 2026</td>
        <td>Q3/2026</td>
        <td><a href="https://cafefnew.mediacdn.vn/BCTC/PTM_000000016972293_PTM_BCTC_HOP_NHAT_Q32026_10112026155105.pdf?v=1794300000">Tải</a></td>
      </tr>
    </table>
    """
    dxs_html = """
    <table>
      <tr>
        <td>Báo cáo tài chính hợp nhất quý 1 năm 2026</td>
        <td>Q1/2026</td>
        <td><a href="https://cafefnew.mediacdn.vn/BCTC/20260429_-_DXS_-_BCTC_hop_nhat_Quy_1_nam_2026_kem_GT_1777457906.pdf">Tải</a></td>
      </tr>
      <tr>
        <td>Báo cáo tài chính công ty mẹ quý 2 năm 2026</td>
        <td>Q2/2026</td>
        <td><a href="https://cafefnew.mediacdn.vn/BCTC/20260729_-_DXS_-_BCTC_rieng_Q2_2026_GTLNST_1785400001.pdf">Tải</a></td>
      </tr>
    </table>
    """
    (html_dir / "FPT.html").write_text(fpt_html, encoding="utf-8")
    (html_dir / "ACE.html").write_text(ace_html, encoding="utf-8")
    (html_dir / "PTM.html").write_text(ptm_html, encoding="utf-8")
    (html_dir / "DXS.html").write_text(dxs_html, encoding="utf-8")

    summary = mod.build_disclosure_pdf_catalog(html_dir, out_parquet)
    assert out_parquet.is_file()
    df = pl.read_parquet(out_parquet)
    assert df.height == 8
    assert summary["total_rows"] == 8

    # Every URL is strictly https:// and its path ends with .pdf on allowlisted hosts.
    from urllib.parse import urlsplit

    for url in df["source_url"].to_list():
        assert url.startswith("https://")
        assert urlsplit(url).path.lower().endswith(".pdf")

    fpt_rows = {
        row["filename"]: row for row in df.filter(pl.col("ticker") == "FPT").to_dicts()
    }
    assert (
        fpt_rows[
            "20260429_-_FPT_-_BCTC_hop_nhat_q1.2026_va_giai_trinh_chenh_lech_1777451844.pdf"
        ]["doc_type"]
        == "BCTC_WITH_EXPLANATION"
    )
    assert fpt_rows[
        "20260429_-_FPT_-_BCTC_hop_nhat_q1.2026_va_giai_trinh_chenh_lech_1777451844.pdf"
    ]["published_at"] == date(2026, 4, 29)
    assert (
        fpt_rows["FPT_20260430_Giai_trinh_LNST.pdf"]["doc_type"] == "EXPLANATION_LETTER"
    )
    assert fpt_rows["FPT_20260430_Giai_trinh_LNST.pdf"]["published_at"] == date(
        2026, 4, 30
    )
    assert fpt_rows["FPT_26Q1_BCTC_TM_20260428101500.pdf"]["doc_type"] == "NOTES"
    assert fpt_rows["FPT_26Q1_BCTC_TM_20260428101500.pdf"]["published_at"] == date(
        2026, 4, 28
    )
    assert fpt_rows["FPT_21CN_BCTC_KT.pdf"]["published_at"] is None
    assert fpt_rows["FPT_21CN_BCTC_KT.pdf"]["published_at_basis"] == "UNDATED"

    # "ly-tm" ("ly tâm") and ticker "PTM_BCTC" must NOT be misclassified as NOTES.
    ace_row = df.filter(pl.col("ticker") == "ACE").row(0, named=True)
    assert ace_row["doc_type"] == "FINANCIAL_STATEMENT"
    assert ace_row["published_at"] == date(2024, 3, 20)

    ptm_row = df.filter(pl.col("ticker") == "PTM").row(0, named=True)
    assert ptm_row["doc_type"] == "FINANCIAL_STATEMENT"
    assert ptm_row["published_at"] == date(2026, 11, 10)

    # kem_GT / GTLNST explanation-letter abbreviations must classify as BCTC_WITH_EXPLANATION.
    dxs_types = df.filter(pl.col("ticker") == "DXS")["doc_type"].to_list()
    assert dxs_types == ["BCTC_WITH_EXPLANATION", "BCTC_WITH_EXPLANATION"]
