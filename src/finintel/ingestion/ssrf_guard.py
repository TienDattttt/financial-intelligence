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
import hashlib
import ipaddress
import math
import socket
import ssl
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO, Protocol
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
AGENT_MAX_PDF_BYTES = 20_971_520
DEFAULT_HTTPS_TIMEOUT_SECONDS = 15.0
DEFAULT_TOTAL_TIMEOUT_SECONDS = 20.0
DEFAULT_DNS_TIMEOUT_SECONDS = 5.0
MAX_PINNED_IP_ATTEMPTS = 2

DISCLOSURE_SOURCE_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "iq.vietcap.com.vn",
        "s.cafef.vn",
        "cafef.vn",
    }
)

AGENT_PDF_ALLOWED_HOSTS: frozenset[str] = frozenset(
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

AGENT_HTML_FALLBACK_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "s.cafef.vn",
        "cafef.vn",
        "iq.vietcap.com.vn",
    }
)

DEFAULT_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "iq.vietcap.com.vn",
        "s.cafef.vn",
        "cafef.vn",
        "cafefnew.mediacdn.vn",
        "static2.vietstock.vn",
        "staticfile.hsx.vn",
        "www.hsx.vn",
        "hsx.vn",
        "www.hnx.vn",
        "hnx.vn",
        "congbothongtin.ssc.gov.vn",
        "rdp.ssc.gov.vn",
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


_BLOCKED_IPV6_NETS: tuple[ipaddress.IPv6Network, ...] = (
    ipaddress.IPv6Network("64:ff9b::/96"),  # RFC 6052 Well-Known NAT64
    ipaddress.IPv6Network("64:ff9b:1::/48"),  # RFC 8215 Local-Use NAT64
    ipaddress.IPv6Network("100::/64"),  # RFC 6666 Discard-Only
)


def _assert_single_global_ip(
    candidate: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> None:
    if isinstance(candidate, ipaddress.IPv6Address):
        for net in _BLOCKED_IPV6_NETS:
            if candidate in net:
                raise ContractViolationError(
                    f"Blocked SSRF attempt to reserved/NAT64 IPv6 address: {candidate}."
                )
    if not candidate.is_global or (
        candidate.is_private
        or candidate.is_loopback
        or candidate.is_link_local
        or candidate.is_multicast
        or candidate.is_reserved
        or candidate.is_unspecified
    ):
        raise ContractViolationError(
            f"Blocked SSRF attempt to non-global IP address: {candidate}."
        )


def validate_global_ip(
    raw_ip: str,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Parse ``raw_ip`` and reject any non-global, private, NAT64, 6to4/Teredo, or metadata IP."""
    cleaned = raw_ip.strip().split("%", 1)[0]
    try:
        parsed = ipaddress.ip_address(cleaned)
    except ValueError as exc:
        raise ContractViolationError(
            f"Resolved network address {raw_ip!r} is not a valid IP literal."
        ) from exc

    if isinstance(parsed, ipaddress.IPv6Address):
        if parsed.ipv4_mapped is not None:
            _assert_single_global_ip(parsed.ipv4_mapped)
            return parsed
        if parsed.sixtofour is not None:
            _assert_single_global_ip(parsed.sixtofour)
        if parsed.teredo is not None:
            server_ip, client_ip = parsed.teredo
            _assert_single_global_ip(server_ip)
            _assert_single_global_ip(client_ip)
    _assert_single_global_ip(parsed)
    return parsed


def validate_https_allowlisted_url(
    url: str,
    *,
    allowed_hosts: Collection[str] = DEFAULT_ALLOWED_HOSTS,
) -> tuple[str, str]:
    """Validate ``https://`` scheme, port ``443``, no control chars/credentials, and host allowlist."""
    if (
        not isinstance(url, str)
        or not url.strip()
        or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url)
    ):
        raise ContractViolationError(
            "External URL must be a non-empty HTTPS URL without whitespace or control characters."
        )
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


def _validate_positive_timeout(value: float, label: str) -> float:
    if isinstance(value, bool) or not math.isfinite(value) or value <= 0.0:
        raise ContractViolationError(f"{label} must be a positive finite float.")
    return float(value)


class _DeadlineStream(httpcore.NetworkStream):
    """Wrap an ``httpcore.NetworkStream`` with a hard monotonic wall-clock deadline."""

    def __init__(
        self,
        inner: httpcore.NetworkStream,
        *,
        deadline: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._inner = inner
        self._deadline = deadline
        self._clock = clock

    def _rem(self, op_timeout: float | None, exc_cls: type[Exception]) -> float:
        rem = self._deadline - self._clock()
        if rem <= 0.0:
            raise exc_cls("External HTTPS request total wall-clock deadline exceeded.")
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
            ),
            deadline=self._deadline,
            clock=self._clock,
        )

    def get_extra_info(self, info: str) -> Any:
        return self._inner.get_extra_info(info)


class _GlobalIpSyncBackend(httpcore.SyncBackend):
    """Resolve DNS once per TCP connect, validate all IPs are global, and connect to a validated IP."""

    def __init__(
        self,
        resolver: AddrInfoResolver | None = None,
        *,
        dns_timeout_seconds: float = DEFAULT_DNS_TIMEOUT_SECONDS,
        deadline: float | None = None,
        max_ip_attempts: int = MAX_PINNED_IP_ATTEMPTS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__()
        self._resolver = resolver
        self._dns_timeout_seconds = max(0.05, float(dns_timeout_seconds))
        self._deadline = deadline
        self._max_ip_attempts = max(1, int(max_ip_attempts))
        self._clock = clock

    def _remaining_timeout(self, requested: float | None) -> float | None:
        if self._deadline is None:
            return requested
        rem = self._deadline - self._clock()
        if rem <= 0.0:
            raise httpcore.ConnectTimeout(
                "External HTTPS request total wall-clock deadline exceeded."
            )
        return rem if requested is None else min(requested, rem)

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
        eff_timeout = self._remaining_timeout(timeout)
        eff_dns_timeout = (
            min(self._dns_timeout_seconds, eff_timeout)
            if eff_timeout is not None and eff_timeout > 0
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
        for ip_str in validated_ips[: self._max_ip_attempts]:
            attempt_timeout = self._remaining_timeout(timeout)
            try:
                stream = super().connect_tcp(
                    ip_str,
                    port,
                    timeout=attempt_timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
                if self._deadline is not None:
                    return _DeadlineStream(
                        stream, deadline=self._deadline, clock=self._clock
                    )
                return stream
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
        deadline: float | None = None,
        max_ip_attempts: int = MAX_PINNED_IP_ATTEMPTS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(verify=True, trust_env=False)
        self._pool.close()
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl.create_default_context(cafile=certifi.where()),
            max_connections=100,
            max_keepalive_connections=0 if deadline is not None else 20,
            keepalive_expiry=5.0,
            network_backend=_GlobalIpSyncBackend(
                resolver=resolver,
                dns_timeout_seconds=dns_timeout_seconds,
                deadline=deadline,
                max_ip_attempts=max_ip_attempts,
                clock=clock,
            ),
        )


def build_ssrf_safe_httpx_client(
    *,
    timeout_seconds: float = DEFAULT_HTTPS_TIMEOUT_SECONDS,
    total_timeout_s: float | None = None,
    deadline: float | None = None,
    max_ip_attempts: int = MAX_PINNED_IP_ATTEMPTS,
    resolver: AddrInfoResolver | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> httpx.Client:
    """Create an SSRF-hardened ``httpx.Client`` with ``trust_env=False`` and IP-pinned transport.

    When ``total_timeout_s`` or ``deadline`` is supplied, the client enforces a
    single-request wall-clock deadline and disables keep-alive connection pooling
    (``max_keepalive_connections=0``) so deadline-bound sockets are never reused.
    """
    op_timeout = _validate_positive_timeout(timeout_seconds, "timeout_seconds")
    resolved_deadline = deadline
    if total_timeout_s is not None:
        bounded_total = _validate_positive_timeout(total_timeout_s, "total_timeout_s")
        op_timeout = min(op_timeout, bounded_total)
        if resolved_deadline is None:
            resolved_deadline = clock() + bounded_total
    return httpx.Client(
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(op_timeout),
        transport=_GlobalIpHTTPTransport(
            resolver=resolver,
            deadline=resolved_deadline,
            max_ip_attempts=max_ip_attempts,
            clock=clock,
        ),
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


def _check_declared_content_length(
    response: httpx.Response,
    *,
    max_bytes: int,
    error_message: str,
    content_length_error_fmt: str | None = None,
) -> None:
    content_length_raw = response.headers.get("content-length")
    if content_length_raw is None:
        return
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


def _check_stream_deadline(deadline: float | None, clock: Callable[[], float]) -> None:
    if deadline is not None and clock() > deadline:
        raise httpx.ReadTimeout(
            "External HTTPS stream exceeded total wall-clock deadline."
        )


def read_bounded_raw_bytes(
    response: httpx.Response,
    *,
    max_bytes: int,
    error_message: str,
    content_length_error_fmt: str | None = None,
    deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> bytes:
    """Stream raw response bytes into a single ``bytearray``, enforcing ``max_bytes`` & deadline."""
    _check_declared_content_length(
        response,
        max_bytes=max_bytes,
        error_message=error_message,
        content_length_error_fmt=content_length_error_fmt,
    )
    buf = bytearray()
    byte_chunks = (
        response.iter_bytes() if response.is_stream_consumed else response.iter_raw()
    )
    for chunk in byte_chunks:
        _check_stream_deadline(deadline, clock)
        if len(buf) + len(chunk) > max_bytes:
            raise ContractViolationError(error_message)
        buf.extend(chunk)
    return bytes(buf)


def stream_bounded_raw_bytes(
    response: httpx.Response,
    dest: BinaryIO,
    *,
    max_bytes: int,
    error_message: str,
    content_length_error_fmt: str | None = None,
    deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[int, str]:
    """Stream raw response bytes directly into ``dest``, returning ``(total_bytes, sha256_hex)``."""
    _check_declared_content_length(
        response,
        max_bytes=max_bytes,
        error_message=error_message,
        content_length_error_fmt=content_length_error_fmt,
    )
    hasher = hashlib.sha256()
    total = 0
    byte_chunks = (
        response.iter_bytes() if response.is_stream_consumed else response.iter_raw()
    )
    for chunk in byte_chunks:
        _check_stream_deadline(deadline, clock)
        total += len(chunk)
        if total > max_bytes:
            raise ContractViolationError(error_message)
        dest.write(chunk)
        hasher.update(chunk)
    return total, hasher.hexdigest()


def fetch_guarded_https_bytes(
    url: str,
    *,
    allowed_hosts: Collection[str] = DEFAULT_ALLOWED_HOSTS,
    max_bytes: int = MAX_HTML_JSON_BYTES,
    timeout_seconds: float = DEFAULT_HTTPS_TIMEOUT_SECONDS,
    total_timeout_s: float = DEFAULT_TOTAL_TIMEOUT_SECONDS,
    client: httpx.Client | None = None,
    resolver: AddrInfoResolver | None = None,
    headers: Mapping[str, str] | None = None,
) -> bytes:
    """Fetch HTTPS bytes enforcing DNS global IPs, no redirects, identity encoding, deadline & cap."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ContractViolationError("max_bytes must be a positive integer.")
    op_timeout = _validate_positive_timeout(timeout_seconds, "timeout_seconds")
    bounded_total = _validate_positive_timeout(total_timeout_s, "total_timeout_s")
    deadline = time.monotonic() + bounded_total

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
        build_ssrf_safe_httpx_client(
            timeout_seconds=op_timeout,
            total_timeout_s=bounded_total,
            deadline=deadline,
            resolver=resolver,
        )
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
                deadline=deadline,
            )
    finally:
        if owns_client:
            active_client.close()


def stream_guarded_https_to_file(
    url: str,
    dest_path: Path,
    *,
    allowed_hosts: Collection[str] = AGENT_PDF_ALLOWED_HOSTS,
    max_bytes: int = AGENT_MAX_PDF_BYTES,
    timeout_seconds: float = DEFAULT_HTTPS_TIMEOUT_SECONDS,
    total_timeout_s: float = DEFAULT_TOTAL_TIMEOUT_SECONDS,
    client: httpx.Client | None = None,
    resolver: AddrInfoResolver | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """Stream an allowlisted HTTPS resource directly to ``dest_path``, returning ``(size, sha256)``."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ContractViolationError("max_bytes must be a positive integer.")
    op_timeout = _validate_positive_timeout(timeout_seconds, "timeout_seconds")
    bounded_total = _validate_positive_timeout(total_timeout_s, "total_timeout_s")
    deadline = time.monotonic() + bounded_total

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
        build_ssrf_safe_httpx_client(
            timeout_seconds=op_timeout,
            total_timeout_s=bounded_total,
            deadline=deadline,
            resolver=resolver,
        )
        if client is None
        else client
    )
    opened_dest = False
    completed = False
    size_error_msg = f"Streamed payload exceeds {max_bytes} bytes limit."
    content_length_error_fmt = (
        "Remote payload Content-Length ({declared_len}) exceeds {max_bytes} bytes."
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
            _check_declared_content_length(
                response,
                max_bytes=max_bytes,
                error_message=size_error_msg,
                content_length_error_fmt=content_length_error_fmt,
            )
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            opened_dest = True
            with dest_path.open("wb") as fh:
                result = stream_bounded_raw_bytes(
                    response,
                    fh,
                    max_bytes=max_bytes,
                    error_message=size_error_msg,
                    content_length_error_fmt=content_length_error_fmt,
                    deadline=deadline,
                )
            completed = True
            return result
    finally:
        if opened_dest and not completed and dest_path.exists():
            try:
                dest_path.unlink()
            except OSError:
                pass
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
    total_timeout_s: float = DEFAULT_TOTAL_TIMEOUT_SECONDS,
) -> tuple[int, dict[str, str], bytes]:
    """Stream an allowlisted HTTPS GET via IP-pinned transport, returning ``(status, headers, body)``."""
    validated, _ = validate_https_allowlisted_url(url, allowed_hosts=allowed_hosts)
    op_timeout = _validate_positive_timeout(timeout_seconds, "timeout_seconds")
    bounded_total = _validate_positive_timeout(total_timeout_s, "total_timeout_s")
    deadline = time.monotonic() + bounded_total
    req_headers = {k: v for k, v in headers.items() if k.lower() != "accept-encoding"}
    req_headers["Accept-Encoding"] = "identity"
    try:
        with build_ssrf_safe_httpx_client(
            timeout_seconds=op_timeout,
            total_timeout_s=bounded_total,
            deadline=deadline,
        ) as client:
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
                    deadline=deadline,
                )
                return int(response.status_code), resp_headers, body
    except httpx.TransportError as exc:
        raise TransientSourceError(f"Network failure for {validated}: {exc}") from exc
