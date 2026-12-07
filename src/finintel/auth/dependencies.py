"""Shared FastAPI authentication, CSRF, and RBAC dependencies (V3-10)."""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse
from uuid import UUID

from finintel.domain.compliance import ConsentPurpose

if TYPE_CHECKING:
    from fastapi import Request
else:
    try:
        from fastapi import Request
    except ImportError:  # pragma: no cover - mvp-checks without platform deps
        Request = Any

SESSION_COOKIE_NAME = "finintel_sid"
CSRF_HEADER_NAME = "X-Requested-With"
MOBILE_CSRF_HEADER_VALUE = "FinIntel-Mobile"


class UserRole(StrEnum):
    """Canonical 3-role RBAC enum across FinIntel V3.0."""

    USER = "USER"
    RESEARCHER = "RESEARCHER"
    INTERNAL_OPS = "INTERNAL_OPS"


@dataclass(frozen=True)
class AuthenticatedUser:
    """Immutable authenticated principal resolved from an active opaque session."""

    user_id: UUID
    email: str
    role: UserRole
    consents: frozenset[ConsentPurpose]
    session_id: UUID | None = None
    display_name: str = ""
    is_mobile_session: bool = False


def _resolve_auth_service_from_request(request: Request) -> Any | None:
    resolver = getattr(request.app.state, "_resolve_auth_service", None)
    if callable(resolver):
        return resolver()
    return getattr(request.app.state, "_auth_service", None)


_ProxyNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def _parse_trusted_proxies() -> tuple[_ProxyNetwork, ...]:
    raw = os.getenv("FININTEL_TRUSTED_PROXIES", "").strip()
    if not raw:
        return ()
    networks: list[_ProxyNetwork] = []
    for item in raw.split(","):
        token = item.strip()
        if not token:
            continue
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _is_trusted_proxy(host: str, networks: tuple[_ProxyNetwork, ...]) -> bool:
    if not host or not networks:
        return False
    cleaned = host.strip().strip("[]")
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    return any(addr in net for net in networks)


def extract_client_ip(request: Request) -> str:
    """Extract client IP without trusting X-Forwarded-For from untrusted peers."""
    client = getattr(request, "client", None)
    raw_host = getattr(client, "host", None) if client is not None else None
    peer_host = str(raw_host).strip() if raw_host else ""
    if not peer_host:
        return "unknown"

    trusted = _parse_trusted_proxies()
    if not trusted or not _is_trusted_proxy(peer_host, trusted):
        return peer_host

    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if not forwarded:
        return peer_host

    valid_hops: list[str] = []
    for raw_hop in forwarded.split(","):
        hop = raw_hop.strip().strip("[]")
        if not hop:
            continue
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            continue
        valid_hops.append(hop)

    if not valid_hops:
        return peer_host

    for hop in reversed(valid_hops):
        if not _is_trusted_proxy(hop, trusted):
            return hop
    return valid_hops[0]


def verify_csrf_request(request: Request) -> None:
    """Enforce custom CSRF header and Origin/Referer check on mutating requests."""
    from fastapi import HTTPException

    if request.method.upper() in {"GET", "HEAD", "OPTIONS"}:
        return

    auth_header = request.headers.get("authorization", "").strip()
    if (
        SESSION_COOKIE_NAME not in request.cookies
        and auth_header.startswith("Bearer ")
        and get_optional_user(request) is not None
        and getattr(request.state, "_auth_transport", None) == "bearer"
    ):
        req_with = request.headers.get(CSRF_HEADER_NAME, "").strip()
        if req_with != MOBILE_CSRF_HEADER_VALUE:
            raise HTTPException(
                status_code=403,
                detail="Thiếu tiêu đề bảo vệ CSRF cho yêu cầu thay đổi dữ liệu.",
            )
        return

    req_with = request.headers.get(CSRF_HEADER_NAME, "").strip()
    if not req_with:
        raise HTTPException(
            status_code=403,
            detail="Thiếu tiêu đề bảo vệ CSRF cho yêu cầu thay đổi dữ liệu.",
        )

    origin = request.headers.get("origin", "").strip()
    referer = request.headers.get("referer", "").strip()
    candidate = origin or referer
    if not candidate:
        return

    parsed = urlparse(candidate)
    candidate_origin = f"{parsed.scheme}://{parsed.netloc}".lower()
    host_header = request.headers.get("host", "").strip().lower()
    allowed_raw = os.getenv("FININTEL_CORS_ORIGINS", "")
    allowed_origins = {
        item.strip().rstrip("/").lower()
        for item in allowed_raw.split(",")
        if item.strip()
    }
    if host_header:
        allowed_origins.add(f"http://{host_header}")
        allowed_origins.add(f"https://{host_header}")

    # Allow Starlette/FastAPI TestClient base URLs and local dev origins when matching host.
    if candidate_origin not in allowed_origins:
        raise HTTPException(
            status_code=403,
            detail="Nguồn gốc yêu cầu không hợp lệ cho thao tác thay đổi dữ liệu.",
        )


def get_optional_user(request: Request) -> AuthenticatedUser | None:
    """Return ``AuthenticatedUser`` if a valid session cookie or Bearer token is present."""
    cached = getattr(request.state, "_cached_auth_user", None)
    if isinstance(cached, AuthenticatedUser):
        return cached
    if getattr(request.state, "_cached_auth_checked", False):
        return None

    token = ""
    transport = "cookie"
    if SESSION_COOKIE_NAME in request.cookies:
        token = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
    else:
        auth_header = request.headers.get("authorization", "").strip()
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
            transport = "bearer"

    if not token:
        request.state._cached_auth_checked = True
        return None

    auth_service = _resolve_auth_service_from_request(request)
    if auth_service is None:
        request.state._cached_auth_checked = True
        return None

    user: AuthenticatedUser | None = auth_service.authenticate_session_token(token)
    request.state._cached_auth_checked = True
    request.state._cached_auth_user = user
    if user is not None:
        request.state._auth_transport = transport
    return user


def require_authenticated_user(request: Request) -> AuthenticatedUser:
    """Require an active authenticated session, raising HTTP 401 otherwise."""
    from fastapi import HTTPException

    user = get_optional_user(request)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Phiên đăng nhập không hợp lệ hoặc đã hết hạn.",
        )
    return user


def require_authenticated_mutation(request: Request) -> AuthenticatedUser:
    """Require both authenticated session and CSRF protection for mutating endpoints."""
    verify_csrf_request(request)
    return require_authenticated_user(request)


def require_role(*roles: UserRole) -> Callable[[Request], AuthenticatedUser]:
    """Return a FastAPI dependency enforcing membership in ``roles`` (HTTP 403 on mismatch)."""
    allowed = frozenset(roles)

    def _dependency(request: Request) -> AuthenticatedUser:
        from fastapi import HTTPException

        user = require_authenticated_user(request)
        if allowed and user.role not in allowed:
            raise HTTPException(
                status_code=403,
                detail="Bạn không có quyền thực hiện thao tác này.",
            )
        return user

    return _dependency


__all__ = [
    "AuthenticatedUser",
    "CSRF_HEADER_NAME",
    "SESSION_COOKIE_NAME",
    "UserRole",
    "extract_client_ip",
    "get_optional_user",
    "require_authenticated_mutation",
    "require_authenticated_user",
    "require_role",
    "verify_csrf_request",
]
