"""SSRF-hardened HTTPS validation, IP-pinned transport, and bounded raw byte streaming.

Verified Sources:
- OWASP Server-Side Request Forgery Prevention Cheat Sheet:
  https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html
- Python ``ipaddress`` & ``socket.getaddrinfo`` standard library documentation:
  https://docs.python.org/3/library/ipaddress.html
- HTTPX / HTTPCore Official Documentation (``follow_redirects=False``, ``trust_env=False``,
  custom ``httpcore.SyncBackend``, ``iter_raw()`` streaming):
  https://www.python-httpx.org/api/
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import math
import socket
import ssl
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import urlsplit

import certifi
import httpcore
import httpx

from finintel.exceptions import (
    ContractViolationError,
    RateLimitOrCircuitOpenError,
    TransientSourceError,
)

MAX_HTML_JSON_BYTES = 5_242_880
MAX_PDF_BYTES = 52_428_800
DEFAULT_HTTPS_TIMEOUT_SECONDS = 15.0
DEFAULT_DNS_TIMEOUT_SECONDS = 5.0

DISCLOSURE_SOURCE_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "iq.vietcap.com.vn",
        "s.cafef.vn",
        "cafef.vn",
    }
)

DEFAULT_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "iq.vietcap.com.vn",
        "s.cafef.vn",
        "cafef.vn",
        "static2.vietstock.vn",
        "staticfile.hsx.vn",
        "www.hsx.vn",
        "hsx.vn",
        "www.hnx.vn",
        "hnx.vn",
        "congbothongtin.ssc.gov.vn",
        "finfo-api.vndirect.com.vn",
        "api-finfo.vndirect.com.vn",
        "api.fiinquant.vn",
        "open-api.fhsc.com.vn",
    }
)

AddrInfoResolver = Callable[..., Sequence[tuple[object, ...]]]

_DNS_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=8, thread_name_prefix="finintel-ssrf-dns"
)


class DisclosureCooldownStoreProtocol(Protocol):
    """Structural protocol for shared PostgreSQL or offline test disclosure cooldowns."""

    def active_disclosure_cooldown_until(
        self, provider_key: str, *, now: datetime | None = None
    ) -> datetime | None: ...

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
    ) -> dict[str, object]: ...

    def reset_disclosure_cooldown(self, provider_key: str) -> None: ...


class HostCircuitBreaker:
    """Per-host consecutive-failure circuit breaker backed by optional ``state_store``."""

    def __init__(
        self,
        *,
        state_store: DisclosureCooldownStoreProtocol | None = None,
        failure_threshold: int = 5,
        cooldown_seconds: float = 900.0,
        backoff_max_seconds: float = 20.0,
        clock: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.state_store = state_store
        self.failure_threshold = max(0, int(failure_threshold))
        self.cooldown_seconds = max(0.0, float(cooldown_seconds))
        self.backoff_max_seconds = max(0.0, float(backoff_max_seconds))
        self._clock = clock
        self._now_fn: Callable[[], datetime] = (
            now_fn if now_fn is not None else (lambda: datetime.now(UTC))
        )
        self._failures: dict[str, int] = {}
        self._circuit_until: dict[str, float] = {}

    def check_before_request(self, host: str) -> None:
        clean_host = host.strip().lower()
        circuit_until = self._circuit_until.get(clean_host)
        if circuit_until is not None and self._clock() < circuit_until:
            raise RateLimitOrCircuitOpenError(
                f"Host {clean_host!r} circuit breaker is open."
            )
        if self.state_store is not None and self.cooldown_seconds > 0:
            cd_until = self.state_store.active_disclosure_cooldown_until(
                clean_host, now=self._now_fn()
            )
            if cd_until is not None:
                raise RateLimitOrCircuitOpenError(
                    f"Host {clean_host!r} is in cooldown until {cd_until.isoformat()}."
                )

    def record_success(self, host: str) -> None:
        clean_host = host.strip().lower()
        self._failures[clean_host] = 0
        self._circuit_until.pop(clean_host, None)
        if self.state_store is not None:
            self.state_store.reset_disclosure_cooldown(clean_host)

    def record_failure(
        self,
        host: str,
        *,
        retry_after_seconds: float | None = None,
        http_status: int | None = None,
        error_type: str | None = None,
    ) -> None:
        clean_host = host.strip().lower()
        count = self._failures.get(clean_host, 0) + 1
        self._failures[clean_host] = count
        force_cd = (
            retry_after_seconds is not None
            and retry_after_seconds > self.backoff_max_seconds
        )
        if force_cd or (self.failure_threshold > 0 and count >= self.failure_threshold):
            dur = max(self.cooldown_seconds, retry_after_seconds or 0.0)
            if dur > 0:
                self._circuit_until[clean_host] = self._clock() + dur
        if self.state_store is not None and (force_cd or self.failure_threshold > 0):
            self.state_store.record_disclosure_failure(
                clean_host,
                failure_threshold=max(1, self.failure_threshold),
                cooldown_seconds=self.cooldown_seconds,
                retry_after_seconds=retry_after_seconds,
                http_status=http_status,
                error_type=error_type,
                force_cooldown=force_cd,
                now=self._now_fn(),
            )


def _resolve_addrinfo_bounded(
    host: str,
    port: int,
    *,
    resolver: AddrInfoResolver | None = None,
    dns_timeout_seconds: float = DEFAULT_DNS_TIMEOUT_SECONDS,
) -> Sequence[tuple[object, ...]]:
    if resolver is not None:
        return resolver(host, port, type=socket.SOCK_STREAM)
    fut = _DNS_EXECUTOR.submit(
        lambda: socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    )
    return fut.result(timeout=max(0.05, float(dns_timeout_seconds)))


def validate_global_ip(
    raw_ip: str,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Parse ``raw_ip`` and reject any non-global, private, loopback, or metadata IP."""
    cleaned = raw_ip.strip().split("%", 1)[0]
    try:
        parsed = ipaddress.ip_address(cleaned)
    except ValueError as exc:
        raise ContractViolationError(
            f"Resolved network address {raw_ip!r} is not a valid IP literal."
        ) from exc

    check_ip: ipaddress.IPv4Address | ipaddress.IPv6Address = parsed
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        check_ip = parsed.ipv4_mapped

    if not check_ip.is_global or (
        check_ip.is_private
        or check_ip.is_loopback
        or check_ip.is_link_local
        or check_ip.is_multicast
        or check_ip.is_reserved
        or check_ip.is_unspecified
    ):
        raise ContractViolationError(
            f"Blocked SSRF attempt to non-global IP address: {check_ip}."
        )
    return parsed


def validate_https_allowlisted_url(
    url: str,
    *,
    allowed_hosts: Collection[str] = DEFAULT_ALLOWED_HOSTS,
) -> tuple[str, str]:
    """Validate ``https://`` scheme, port ``443``, no credentials, and host allowlist."""
    if not isinstance(url, str) or not url.strip() or any(ch.isspace() for ch in url):
        raise ContractViolationError("External URL must be a non-empty HTTPS URL.")
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise ContractViolationError("External URL must use the HTTPS scheme.")
    if parsed.username is not None or parsed.password is not None:
        raise ContractViolationError(
            "External URL cannot include embedded credentials."
        )
    host = parsed.hostname.lower() if parsed.hostname is not None else ""
    normalized_allowlist = {h.strip().lower() for h in allowed_hosts if h.strip()}
    if not host or host not in normalized_allowlist:
        raise ContractViolationError(
            f"External host {host!r} is not in the HTTPS allowlist."
        )
    if parsed.port not in (None, 443):
        raise ContractViolationError(
            "External URL must use the standard HTTPS port 443."
        )
    return url, host


def validate_https_url_and_resolve_global_ips(
    url: str,
    *,
    allowed_hosts: Collection[str] = DEFAULT_ALLOWED_HOSTS,
    resolver: AddrInfoResolver | None = None,
    dns_timeout_seconds: float = DEFAULT_DNS_TIMEOUT_SECONDS,
) -> tuple[str, tuple[str, ...]]:
    """Validate HTTPS allowlist and verify EVERY DNS-resolved IP for ``host:443`` is global."""
    validated_url, host = validate_https_allowlisted_url(
        url, allowed_hosts=allowed_hosts
    )
    try:
        infos = _resolve_addrinfo_bounded(
            host,
            443,
            resolver=resolver,
            dns_timeout_seconds=dns_timeout_seconds,
        )
    except (OSError, concurrent.futures.TimeoutError) as exc:
        raise ContractViolationError(
            f"Unable to resolve external host {host!r} for SSRF verification."
        ) from exc

    resolved_ips: list[str] = []
    for entry in infos:
        if len(entry) < 5 or not isinstance(entry[4], tuple) or not entry[4]:
            continue
        ip_str = str(entry[4][0])
        validate_global_ip(ip_str)
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    if not resolved_ips:
        raise ContractViolationError(
            f"External host {host!r} resolved to zero IP addresses."
        )
    return validated_url, tuple(resolved_ips)


class _GlobalIpSyncBackend(httpcore.SyncBackend):
    """Resolve DNS once per TCP connect, validate all IPs are global, and connect to a validated IP."""

    def __init__(
        self,
        resolver: AddrInfoResolver | None = None,
        *,
        dns_timeout_seconds: float = DEFAULT_DNS_TIMEOUT_SECONDS,
    ) -> None:
        super().__init__()
        self._resolver = resolver
        self._dns_timeout_seconds = max(0.05, float(dns_timeout_seconds))

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        if port != 443:
            raise ContractViolationError(
                f"External TCP connection must target standard HTTPS port 443, got {port}."
            )
        eff_dns_timeout = (
            min(self._dns_timeout_seconds, timeout)
            if timeout is not None and timeout > 0
            else self._dns_timeout_seconds
        )
        try:
            infos = _resolve_addrinfo_bounded(
                host,
                port,
                resolver=self._resolver,
                dns_timeout_seconds=eff_dns_timeout,
            )
        except (OSError, concurrent.futures.TimeoutError) as exc:
            raise httpcore.ConnectError(
                f"Unable to resolve external host {host!r}: {exc}"
            ) from exc

        validated_ips: list[str] = []
        for entry in infos:
            if len(entry) >= 5 and isinstance(entry[4], tuple) and entry[4]:
                ip_str = str(entry[4][0])
                validate_global_ip(ip_str)
                if ip_str not in validated_ips:
                    validated_ips.append(ip_str)
        if not validated_ips:
            raise ContractViolationError(
                f"External host {host!r} resolved to zero IP addresses."
            )

        last_exc: Exception | None = None
        for ip_str in validated_ips:
            try:
                return super().connect_tcp(
                    ip_str,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_exc = exc
        assert last_exc is not None
        raise last_exc


class _GlobalIpHTTPTransport(httpx.HTTPTransport):
    """HTTPX transport whose ``httpcore.ConnectionPool`` pins validated global IPs per TCP connect."""

    def __init__(
        self,
        *,
        resolver: AddrInfoResolver | None = None,
        dns_timeout_seconds: float = DEFAULT_DNS_TIMEOUT_SECONDS,
    ) -> None:
        super().__init__(verify=True, trust_env=False)
        self._pool.close()
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl.create_default_context(cafile=certifi.where()),
            max_connections=100,
            max_keepalive_connections=20,
            keepalive_expiry=5.0,
            network_backend=_GlobalIpSyncBackend(
                resolver=resolver, dns_timeout_seconds=dns_timeout_seconds
            ),
        )


def build_ssrf_safe_httpx_client(
    *,
    timeout_seconds: float = DEFAULT_HTTPS_TIMEOUT_SECONDS,
    resolver: AddrInfoResolver | None = None,
) -> httpx.Client:
    """Create an SSRF-hardened ``httpx.Client`` with ``trust_env=False`` and IP-pinned transport."""
    return httpx.Client(
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(float(timeout_seconds)),
        transport=_GlobalIpHTTPTransport(resolver=resolver),
    )


def assert_ssrf_safe_httpx_client(client: httpx.Client) -> None:
    """Reject non-MockTransport clients that enable redirects, env trust, mounts, or unpinned transport."""
    if client.follow_redirects:
        raise ContractViolationError(
            "Guarded HTTP client must keep follow_redirects=False."
        )
    transport = getattr(client, "_transport", None)
    if isinstance(transport, httpx.MockTransport):
        return
    if client.trust_env:
        raise ContractViolationError("Guarded HTTP client must set trust_env=False.")
    if getattr(client, "_mounts", None):
        raise ContractViolationError(
            "Guarded HTTP client cannot configure custom proxy/mount transports."
        )
    if not isinstance(transport, _GlobalIpHTTPTransport):
        raise ContractViolationError(
            "Guarded HTTP client must use build_ssrf_safe_httpx_client()."
        )


def validate_identity_content_encoding(
    response: httpx.Response, source_url: str
) -> None:
    """Reject any unsolicited non-identity ``Content-Encoding`` header tokens."""
    encodings = [
        token.strip().lower()
        for token in response.headers.get_list("content-encoding", split_commas=True)
        if token.strip()
    ]
    if any(enc != "identity" for enc in encodings):
        raise ContractViolationError(
            f"Blocked unsolicited Content-Encoding {', '.join(encodings)!r} from {source_url!r}."
        )


def read_bounded_raw_bytes(
    response: httpx.Response,
    *,
    max_bytes: int,
    error_message: str,
    content_length_error_fmt: str | None = None,
) -> bytes:
    """Stream raw response bytes without automatic decompression, enforcing ``max_bytes``."""
    content_length_raw = response.headers.get("content-length")
    if content_length_raw is not None:
        try:
            declared_len = int(content_length_raw)
        except ValueError:
            declared_len = -1
        if declared_len > max_bytes:
            msg = (
                content_length_error_fmt.format(
                    declared_len=declared_len, max_bytes=max_bytes
                )
                if content_length_error_fmt is not None
                else error_message
            )
            raise ContractViolationError(msg)
    chunks: list[bytes] = []
    total = 0
    byte_chunks = (
        response.iter_bytes() if response.is_stream_consumed else response.iter_raw()
    )
    for chunk in byte_chunks:
        total += len(chunk)
        if total > max_bytes:
            raise ContractViolationError(error_message)
        chunks.append(chunk)
    return b"".join(chunks)


def fetch_guarded_https_bytes(
    url: str,
    *,
    allowed_hosts: Collection[str] = DEFAULT_ALLOWED_HOSTS,
    max_bytes: int = MAX_HTML_JSON_BYTES,
    timeout_seconds: float = DEFAULT_HTTPS_TIMEOUT_SECONDS,
    client: httpx.Client | None = None,
    resolver: AddrInfoResolver | None = None,
    headers: Mapping[str, str] | None = None,
) -> bytes:
    """Fetch HTTPS bytes enforcing DNS global IPs, no redirects, identity encoding & max_bytes."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ContractViolationError("max_bytes must be a positive integer.")
    if (
        isinstance(timeout_seconds, bool)
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0.0
    ):
        raise ContractViolationError("timeout_seconds must be a positive finite float.")

    is_mock_client = client is not None and isinstance(
        getattr(client, "_transport", None), httpx.MockTransport
    )
    if is_mock_client:
        validated_url, _ = validate_https_url_and_resolve_global_ips(
            url, allowed_hosts=allowed_hosts, resolver=resolver
        )
    else:
        validated_url, _ = validate_https_allowlisted_url(
            url, allowed_hosts=allowed_hosts
        )

    merged_headers = {
        k: v for k, v in (headers or {}).items() if k.lower() != "accept-encoding"
    }
    merged_headers["Accept-Encoding"] = "identity"

    owns_client = client is None
    active_client = (
        build_ssrf_safe_httpx_client(timeout_seconds=timeout_seconds, resolver=resolver)
        if client is None
        else client
    )
    try:
        assert_ssrf_safe_httpx_client(active_client)
        with active_client.stream(
            "GET", validated_url, headers=merged_headers
        ) as response:
            if 300 <= response.status_code < 400 or "location" in response.headers:
                raise ContractViolationError(
                    f"Blocked HTTP redirect ({response.status_code}) from {validated_url!r}."
                )
            validate_identity_content_encoding(response, validated_url)
            response.raise_for_status()
            return read_bounded_raw_bytes(
                response,
                max_bytes=max_bytes,
                error_message=f"Streamed payload exceeds {max_bytes} bytes limit.",
                content_length_error_fmt=(
                    "Remote payload Content-Length ({declared_len}) exceeds {max_bytes} bytes."
                ),
            )
    finally:
        if owns_client:
            active_client.close()


def fetch_ssrf_safe_response_bytes(
    url: str,
    *,
    allowed_hosts: Collection[str],
    timeout_seconds: float,
    max_bytes: int,
    headers: Mapping[str, str],
    payload_label: str,
) -> tuple[int, dict[str, str], bytes]:
    """Stream an allowlisted HTTPS GET via IP-pinned transport, returning ``(status, headers, body)``."""
    validated, _ = validate_https_allowlisted_url(url, allowed_hosts=allowed_hosts)
    req_headers = {k: v for k, v in headers.items() if k.lower() != "accept-encoding"}
    req_headers["Accept-Encoding"] = "identity"
    try:
        with build_ssrf_safe_httpx_client(timeout_seconds=timeout_seconds) as client:
            with client.stream("GET", validated, headers=req_headers) as response:
                if 300 <= response.status_code < 400 or "location" in response.headers:
                    raise ContractViolationError(
                        f"HTTP redirect ({response.status_code}) blocked by SSRF policy for {validated!r}."
                    )
                validate_identity_content_encoding(response, validated)
                resp_headers = {str(k): str(v) for k, v in response.headers.items()}
                if response.status_code >= 400:
                    return int(response.status_code), resp_headers, b""
                body = read_bounded_raw_bytes(
                    response,
                    max_bytes=max_bytes,
                    error_message=f"{payload_label} exceeds {max_bytes} bytes for {validated}.",
                )
                return int(response.status_code), resp_headers, body
    except httpx.TransportError as exc:
        raise TransientSourceError(f"Network failure for {validated}: {exc}") from exc
