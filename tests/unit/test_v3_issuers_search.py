"""TDD tests for optional server-side search ``q`` on ``GET /api/v1/issuers``."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import uuid4

import polars as pl
import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from finintel.pipeline.state_store import StateStore
from finintel.serving.api import create_app
from finintel.serving.cache import ValkeyResponseCache, build_snapshot_cache_key
from finintel.serving.dependencies import get_response_cache
from finintel.serving.queries import DashboardQueryService
from finintel.storage.repository import ParquetRepository
from finintel.storage.schemas import ISSUERS_SCHEMA
from finintel.storage.snapshot_publisher import SnapshotPublisher


class _InMemoryRecordingCache(ValkeyResponseCache):
    """In-memory ValkeyResponseCache stand-in that records cache keys without network I/O."""

    def __init__(self) -> None:
        super().__init__(url="")
        self.store: dict[str, bytes] = {}
        self.get_keys: list[str] = []
        self.set_keys: list[str] = []

    @property
    def enabled(self) -> bool:
        return True

    def get_bytes(self, key: str) -> bytes | None:
        self.get_keys.append(key)
        return self.store.get(key)

    def set_bytes(
        self,
        key: str,
        payload: bytes,
        *,
        ttl_seconds: int | None = None,
    ) -> bool:
        self.set_keys.append(key)
        self.store[key] = payload
        return True


def _publish_issuers_snapshot(tmp_path: Path) -> tuple[Path, str]:
    data_root = tmp_path / "issuers_search_root"
    issuers = pl.DataFrame(
        [
            {
                "issuer_id": "VN_ADGC",
                "ticker": "ADGC",
                "exchange": "HNX",
                "company_name_vn": "Công ty Cổ phần Thương mại Alpha",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "5300",
                "icb_name_level2": "Bán lẻ",
                "icb_code_level3": "5370",
                "icb_name_level3": "Bán lẻ tổng hợp",
                "industry_snapshot_date": date(2025, 12, 31),
                "delisted_date": None,
            },
            {
                "issuer_id": "VN_DGC",
                "ticker": "DGC",
                "exchange": "HOSE",
                "company_name_vn": (
                    "Cổ phiếu DGC - Công ty Cổ phần Tập đoàn Hóa chất Đức Giang"
                ),
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "1300",
                "icb_name_level2": "Hóa chất",
                "icb_code_level3": "1350",
                "icb_name_level3": "Hóa chất chuyên dụng",
                "industry_snapshot_date": date(2025, 12, 31),
                "delisted_date": None,
            },
            {
                "issuer_id": "VN_FPT",
                "ticker": "FPT",
                "exchange": "HOSE",
                "company_name_vn": "Công ty Cổ phần FPT",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "9500",
                "icb_name_level2": "Công nghệ Thông tin",
                "icb_code_level3": "9530",
                "icb_name_level3": "Phần mềm và Dịch vụ máy tính",
                "industry_snapshot_date": date(2025, 12, 31),
                "delisted_date": None,
            },
            {
                "issuer_id": "VN_HPG",
                "ticker": "HPG",
                "exchange": "HOSE",
                "company_name_vn": "Công ty Cổ phần Tập đoàn Hòa Phát",
                "accounting_regime": "CORPORATE",
                "icb_code_level2": "1700",
                "icb_name_level2": "Tài nguyên Cơ bản",
                "icb_code_level3": "1750",
                "icb_name_level3": "Thép và sản phẩm thép",
                "industry_snapshot_date": date(2025, 12, 31),
                "delisted_date": None,
            },
            {
                "issuer_id": "VN_SSI",
                "ticker": "SSI",
                "exchange": "HOSE",
                "company_name_vn": "Công ty Cổ phần Chứng khoán SSI",
                "accounting_regime": "SECURITIES",
                "icb_code_level2": "8700",
                "icb_name_level2": "Dịch vụ tài chính",
                "icb_code_level3": "8770",
                "icb_name_level3": "Môi giới chứng khoán",
                "industry_snapshot_date": date(2025, 12, 31),
                "delisted_date": None,
            },
            {
                "issuer_id": "VN_VCB",
                "ticker": "VCB",
                "exchange": "HOSE",
                "company_name_vn": "Ngân hàng TMCP Ngoại thương Việt Nam",
                "accounting_regime": "BANK",
                "icb_code_level2": "8300",
                "icb_name_level2": "Ngân hàng",
                "icb_code_level3": "8350",
                "icb_name_level3": "Ngân hàng thương mại",
                "industry_snapshot_date": date(2025, 12, 31),
                "delisted_date": None,
            },
        ],
        schema=ISSUERS_SCHEMA,
    )

    state = StateStore(data_root=data_root)
    state.initialize()
    snap_id = f"snap_v3_issuers_search_{uuid4().hex[:8]}"
    run_id = f"run_v3_issuers_search_{uuid4().hex[:8]}"
    state.start_run(run_id, "MANUAL", {"source": "test"}, None)
    publisher = SnapshotPublisher(
        data_root / "published" / "snapshots",
        state_store=state,
    )
    publisher.publish(snap_id, {"issuers.parquet": issuers}, run_id=run_id)
    state.finish_run(run_id, "SUCCEEDED", snap_id)
    return data_root, snap_id


def test_issuers_search_exact_ticker_first_total_and_no_unrelated_tickers(
    tmp_path: Path,
) -> None:
    """GET /api/v1/issuers?q=DGC&limit=20 puts exact ticker DGC first and sets filtered total."""
    data_root, _ = _publish_issuers_snapshot(tmp_path)

    with TestClient(create_app(data_root=data_root)) as client:
        resp = client.get("/api/v1/issuers", params={"q": "DGC", "limit": 20})
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        assert body["limit"] == 20
        assert body["offset"] == 0
        tickers = [item["ticker"] for item in body["items"]]
        assert tickers == ["DGC", "ADGC"]
        assert body["items"][0]["company_name_vn"] == (
            "Công ty Cổ phần Tập đoàn Hóa chất Đức Giang"
        )

        # Pagination over filtered matches respects total=2 and offset=1
        page2 = client.get(
            "/api/v1/issuers", params={"q": "DGC", "limit": 1, "offset": 1}
        )
        assert page2.status_code == 200
        p2_body = page2.json()
        assert p2_body["total"] == 2
        assert [item["ticker"] for item in p2_body["items"]] == ["ADGC"]

        # Unmatched query returns clean empty page
        empty = client.get("/api/v1/issuers", params={"q": "ZZZZ999"})
        assert empty.status_code == 200
        assert empty.json()["total"] == 0
        assert empty.json()["items"] == []


def test_issuers_search_case_and_vietnamese_accent_insensitive_including_d_stroke(
    tmp_path: Path,
) -> None:
    """Search folds Vietnamese diacritics, đ/Đ -> d, and case on name and ICB columns."""
    data_root, _ = _publish_issuers_snapshot(tmp_path)

    with TestClient(create_app(data_root=data_root)) as client:
        # "duc giang" matches "Đức Giang" (Đ -> d, ứ -> u)
        r_duc_giang = client.get("/api/v1/issuers", params={"q": "duc giang"})
        assert r_duc_giang.status_code == 200
        assert r_duc_giang.json()["total"] == 1
        assert [i["ticker"] for i in r_duc_giang.json()["items"]] == ["DGC"]

        # Lowercase accented "đức" also matches "Đức Giang"
        r_accented = client.get("/api/v1/issuers", params={"q": "đức"})
        assert r_accented.status_code == 200
        assert [i["ticker"] for i in r_accented.json()["items"]] == ["DGC"]

        # "hoa phat" matches "Hòa Phát"
        r_hoa_phat = client.get("/api/v1/issuers", params={"q": "HOA PHAT"})
        assert r_hoa_phat.status_code == 200
        assert r_hoa_phat.json()["total"] == 1
        assert [i["ticker"] for i in r_hoa_phat.json()["items"]] == ["HPG"]

        # icb_name_level2 match without accents ("tai nguyen co ban" -> HPG)
        r_icb2 = client.get("/api/v1/issuers", params={"q": "tai nguyen co ban"})
        assert r_icb2.status_code == 200
        assert [i["ticker"] for i in r_icb2.json()["items"]] == ["HPG"]

        # icb_name_level3 match without accents ("moi gioi chung khoan" -> SSI)
        r_icb3 = client.get("/api/v1/issuers", params={"q": "moi gioi chung khoan"})
        assert r_icb3.status_code == 200
        assert [i["ticker"] for i in r_icb3.json()["items"]] == ["SSI"]


def test_issuers_search_includes_financial_institutions(tmp_path: Path) -> None:
    """Financial institutions (BANK, SECURITIES) are included when matched by q."""
    data_root, _ = _publish_issuers_snapshot(tmp_path)

    with TestClient(create_app(data_root=data_root)) as client:
        r_vcb = client.get("/api/v1/issuers", params={"q": "vcb"})
        assert r_vcb.status_code == 200
        assert r_vcb.json()["total"] == 1
        assert r_vcb.json()["items"][0]["ticker"] == "VCB"
        assert r_vcb.json()["items"][0]["accounting_regime"] == "BANK"

        r_bank = client.get("/api/v1/issuers", params={"q": "ngan hang"})
        assert r_bank.status_code == 200
        assert r_bank.json()["total"] == 1
        assert r_bank.json()["items"][0]["ticker"] == "VCB"


def test_issuers_search_backward_compat_and_cache_key_isolation(
    tmp_path: Path,
) -> None:
    """Blank/omitted q keeps exact {'limit': ..., 'offset': ...} cache key; non-empty q isolates."""
    data_root, _ = _publish_issuers_snapshot(tmp_path)
    recording_cache = _InMemoryRecordingCache()

    app = create_app(data_root=data_root)
    app.dependency_overrides[get_response_cache] = lambda: recording_cache

    with TestClient(app) as client:
        r_default = client.get("/api/v1/issuers", params={"limit": 20, "offset": 0})
        assert r_default.status_code == 200
        assert r_default.headers.get("X-Cache") == "MISS"
        assert r_default.json()["total"] == 6
        assert [i["ticker"] for i in r_default.json()["items"]] == [
            "ADGC",
            "DGC",
            "FPT",
            "HPG",
            "SSI",
            "VCB",
        ]

        # Whitespace-only q="   " must share exact cache key {"limit": 20, "offset": 0}
        r_blank = client.get(
            "/api/v1/issuers", params={"limit": 20, "offset": 0, "q": "   "}
        )
        assert r_blank.status_code == 200
        assert r_blank.headers.get("X-Cache") == "HIT"
        assert r_blank.json() == r_default.json()

        # Non-empty q must NOT hit the default cache key and must isolate per query
        r_dgc_1 = client.get(
            "/api/v1/issuers", params={"limit": 20, "offset": 0, "q": "DGC"}
        )
        assert r_dgc_1.status_code == 200
        assert r_dgc_1.headers.get("X-Cache") == "MISS"
        assert [i["ticker"] for i in r_dgc_1.json()["items"]] == ["DGC", "ADGC"]

        r_dgc_2 = client.get(
            "/api/v1/issuers", params={"limit": 20, "offset": 0, "q": "DGC"}
        )
        assert r_dgc_2.status_code == 200
        assert r_dgc_2.headers.get("X-Cache") == "HIT"

        r_vcb = client.get(
            "/api/v1/issuers", params={"limit": 20, "offset": 0, "q": "VCB"}
        )
        assert r_vcb.status_code == 200
        assert r_vcb.headers.get("X-Cache") == "MISS"
        assert [i["ticker"] for i in r_vcb.json()["items"]] == ["VCB"]

    assert len(recording_cache.get_keys) == 5
    base_key, blank_key, dgc_key_1, dgc_key_2, vcb_key = recording_cache.get_keys
    assert base_key == blank_key
    expected_digest = build_snapshot_cache_key(
        "snap", "v1/issuers", {"limit": 20, "offset": 0}
    ).rsplit(":", 1)[-1]
    assert base_key.endswith(f":{expected_digest}")
    assert dgc_key_1 == dgc_key_2
    assert dgc_key_1 != base_key
    assert vcb_key != base_key
    assert vcb_key != dgc_key_1


def test_issuers_limit_validation_and_query_service_direct_parity(
    tmp_path: Path,
) -> None:
    """limit enforces 1 <= limit <= 200 and DashboardQueryService supports optional q."""
    data_root, _ = _publish_issuers_snapshot(tmp_path)

    with TestClient(create_app(data_root=data_root)) as client:
        assert client.get("/api/v1/issuers", params={"limit": 0}).status_code == 422
        assert client.get("/api/v1/issuers", params={"limit": 201}).status_code == 422
        assert client.get("/api/v1/issuers", params={"limit": 1}).status_code == 200
        assert client.get("/api/v1/issuers", params={"limit": 200}).status_code == 200

    svc = DashboardQueryService(ParquetRepository(data_root=data_root))
    assert svc.count_issuers() == 6
    assert svc.count_issuers(q="   ") == 6
    assert svc.count_issuers(q="duc giang") == 1
    df = svc.list_issuers(q="DGC", limit=20, offset=0)
    assert df.get_column("ticker").to_list() == ["DGC", "ADGC"]
