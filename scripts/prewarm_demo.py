"""Post-deploy cache pre-warmer and latency/completeness smoke gate for FinIntel.

Verified Sources:
- httpx Official Documentation (``httpx==0.28.1``):
  https://www.python-httpx.org/
- FinIntel CONSTRAINTS.md serving latency & data-completeness gates.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass

import httpx

DEFAULT_TICKERS: tuple[str, ...] = ("FPT", "HPG", "VNM", "MWG", "GAS")


@dataclass(frozen=True)
class ProbeResult:
    """Single HTTP probe measurement."""

    path: str
    status: int
    pass1_ms: float
    pass2_ms: float
    cache_header: str | None
    cf_cache: str | None
    process_ms: str | None
    size_bytes: int


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def build_probe_paths(tickers: tuple[str, ...]) -> list[str]:
    """Assemble the ordered list of critical UI endpoints to warm and measure."""
    paths = [
        "/api/v1/snapshot/overview",
        "/api/v2/meta/periods",
        "/api/v2/meta/dictionary",
        "/api/v2/sectors/risk-summary",
        "/api/v1/screener?limit=50&offset=0",
        "/api/v1/issuers?limit=200&offset=0",
    ]
    for ticker in tickers:
        clean = ticker.strip().upper()
        if not clean:
            continue
        paths.extend(
            [
                f"/api/v1/companies/{clean}/profile",
                f"/api/v2/companies/{clean}/benchmarks/summary",
                f"/api/v2/companies/{clean}/statements?statement_type=INCOME_STATEMENT",
                f"/api/v1/companies/{clean}/benchmarks?metric_name=roe_total",
                f"/api/v2/companies/{clean}/market-overlay",
            ]
        )
    return paths


def run_prewarm_and_smoke(
    base_url: str,
    *,
    tickers: tuple[str, ...] = DEFAULT_TICKERS,
    timeout_seconds: float = 60.0,
    max_p95_ms: float = 500.0,
    require_cache: bool = False,
    require_market_overlay: bool = False,
) -> tuple[int, dict[str, object]]:
    """Run readiness check, two-pass warm/measure loop, and enforce latency/data gates."""
    root = base_url.rstrip("/")
    failures: list[str] = []
    results: list[ProbeResult] = []
    overlay_counts: dict[str, int] = {}

    headers = {"Accept": "application/json", "Accept-Encoding": "gzip, br"}
    with httpx.Client(
        base_url=root,
        headers=headers,
        timeout=timeout_seconds,
        follow_redirects=True,
    ) as client:
        ready_resp = client.get("/health/ready")
        if ready_resp.status_code != 200:
            failures.append(f"/health/ready returned HTTP {ready_resp.status_code}")
            ready_json: dict[str, object] = {}
        else:
            parsed_ready = ready_resp.json()
            ready_json = parsed_ready if isinstance(parsed_ready, dict) else {}
            if ready_json.get("status") != "ready":
                failures.append(f"/health/ready status={ready_json.get('status')!r}")
            if require_cache and ready_json.get("cache_enabled") is not True:
                failures.append("Valkey L2 cache is disabled (cache_enabled != true)")

        probe_paths = build_probe_paths(tickers)
        for path in probe_paths:
            t1 = time.perf_counter()
            r1 = client.get(path)
            ms1 = (time.perf_counter() - t1) * 1000.0

            t2 = time.perf_counter()
            r2 = client.get(path)
            ms2 = (time.perf_counter() - t2) * 1000.0

            if r1.status_code != 200 or r2.status_code != 200:
                failures.append(
                    f"{path} returned HTTP {r1.status_code}/{r2.status_code}"
                )
            if path.endswith("/market-overlay") and r2.status_code == 200:
                body = r2.json()
                series = body.get("price_series") if isinstance(body, dict) else None
                ticker_slug = path.split("/")[4]
                overlay_counts[ticker_slug] = (
                    len(series) if isinstance(series, list) else 0
                )

            results.append(
                ProbeResult(
                    path=path,
                    status=r2.status_code,
                    pass1_ms=round(ms1, 1),
                    pass2_ms=round(ms2, 1),
                    cache_header=r2.headers.get("X-Cache"),
                    cf_cache=r2.headers.get("cf-cache-status"),
                    process_ms=r2.headers.get("x-process-time-ms"),
                    size_bytes=len(r2.content),
                )
            )

    warm_latencies = [item.pass2_ms for item in results if item.status == 200]
    p50_ms = round(_percentile(warm_latencies, 50.0), 1)
    p95_ms = round(_percentile(warm_latencies, 95.0), 1)
    max_ms = round(max(warm_latencies) if warm_latencies else 0.0, 1)

    if max_p95_ms > 0 and p95_ms > max_p95_ms:
        failures.append(
            f"Warm p95 latency {p95_ms:.1f} ms exceeded budget {max_p95_ms:.1f} ms"
        )
    if require_market_overlay and not any(cnt > 0 for cnt in overlay_counts.values()):
        failures.append(
            f"Market overlay returned empty price_series for all tickers: {overlay_counts}"
        )

    summary: dict[str, object] = {
        "base_url": root,
        "ready": ready_json,
        "warm_p50_ms": p50_ms,
        "warm_p95_ms": p95_ms,
        "warm_max_ms": max_ms,
        "overlay_price_counts": overlay_counts,
        "probes": [
            {
                "path": item.path,
                "status": item.status,
                "pass1_ms": item.pass1_ms,
                "pass2_ms": item.pass2_ms,
                "x_cache": item.cache_header,
                "cf_cache": item.cf_cache,
                "x_process_time_ms": item.process_ms,
                "size_bytes": item.size_bytes,
            }
            for item in results
        ],
        "failures": failures,
        "status": "PASS" if not failures else "FAIL",
    }
    return (0 if not failures else 1), summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Warm FinIntel caches and enforce post-deploy latency/completeness gates."
    )
    parser.add_argument(
        "--base-url",
        required=True,
        help="Target API or frontend base URL (e.g. https://api.finintel.vn).",
    )
    parser.add_argument(
        "--tickers",
        default=",".join(DEFAULT_TICKERS),
        help="Comma-separated showcase tickers to warm (default: FPT,HPG,VNM,MWG,GAS).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Per-request HTTP timeout in seconds (default: 60).",
    )
    parser.add_argument(
        "--max-p95-ms",
        type=float,
        default=500.0,
        help="Maximum allowed warm p95 latency in milliseconds (0 disables budget).",
    )
    parser.add_argument(
        "--require-cache",
        action="store_true",
        help="Fail if /health/ready reports cache_enabled != true.",
    )
    parser.add_argument(
        "--require-market-overlay",
        action="store_true",
        help="Fail if /market-overlay returns empty price_series for all showcase tickers.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON summary.",
    )
    args = parser.parse_args(argv)
    tickers = tuple(t.strip().upper() for t in args.tickers.split(",") if t.strip())
    code, summary = run_prewarm_and_smoke(
        args.base_url,
        tickers=tickers,
        timeout_seconds=args.timeout,
        max_p95_ms=args.max_p95_ms,
        require_cache=args.require_cache,
        require_market_overlay=args.require_market_overlay,
    )

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"[prewarm_demo] {summary['status']} | base={summary['base_url']} | "
            f"warm p50={summary['warm_p50_ms']}ms p95={summary['warm_p95_ms']}ms max={summary['warm_max_ms']}ms"
        )
        raw_probes = summary["probes"]
        if isinstance(raw_probes, list):
            for p in raw_probes:
                if isinstance(p, dict):
                    print(
                        f"  HTTP {p['status']} | 1st={p['pass1_ms']}ms 2nd={p['pass2_ms']}ms "
                        f"| x-cache={p['x_cache']} cf={p['cf_cache']} | {p['path']}"
                    )
        raw_failures = summary["failures"]
        if isinstance(raw_failures, list) and raw_failures:
            print("Failures:", file=sys.stderr)
            for msg in raw_failures:
                print(f"  - {msg}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
