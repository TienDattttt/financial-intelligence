"""SSRF-pinned, wall-clock-bounded HTTP transport and test bulkheads for outgoing webhooks.

Verified Sources:
- OWASP Server-Side Request Forgery Prevention Cheat Sheet (IP pinning against DNS rebinding,
  FQDN validation, generic error responses, ``trust_env=False``).
- FinIntel Security Audit Run-1 (C-01, C-04, C-13).
"""

from __future__ import annotations

import concurrent.futures
import socket
import ssl
import threading
import time
from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING, Any

from finintel.ingestion.ssrf_guard import AddrInfoResolver

if TYPE_CHECKING:
    from fastapi import Request

    from finintel.auth.rate_limit import AuthRateLimiter

WEBHOOK_TEST_BULKHEAD = threading.Semaphore(4)

_DNS_RESOLVER_POOL = concurrent.futures.ThreadPoolExecutor(
    max_workers=8,
    thread_name_prefix="finintel-webhook-dns",
)


def resolve_host_bounded(
    resolve_fn: AddrInfoResolver,
    host: str,
    *,
    timeout_seconds: float = 2.0,
    error_factory: type[Exception],
    generic_message: str = "Webhook URL failed security validation.",
) -> Sequence[tuple[object, ...]]:
    """Resolve ``host`` on port 443 within a bounded wall-clock timeout."""
    fut = _DNS_RESOLVER_POOL.submit(resolve_fn, host, 443, type=socket.SOCK_STREAM)
    try:
        return fut.result(timeout=max(0.05, float(timeout_seconds)))
    except (concurrent.futures.TimeoutError, OSError) as exc:
        raise error_factory(generic_message) from exc


def build_pinned_deadline_webhook_client(
    *,
    expected_host: str,
    pinned_ip: str,
    deadline: float,
    timeout_seconds: float,
    ssrf_error_cls: type[Exception],
) -> Any:
    """Create an ``httpx.Client`` pinned to ``pinned_ip`` with a hard monotonic deadline."""
    import httpcore
    import httpx as httpx_mod

    clean_expected = expected_host.strip("[]").lower()

    class _DeadlineStream(httpcore.NetworkStream):
        def __init__(self, inner: httpcore.NetworkStream) -> None:
            self._inner = inner

        def _rem(self, op_timeout: float | None, exc_cls: type[Exception]) -> float:
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                raise exc_cls("Webhook total wall-clock deadline exceeded.")
            return rem if op_timeout is None else min(op_timeout, rem)

        def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
            return self._inner.read(
                max_bytes, timeout=self._rem(timeout, httpcore.ReadTimeout)
            )

        def write(self, buffer: bytes, timeout: float | None = None) -> None:
            self._inner.write(buffer, timeout=self._rem(timeout, httpcore.WriteTimeout))

        def close(self) -> None:
            self._inner.close()

        def start_tls(
            self,
            ssl_context: ssl.SSLContext,
            server_hostname: str | None = None,
            timeout: float | None = None,
        ) -> httpcore.NetworkStream:
            return _DeadlineStream(
                self._inner.start_tls(
                    ssl_context,
                    server_hostname=server_hostname,
                    timeout=self._rem(timeout, httpcore.ConnectTimeout),
                )
            )

        def get_extra_info(self, info: str) -> Any:
            return self._inner.get_extra_info(info)

    class _PinnedDeadlineBackend(httpcore.SyncBackend):
        def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Any = None,
        ) -> httpcore.NetworkStream:
            if host.strip("[]").lower() != clean_expected or port != 443:
                raise ssrf_error_cls("Webhook URL failed security validation.")
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                raise httpcore.ConnectTimeout(
                    "Webhook total wall-clock deadline exceeded."
                )
            eff = rem if timeout is None else min(timeout, rem)
            inner = super().connect_tcp(
                pinned_ip,
                443,
                timeout=eff,
                local_address=local_address,
                socket_options=socket_options,
            )
            return _DeadlineStream(inner)

    class _CoreResponseStream(httpx_mod.SyncByteStream):
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __iter__(self) -> Iterator[bytes]:
            yield from self._inner

        def close(self) -> None:
            if hasattr(self._inner, "close"):
                self._inner.close()

    class _PinnedDeadlineTransport(httpx_mod.BaseTransport):
        def __init__(self) -> None:
            ssl_ctx = httpx_mod.create_ssl_context(verify=True, trust_env=False)
            self._pool = httpcore.ConnectionPool(
                ssl_context=ssl_ctx,
                max_connections=1,
                max_keepalive_connections=0,
                network_backend=_PinnedDeadlineBackend(),
            )

        def handle_request(self, request: httpx_mod.Request) -> httpx_mod.Response:
            req = httpcore.Request(
                method=request.method,
                url=httpcore.URL(
                    scheme=request.url.raw_scheme,
                    host=request.url.raw_host,
                    port=request.url.port,
                    target=request.url.raw_path,
                ),
                headers=request.headers.raw,
                content=request.stream,
                extensions=request.extensions,
            )
            resp = self._pool.handle_request(req)
            return httpx_mod.Response(
                status_code=resp.status,
                headers=resp.headers,
                stream=_CoreResponseStream(resp.stream),
                extensions=resp.extensions,
            )

        def close(self) -> None:
            self._pool.close()

    return httpx_mod.Client(
        follow_redirects=False,
        trust_env=False,
        timeout=httpx_mod.Timeout(max(0.05, float(timeout_seconds))),
        transport=_PinnedDeadlineTransport(),
    )


def resolve_webhook_test_limiter(request: "Request") -> "AuthRateLimiter":
    """Return shared sliding-window rate limiter (5 probes/min) for webhook test endpoints."""
    from finintel.auth.rate_limit import AuthRateLimiter
    from finintel.serving.cache import resolve_valkey_url

    limiter = getattr(request.app.state, "_webhook_test_rate_limiter", None)
    if limiter is None:
        limiter = AuthRateLimiter(
            valkey_url=resolve_valkey_url(),
            max_attempts=5,
            window_seconds=60,
            key_prefix="finintel:alerts:webhook_test",
        )
        request.app.state._webhook_test_rate_limiter = limiter
    return limiter


__all__ = [
    "WEBHOOK_TEST_BULKHEAD",
    "build_pinned_deadline_webhook_client",
    "resolve_host_bounded",
    "resolve_webhook_test_limiter",
]
