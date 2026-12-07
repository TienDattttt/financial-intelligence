"""Security audit Group 4 regression tests (Ingestion & Dagster hardening).

Covers 4 confirmed findings:
1. finintel:ingestion:extension-collectors-retry-amplification-write-pool-starvation
2. finintel:ingestion:redos-superlinear-html-news-parsers
3. finintel:ingestion:ssrf-missing-dns-ip-guard-rebinding-and-proxy-bypass
4. finintel:ingestion:unsolicited-content-encoding-decompression-bomb
"""

from __future__ import annotations

import gzip
import json
import socket
import time
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, date, datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import Any

import dagster as dg
import httpcore
import httpx
import polars as pl
import pytest
from dagster._config import validate_config
from dagster._core.instance.config import dagster_instance_config_schema

from finintel.exceptions import (
    ContractViolationError,
    RateLimitOrCircuitOpenError,
    TransientSourceError,
)
from finintel.ingestion import (
    market_prices_collector,
    regulatory_events_collector,
    ssrf_guard,
)
from finintel.ingestion.disclosure_enricher import parse_cafef_bctc_disclosures
from finintel.ingestion.market_prices_collector import (
    PoliteMarketPriceHttpClient,
    sync_incremental_market_prices,
)
from finintel.ingestion.regulatory_events_collector import (
    PoliteHostHttpClient,
    RawHeadlineCandidate,
    build_regulatory_events_table,
    classify_regulatory_headline,
    collect_ticker_raw_candidates,
    compute_payload_sha256,
    parse_cafef_events_candidates,
    parse_vietcap_news_candidates,
    write_raw_receipt,
)
from finintel.orchestration.assets import (
    market_prices_eod_asset,
    regulatory_events_ledger_asset,
)
from finintel.orchestration.definitions import _exec_regulatory_events_ledger_asset
from finintel.orchestration.orphan_pipelines import corporate_bond_signals_asset
from finintel.orchestration.partitions import (
    PIPELINE_WRITE_POOL,
    PUBLIC_DISCLOSURE_POOL,
)
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
    StorageResource,
)
from finintel.pipeline.ingest import fetch_disclosure_bytes_with_retry
from finintel.ports.regulatory import (
    REGULATORY_EVENTS_SCHEMA,
    validate_regulatory_events,
)
from finintel.storage.schemas import ISSUERS_SCHEMA

REPO_ROOT = Path(__file__).resolve().parents[2]
_yaml: Any = import_module("yaml")


class _InMemoryCooldownStore:
    """Offline protocol-compatible disclosure_cooldowns test double."""

    def __init__(self, *, now_fn: Any) -> None:
        self._now_fn = now_fn
        self.failures: dict[str, int] = {}
        self.cooldown_until: dict[str, datetime] = {}

    def active_disclosure_cooldown_until(
        self, provider_key: str, *, now: datetime | None = None
    ) -> datetime | None:
        key = provider_key.strip().lower()
        exp = self.cooldown_until.get(key)
        ref = now if now is not None else self._now_fn()
        if exp is not None and exp > ref:
            return exp
        return None

    def record_disclosure_failure(
        self,
        provider_key: str,
        *,
        failure_threshold: int = 5,
        cooldown_seconds: float = 60.0,
        max_cooldown_seconds: float = 900.0,
        retry_after_seconds: float | None = None,
        http_status: int | None = None,
        error_type: str | None = None,
        force_cooldown: bool = False,
        now: datetime | None = None,
    ) -> dict[str, object]:
        _ = (http_status, error_type)
        key = provider_key.strip().lower()
        count = self.failures.get(key, 0) + 1
        self.failures[key] = count
        ref = now if now is not None else self._now_fn()
        if force_cooldown or (count >= failure_threshold and cooldown_seconds > 0):
            dur = max(
                cooldown_seconds if count >= failure_threshold else 0.0,
                retry_after_seconds or 0.0,
            )
            if force_cooldown and dur <= 0:
                dur = cooldown_seconds
            if max_cooldown_seconds > 0:
                dur = min(max_cooldown_seconds, dur)
            if dur > 0:
                self.cooldown_until[key] = ref + timedelta(seconds=dur)
        return {"provider_key": key, "consecutive_failures": count}

    def reset_disclosure_cooldown(self, provider_key: str) -> None:
        key = provider_key.strip().lower()
        self.failures[key] = 0
        self.cooldown_until.pop(key, None)


class _OfflineStateResource(StateStoreResource):
    """Offline StateStoreResource stub avoiding live PostgreSQL connections."""

    def initialize(self) -> Any:
        return _InMemoryCooldownStore(now_fn=lambda: datetime.now(UTC))

    def pipeline_write_lock(
        self, *, timeout: float = 30.0
    ) -> AbstractContextManager[None]:
        _ = timeout
        return nullcontext()


def _seed_corporate_issuers(data_root: Path, tickers: list[str]) -> None:
    curated = data_root / "curated"
    curated.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(
        {
            "issuer_id": [f"VN_{tk}" for tk in tickers],
            "ticker": tickers,
            "exchange": ["HOSE" for _ in tickers],
            "company_name_vn": [f"CTCP {tk}" for tk in tickers],
            "accounting_regime": ["CORPORATE" for _ in tickers],
            "icb_code_level2": ["9500" for _ in tickers],
            "icb_name_level2": ["Công nghệ" for _ in tickers],
            "icb_code_level3": ["9530" for _ in tickers],
            "icb_name_level3": ["Phần mềm" for _ in tickers],
            "industry_snapshot_date": [date(2025, 1, 1) for _ in tickers],
            "delisted_date": [None for _ in tickers],
        },
        schema=ISSUERS_SCHEMA,
    ).write_parquet(curated / "issuers.parquet")


def test_extension_port_assets_use_public_disclosure_pool_and_run_monitoring_configured() -> (
    None
):
    """Finding 1a: Extension-port scraping assets must not hold singleton PIPELINE_WRITE_POOL."""
    for asset_def in (
        market_prices_eod_asset,
        regulatory_events_ledger_asset,
        corporate_bond_signals_asset,
    ):
        assert asset_def.op.pool == PUBLIC_DISCLOSURE_POOL
        assert asset_def.op.pool != PIPELINE_WRITE_POOL

    for cfg_name in ("dagster.yaml", "dagster.postgres.yaml"):
        parsed = _yaml.safe_load(
            (REPO_ROOT / "config" / cfg_name).read_text(encoding="utf-8")
        )
        assert "run_monitoring" in parsed
        rm = parsed["run_monitoring"]
        assert rm["enabled"] is True
        assert rm["max_runtime_seconds"] == 3600
        assert rm["free_slots_after_run_end_seconds"] == 60
        validated = validate_config(dagster_instance_config_schema(), parsed)
        assert validated.success, validated.errors


def test_polite_clients_circuit_breaker_and_cooldown_store_stop_retry_amplification(
    tmp_path: Path,
) -> None:
    """Finding 1b: 429/5xx across 20 tickers trips host circuit breaker at threshold=5."""
    virtual_now = [1000.0]
    base_dt = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)

    def _clock() -> float:
        return virtual_now[0]

    def _sleep(sec: float) -> None:
        virtual_now[0] += sec

    def _now_dt() -> datetime:
        return base_dt + timedelta(seconds=virtual_now[0] - 1000.0)

    cooldown_store = _InMemoryCooldownStore(now_fn=_now_dt)
    mp_reqs_by_host: dict[str, int] = {}

    def _always_429_20(
        url: str, timeout: float, max_bytes: int, headers: Mapping[str, str]
    ) -> tuple[int, Mapping[str, str], bytes]:
        _ = (timeout, max_bytes, headers)
        host = httpx.URL(url).host
        mp_reqs_by_host[host] = mp_reqs_by_host.get(host, 0) + 1
        return 429, {"Retry-After": "20"}, b""

    mp_client = PoliteMarketPriceHttpClient(
        state_store=cooldown_store,
        failure_threshold=5,
        now_fn=_now_dt,
        transport=_always_429_20,
        sleeper=_sleep,
        clock=_clock,
    )
    tickers_20 = [f"T{i:02d}" for i in range(20)]
    issuer_map = {tk: f"VN_{tk}" for tk in tickers_20}
    sync_incremental_market_prices(
        None,
        tickers=tickers_20,
        issuer_map=issuer_map,
        raw_dir=tmp_path / "mp_raw",
        client=mp_client,
        end_date=date(2026, 6, 1),
    )
    # Without circuit breaking, 20 tickers x 4 attempts = 80 requests per host!
    # With failure_threshold=5, each host trips after 5 tickers (5 x 4 = 20 requests).
    assert mp_reqs_by_host["api-finfo.vndirect.com.vn"] == 20
    assert mp_reqs_by_host["cafef.vn"] == 20
    assert (
        cooldown_store.active_disclosure_cooldown_until("api-finfo.vndirect.com.vn")
        is not None
    )

    # Large Retry-After: 60 (> backoff_max_seconds=20) trips force_cooldown on ticker 1!
    reg_reqs = 0

    def _always_429_60(
        url: str, timeout: float, max_bytes: int, headers: Mapping[str, str]
    ) -> tuple[int, Mapping[str, str], bytes]:
        nonlocal reg_reqs
        _ = (url, timeout, max_bytes, headers)
        reg_reqs += 1
        return 429, {"Retry-After": "60"}, b""

    reg_store = _InMemoryCooldownStore(now_fn=_now_dt)
    reg_client = PoliteHostHttpClient(
        state_store=reg_store,
        failure_threshold=5,
        now_fn=_now_dt,
        transport=_always_429_60,
        sleeper=_sleep,
        clock=_clock,
    )
    for tk in tickers_20:
        with pytest.raises(RateLimitOrCircuitOpenError):
            reg_client.get_bytes(
                f"https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={tk}"
            )
    assert reg_reqs == 1


def test_cafef_cached_receipt_fallback_and_regulatory_ledger_outage_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 1c: Preserve cached CafeF p1/p2 on refresh failure and refuse 0-row overwrite on outage."""
    raw_dir = tmp_path / "reg_raw"
    cafef_p1 = (
        '<div id="divEvents"><ul><li><span class="timeTitle">11/04/2023 10:00</span>'
        '<a href="/du-lieu/POM-1/pom-kiem-soat.chn" '
        'title="POM: Quyết định đưa cổ phiếu vào diện kiểm soát">POM</a></li></ul></div>'
    ).encode("utf-8")
    cafef_p2 = (
        '<div id="divEvents"><ul><li><span class="timeTitle">10/05/2024 10:00</span>'
        '<a href="/du-lieu/POM-2/pom-han-che.chn" '
        'title="POM: Quyết định đưa vào diện hạn chế giao dịch">POM</a></li></ul></div>'
    ).encode("utf-8")
    write_raw_receipt(raw_dir, "cafef_events/POM_events_p1.html", cafef_p1)
    write_raw_receipt(raw_dir, "cafef_events/POM_events_p2.html", cafef_p2)

    seen_cafef_pages: list[str] = []

    def _cafef_down_vci_corrupt(
        url: str, timeout: float, max_bytes: int, headers: Mapping[str, str]
    ) -> tuple[int, Mapping[str, str], bytes]:
        _ = (timeout, max_bytes, headers)
        if "cafef.vn" in url:
            seen_cafef_pages.append(url)
            return 429, {"Retry-After": "60"}, b""
        # Corrupt JSON must NOT be written to raw_dir cache before parsing!
        return 200, {}, b"{not-valid-json"

    client = PoliteHostHttpClient(
        min_interval_seconds=0.0,
        max_retries=0,
        transport=_cafef_down_vci_corrupt,
        sleeper=lambda _: None,
        clock=lambda: 0.0,
    )
    cands, outcome = collect_ticker_raw_candidates(
        ticker="POM",
        issuer_id="VN_POM",
        current_exchange="HOSE",
        raw_dir=raw_dir,
        client=client,
        use_cache=True,
        fetch_online=True,
        refresh_head_pages=2,
    )
    assert not (raw_dir / "vietcap_iq" / "POM_news_p0.json").exists()
    assert len(cands) == 2
    assert outcome.cafef_event_pages == 2

    # Outage guard in _exec_regulatory_events_ledger_asset must NOT clobber populated ledger!
    data_root = tmp_path / "data_outage"
    cfg_dir = tmp_path / "cfg_outage"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "settings.yaml").write_text(
        "as_of: '2026-06-01'\nsource: fhsc\nstorage:\n  backend: parquet\n",
        encoding="utf-8",
    )
    tickers_5 = ["FPT", "HPG", "VNM", "POM", "DLG"]
    _seed_corporate_issuers(data_root, tickers_5)
    (cfg_dir / "universe_tickers.yaml").write_text(
        str(_yaml.safe_dump({"accounting_regime": "CORPORATE", "tickers": tickers_5})),
        encoding="utf-8",
    )

    out_parquet = data_root / "regulatory_ledger" / "regulatory_events.parquet"
    out_parquet.parent.mkdir(parents=True, exist_ok=True)
    seeded_df = validate_regulatory_events(
        pl.DataFrame(
            [
                {
                    "issuer_id": "VN_POM",
                    "event_date": date(2023, 4, 11),
                    "effective_from": date(2023, 4, 11),
                    "resolution_date": None,
                    "event_type": "CONTROL",
                    "event_stage": "FIRST_ENTRY",
                    "exchange_delisted_from": None,
                    "source_provider": "cafef_events",
                    "source_url": "https://cafef.vn/du-lieu/pom.chn",
                    "raw_headline": "POM: Quyết định đưa cổ phiếu vào diện kiểm soát",
                    "payload_sha256": "a" * 64,
                }
            ],
            schema=REGULATORY_EVENTS_SCHEMA,
        )
    )
    seeded_df.write_parquet(out_parquet)

    def _outage_urlopen(
        url: str, *, timeout_seconds: float, max_bytes: int, headers: Mapping[str, str]
    ) -> tuple[int, Mapping[str, str], bytes]:
        _ = (url, timeout_seconds, max_bytes, headers)
        return 503, {"Retry-After": "60"}, b""

    monkeypatch.setattr(
        regulatory_events_collector, "_default_urlopen_bytes", _outage_urlopen
    )

    paths_res = FinIntelPathsResource(
        project_root=str(tmp_path),
        config_dir=str(cfg_dir),
        data_root=str(data_root),
    )
    state_res = _OfflineStateResource(data_root=str(data_root))
    storage_res = StorageResource(backend="parquet")
    fetcher_online = DisclosureFetcherResource(fetch_online=True)

    with dg.build_asset_context() as asset_ctx:
        with pytest.raises(TransientSourceError):
            _exec_regulatory_events_ledger_asset(
                asset_ctx, paths_res, state_res, storage_res, fetcher_online
            )

    preserved = validate_regulatory_events(pl.read_parquet(out_parquet))
    assert preserved.height == 1


def test_html_parsers_linear_time_on_adversarial_unclosed_tags_and_headline_caps() -> (
    None
):
    """Finding 2a: Multi-hundred-KiB unclosed <tr>/<li>/<tag payloads must parse in <0.5s."""
    bctc_adversarial = b"<table>" + (b"<tr><td>" + b"x" * 60 + b"<td>Q1/2025") * 2800
    assert len(bctc_adversarial) > 200_000
    t0 = time.perf_counter()
    bctc_rows = parse_cafef_bctc_disclosures(
        "FPT",
        bctc_adversarial,
        source_url="https://cafef.vn/du-lieu/Ajax/CongTy/BaoCaoTaiChinh.aspx?sym=FPT",
    )
    bctc_elapsed = time.perf_counter() - t0
    assert bctc_rows == ()
    assert bctc_elapsed < 0.5, (
        f"CafeF BCTC parser took {bctc_elapsed:.3f}s (expected <0.5s)"
    )

    events_adversarial = (
        b"<ul>"
        + (
            b'<li><span class="timeTitle">01/01/2025 10:00</span><a href="/x">'
            + b"y" * 60
            + b"</a>"
        )
        * 2200
    )
    assert len(events_adversarial) > 250_000
    ev_sha = compute_payload_sha256(events_adversarial)
    t1 = time.perf_counter()
    ev_cands = parse_cafef_events_candidates(
        "FPT",
        events_adversarial,
        source_url="https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol=FPT",
        payload_sha256=ev_sha,
    )
    ev_elapsed = time.perf_counter() - t1
    assert ev_cands == []
    assert ev_elapsed < 0.5, (
        f"CafeF events parser took {ev_elapsed:.3f}s (expected <0.5s)"
    )

    # Vietcap news JSON with oversized headline/body & unclosed '<' tags
    vci_adversarial = json.dumps(
        {
            "data": {
                "totalPages": 1,
                "content": [
                    {
                        "newsTitle": "POM: Quyết định đưa cổ phiếu vào diện kiểm soát "
                        + ("A" * 5000),
                        "publicDate": "2025-04-01T10:00:00",
                        "newsFullContent": ("<div attr='" + "z" * 100) * 2000,
                    }
                ],
            }
        }
    ).encode("utf-8")
    vci_sha = compute_payload_sha256(vci_adversarial)
    t2 = time.perf_counter()
    vci_cands, _ = parse_vietcap_news_candidates(
        "POM",
        vci_adversarial,
        source_url="https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker=POM",
        payload_sha256=vci_sha,
    )
    vci_elapsed = time.perf_counter() - t2
    assert vci_elapsed < 0.5
    assert len(vci_cands) == 1
    assert len(vci_cands[0].raw_headline) <= 512
    assert len(vci_cands[0].body_text) <= 4096

    # Verify SUSPENSION resolution split-lookahead preserves exact positive and exclusion behavior
    res_ok = classify_regulatory_headline(
        "AMV: Hết hạn chế GD, hết đình chỉ GD từ ngày 15/05/2025",
        event_date=date(2025, 5, 10),
    )
    assert (
        res_ok is not None
        and res_ok.kind == "RESOLUTION"
        and res_ok.event_type == "SUSPENSION"
    )

    res_excluded = classify_regulatory_headline(
        "POM: Cổ phiếu được giao dịch trở lại dưới dạng chứng khoán bị kiểm soát",
        event_date=date(2025, 5, 10),
    )
    assert (
        res_excluded is not None
        and res_excluded.kind == "EVENT"
        and res_excluded.event_type == "CONTROL"
    )


def test_bisect_board_transfer_delisting_matches_exact_60_day_window_fast() -> None:
    """Finding 2b: Precomputed upgrade_dates + bisect_left filters board transfers in O(M log M)."""
    sha = "b" * 64
    cands: list[RawHeadlineCandidate] = []
    # 3000 board-transfer delisting candidates dated BEFORE the 2025-06-20 HOSE upgrade
    # so the old O(M^2) inner loop scans all 3000 entries before reaching the upgrade!
    for idx in range(3000):
        cands.append(
            RawHeadlineCandidate(
                issuer_id="VN_ABC",
                ticker="ABC",
                event_date=date(2025, 5, 1) + timedelta(days=idx % 45),
                raw_headline=f"ABC: Quyết định hủy niêm yết cổ phiếu trên HNX đợt {idx}",
                source_provider="vietcap_iq",
                source_url="https://iq.vietcap.com.vn/news",
                payload_sha256=sha,
            )
        )
    cands.append(
        RawHeadlineCandidate(
            issuer_id="VN_ABC",
            ticker="ABC",
            event_date=date(2025, 6, 20),
            raw_headline="ABC: Quyết định chấp thuận niêm yết cổ phiếu trên HOSE",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/news",
            payload_sha256=sha,
        )
    )
    # Plus one genuine forced delisting >60 days away (must NOT be filtered out)
    cands.append(
        RawHeadlineCandidate(
            issuer_id="VN_ABC",
            ticker="ABC",
            event_date=date(2022, 4, 10),
            raw_headline="ABC: Quyết định hủy niêm yết cổ phiếu trên HNX",
            source_provider="vietcap_iq",
            source_url="https://iq.vietcap.com.vn/news",
            payload_sha256=sha,
        )
    )
    t0 = time.perf_counter()
    df = build_regulatory_events_table(cands, exchange_by_issuer={"VN_ABC": "HOSE"})
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.4, (
        f"build_regulatory_events_table took {elapsed:.3f}s (O(M^2) scan!)"
    )
    assert df["event_date"].to_list() == [date(2022, 4, 10)]
    assert df["event_type"].to_list() == ["FORCED_DELISTING"]


def test_ssrf_safe_httpx_client_pins_global_ip_disables_trust_env_and_blocks_collectors_rebinding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finding 3: IP-pinned transport blocks non-443, loopback/private DNS, and env proxies across collectors."""
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9999")

    build_fn = getattr(ssrf_guard, "build_ssrf_safe_httpx_client", None)
    assert build_fn is not None, "build_ssrf_safe_httpx_client missing from ssrf_guard"
    assert_fn = getattr(ssrf_guard, "assert_ssrf_safe_httpx_client", None)
    assert assert_fn is not None, (
        "assert_ssrf_safe_httpx_client missing from ssrf_guard"
    )
    backend_cls = getattr(ssrf_guard, "_GlobalIpSyncBackend", None)
    assert backend_cls is not None, "_GlobalIpSyncBackend missing from ssrf_guard"

    with build_fn(timeout_seconds=5.0) as safe_client:
        assert safe_client.trust_env is False
        assert safe_client.follow_redirects is False
        assert_fn(safe_client)

    with httpx.Client(follow_redirects=False) as unpinned_client:
        with pytest.raises(ContractViolationError):
            assert_fn(unpinned_client)

    # _GlobalIpSyncBackend blocks port != 443 and non-global resolved IPs, and connects to pinned IP
    with pytest.raises(ContractViolationError, match="443"):
        backend_cls().connect_tcp("cafef.vn", 8443)

    for bad_ip in ("127.0.0.1", "10.0.0.8", "169.254.169.254", "::ffff:127.0.0.1"):
        bad_backend = backend_cls(
            resolver=lambda host, port, **kw: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", (bad_ip, 443))
            ]
        )
        with pytest.raises(ContractViolationError):
            bad_backend.connect_tcp("cafef.vn", 443)

    connected_targets: list[tuple[str, int]] = []

    def _fake_super_connect_tcp(
        self: httpcore.SyncBackend,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> Any:
        _ = (self, timeout, local_address, socket_options)
        connected_targets.append((host, port))
        raise httpcore.ConnectError("pinned connect reached")

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", _fake_super_connect_tcp)
    pinned_backend = backend_cls(
        resolver=lambda host, port, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ]
    )
    with pytest.raises(httpcore.ConnectError, match="pinned connect reached"):
        pinned_backend.connect_tcp("cafef.vn", 443)
    assert connected_targets == [("93.184.216.34", 443)]

    # Collectors must block loopback DNS resolutions via ssrf_guard (not connect via urllib/proxy)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *a, **kw: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
        ],
    )
    with pytest.raises(ContractViolationError, match="non-global"):
        market_prices_collector._default_urlopen_bytes(
            "https://api-finfo.vndirect.com.vn/v4/stock_prices?q=code:FPT",
            timeout_seconds=2.0,
            max_bytes=1024,
            headers={"User-Agent": "test"},
        )
    with pytest.raises(ContractViolationError, match="non-global"):
        regulatory_events_collector._default_urlopen_bytes(
            "https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol=FPT",
            timeout_seconds=2.0,
            max_bytes=1024,
            headers={"User-Agent": "test"},
        )


def test_fetch_disclosure_bytes_rejects_single_and_stacked_gzip_without_decompressing() -> (
    None
):
    """Finding 4: Unsolicited Content-Encoding ('gzip' & 'gzip, gzip') rejected before reading stream."""
    stacked_bomb = gzip.compress(gzip.compress(b"0" * (2 * 1024 * 1024)))
    assert len(stacked_bomb) < 512

    for encoding_header in ("gzip", "gzip, gzip", "deflate"):
        chunks_yielded = 0

        class _TrackingStream(httpx.SyncByteStream):
            def __iter__(self) -> Iterator[bytes]:
                nonlocal chunks_yielded
                chunks_yielded += 1
                yield stacked_bomb

        def _handler(req: httpx.Request, enc: str = encoding_header) -> httpx.Response:
            assert req.headers.get("accept-encoding") == "identity"
            return httpx.Response(
                200,
                headers={"Content-Encoding": enc},
                stream=_TrackingStream(),
            )

        with httpx.Client(
            transport=httpx.MockTransport(_handler), follow_redirects=False
        ) as client:
            with pytest.raises(ContractViolationError, match="Content-Encoding"):
                fetch_disclosure_bytes_with_retry(
                    "https://iq.vietcap.com.vn/api/iq-insight-service/v1/company/FPT/financial-statement?section=BALANCE_SHEET",
                    client=client,
                    max_bytes=1024,
                    max_retries=0,
                )
            assert chunks_yielded == 0

            with pytest.raises(ContractViolationError, match="Content-Encoding"):
                ssrf_guard.fetch_guarded_https_bytes(
                    "https://cafef.vn/du-lieu/bctc.chn",
                    client=client,
                    resolver=lambda h, p, **kw: [
                        (
                            socket.AF_INET,
                            socket.SOCK_STREAM,
                            6,
                            "",
                            ("93.184.216.34", 443),
                        )
                    ],
                    max_bytes=1024,
                )
            assert chunks_yielded == 0
