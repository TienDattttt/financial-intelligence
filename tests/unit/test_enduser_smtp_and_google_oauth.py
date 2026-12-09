"""Unit tests for domainless SMTP email delivery and backend Google OAuth 2.0 + PKCE."""

from __future__ import annotations

import base64
import hashlib
from email import message_from_bytes
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from finintel.alerts._store import InMemoryAlertStore
from finintel.alerts.dispatcher import AlertDispatcher
from finintel.auth._google_oauth import GoogleOAuthService, GoogleUserProfile
from finintel.auth._smtp import (
    SmtpConfig,
    SmtpEmailAdapter,
    build_default_email_sender,
    normalize_smtp_password,
)
from finintel.auth._store import InMemoryAppStore
from finintel.auth.dependencies import MOBILE_CSRF_HEADER_VALUE, SESSION_COOKIE_NAME
from finintel.auth.email import ResendEmailAdapter
from finintel.auth.router import mount_identity_workspace_routers


class _FakeSmtpTransport:
    def __init__(
        self,
        host: str,
        port: int,
        timeout: float = 10.0,
        context: Any | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.context = context
        self.started_tls = False
        self.logged_in: tuple[str, str] | None = None
        self.sent_messages: list[bytes] = []

    def __enter__(self) -> _FakeSmtpTransport:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def ehlo(self) -> None:
        return None

    def starttls(self, *, context: Any | None = None) -> None:
        self.started_tls = True
        self.context = context

    def login(self, user: str, password: str) -> None:
        self.logged_in = (user, password)

    def send_message(self, msg: Any) -> None:
        self.sent_messages.append(msg.as_bytes())


def test_normalize_smtp_password_strips_gmail_app_password_spaces() -> None:
    assert normalize_smtp_password("  abcd efgh ijkl mnop  ") == "abcdefghijklmnop"
    assert normalize_smtp_password("plain-secret-123") == "plain-secret-123"


def test_smtp_adapter_sends_utf8_verification_and_reset_via_starttls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[_FakeSmtpTransport] = []

    def _fake_smtp_factory(
        host: str, port: int, timeout: float = 10.0
    ) -> _FakeSmtpTransport:
        inst = _FakeSmtpTransport(host, port, timeout=timeout)
        created.append(inst)
        return inst

    monkeypatch.setattr("smtplib.SMTP", _fake_smtp_factory)
    cfg = SmtpConfig(
        host="smtp.gmail.com",
        port=587,
        username="finintel.demo@gmail.com",
        password="abcd efgh ijkl mnop",
        from_address="FinIntel <noreply@finintel.local>",
        public_url="https://finintel.vercel.app/",
        use_tls=True,
        use_ssl=False,
    )
    adapter = SmtpEmailAdapter(config=cfg)
    res_verify = adapter.send_email_verification(
        to_email="investor@example.vn",
        token="tok_verify_123",
        expires_in_hours=24,
        display_name="Nguyễn Văn A",
    )
    res_reset = adapter.send_password_reset_email(
        to_email="investor@example.vn",
        reset_token="tok_reset_456",
        expires_minutes=30,
        display_name="Nguyễn Văn A",
    )
    assert res_verify.ok is True
    assert res_reset.ok is True

    assert len(created) == 2
    first = created[0]
    assert first.host == "smtp.gmail.com"
    assert first.port == 587
    assert first.started_tls is True
    assert first.logged_in == ("finintel.demo@gmail.com", "abcdefghijklmnop")

    parsed_verify = message_from_bytes(first.sent_messages[0])
    # Placeholder @finintel.local automatically upgrades to authenticated Gmail address
    assert parsed_verify["From"] == "FinIntel <finintel.demo@gmail.com>"
    assert parsed_verify["To"] == "investor@example.vn"
    verify_body = parsed_verify.get_payload(decode=True)
    assert isinstance(verify_body, bytes)
    verify_text = verify_body.decode("utf-8")
    assert (
        "https://finintel.vercel.app/auth/verify-email?token=tok_verify_123"
        in verify_text
    )
    assert "Nguyễn Văn A" in verify_text

    second = created[1]
    parsed_reset = message_from_bytes(second.sent_messages[0])
    reset_body = parsed_reset.get_payload(decode=True)
    assert isinstance(reset_body, bytes)
    reset_text = reset_body.decode("utf-8")
    assert (
        "https://finintel.vercel.app/auth/reset-password?token=tok_reset_456"
        in reset_text
    )


def test_smtp_adapter_supports_implicit_ssl_port_465(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[_FakeSmtpTransport] = []

    def _fake_ssl_factory(
        host: str,
        port: int,
        timeout: float = 10.0,
        context: Any | None = None,
    ) -> _FakeSmtpTransport:
        inst = _FakeSmtpTransport(host, port, timeout=timeout, context=context)
        created.append(inst)
        return inst

    monkeypatch.setattr("smtplib.SMTP_SSL", _fake_ssl_factory)
    cfg = SmtpConfig(
        host="smtp.gmail.com",
        port=465,
        username="finintel.demo@gmail.com",
        password="abcd efgh ijkl mnop",
        from_address="FinIntel Alerts <finintel.demo@gmail.com>",
        public_url="http://localhost:3000",
        use_tls=False,
        use_ssl=True,
    )
    adapter = SmtpEmailAdapter(config=cfg)
    sent = adapter.send_plain_email(
        to_email="user@example.vn",
        subject="[FinIntel] Cảnh báo sớm",
        text_body="Nội dung cảnh báo tiếng Việt.",
    )
    assert sent.ok is True
    assert len(created) == 1
    assert created[0].port == 465
    assert created[0].started_tls is False
    assert created[0].logged_in == ("finintel.demo@gmail.com", "abcdefghijklmnop")


def test_build_default_email_sender_prefers_smtp_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FININTEL_SMTP_USER", "finintel.demo@gmail.com")
    monkeypatch.setenv("FININTEL_SMTP_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.delenv("FININTEL_RESEND_API_KEY", raising=False)
    sender = build_default_email_sender()
    assert isinstance(sender, SmtpEmailAdapter)

    monkeypatch.delenv("FININTEL_SMTP_USER", raising=False)
    monkeypatch.delenv("FININTEL_SMTP_PASSWORD", raising=False)
    fallback_sender = build_default_email_sender()
    assert isinstance(fallback_sender, ResendEmailAdapter)


def test_alert_dispatcher_falls_back_to_smtp_when_resend_key_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[_FakeSmtpTransport] = []

    def _fake_smtp_factory(
        host: str, port: int, timeout: float = 10.0
    ) -> _FakeSmtpTransport:
        inst = _FakeSmtpTransport(host, port, timeout=timeout)
        created.append(inst)
        return inst

    monkeypatch.setattr("smtplib.SMTP", _fake_smtp_factory)
    monkeypatch.delenv("FININTEL_RESEND_API_KEY", raising=False)
    monkeypatch.setenv("FININTEL_SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("FININTEL_SMTP_PORT", "587")
    monkeypatch.setenv("FININTEL_SMTP_USER", "finintel.alerts@gmail.com")
    monkeypatch.setenv("FININTEL_SMTP_PASSWORD", "zzzz yyyy xxxx wwww")

    dispatcher = AlertDispatcher(
        alert_store=InMemoryAlertStore(),
        resend_api_key="",
    )
    dispatcher._send_resend_email(
        "subscriber@example.vn",
        "[FinIntel] Cảnh báo biến động",
        "Chi tiết cảnh báo định lượng.",
    )
    assert len(created) == 1
    assert created[0].logged_in == ("finintel.alerts@gmail.com", "zzzzyyyyxxxxwwww")


def _build_oauth_test_app(
    monkeypatch: pytest.MonkeyPatch,
    *,
    configured: bool = True,
    google_profile: GoogleUserProfile | None = None,
) -> tuple[TestClient, InMemoryAppStore, dict[str, Any]]:
    monkeypatch.setenv("FININTEL_COOKIE_SECURE", "0")
    monkeypatch.setenv("FININTEL_APP_PUBLIC_URL", "http://testserver")
    if configured:
        monkeypatch.setenv(
            "FININTEL_GOOGLE_CLIENT_ID",
            "1234567890-test.apps.googleusercontent.com",
        )
        monkeypatch.setenv("FININTEL_GOOGLE_CLIENT_SECRET", "GOCSPX-test-secret")
    else:
        monkeypatch.delenv("FININTEL_GOOGLE_CLIENT_ID", raising=False)
        monkeypatch.delenv("FININTEL_GOOGLE_CLIENT_SECRET", raising=False)

    captured: dict[str, Any] = {}
    store = InMemoryAppStore()
    api = FastAPI()
    mount_identity_workspace_routers(api, valkey_url="", app_store=store)

    if google_profile is not None:
        oauth_svc: GoogleOAuthService = api.state._google_oauth_service

        def _fake_exchange(
            *,
            code: str,
            code_verifier: str,
            redirect_uri: str,
        ) -> GoogleUserProfile:
            captured["code"] = code
            captured["code_verifier"] = code_verifier
            captured["redirect_uri"] = redirect_uri
            return google_profile

        monkeypatch.setattr(oauth_svc, "exchange_code_for_profile", _fake_exchange)

    return TestClient(api), store, captured


def test_google_oauth_status_and_disabled_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _, _ = _build_oauth_test_app(monkeypatch, configured=False)
    status_res = client.get("/api/v3/auth/google/status")
    assert status_res.status_code == 200
    assert status_res.json() == {"enabled": False}

    start_res = client.get(
        "/api/v3/auth/google/start?platform=web",
        follow_redirects=False,
    )
    assert start_res.status_code == 503


def test_google_oauth_web_pkce_provisions_verified_user_and_prevents_state_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = GoogleUserProfile(
        sub="google-sub-001",
        email="OAuth.Investor@Example.vn",
        email_verified=True,
        display_name="Trần Minh Quân",
    )
    client, store, captured = _build_oauth_test_app(
        monkeypatch,
        configured=True,
        google_profile=profile,
    )

    status_res = client.get("/api/v3/auth/google/status")
    assert status_res.status_code == 200
    assert status_res.json() == {"enabled": True}

    start_res = client.get(
        "/api/v3/auth/google/start?platform=web&next=/watchlist",
        follow_redirects=False,
    )
    assert start_res.status_code == 302
    auth_url = urlparse(start_res.headers["location"])
    assert auth_url.scheme == "https"
    assert auth_url.netloc == "accounts.google.com"
    params = parse_qs(auth_url.query)
    assert params["code_challenge_method"] == ["S256"]
    assert params["redirect_uri"] == ["http://testserver/api/v3/auth/google/callback"]
    state = params["state"][0]
    code_challenge = params["code_challenge"][0]
    assert state.startswith("w_")

    cb_res = client.get(
        f"/api/v3/auth/google/callback?code=auth-code-xyz&state={state}",
        follow_redirects=False,
    )
    assert cb_res.status_code == 302
    assert cb_res.headers["location"] == "/watchlist"
    assert SESSION_COOKIE_NAME in cb_res.cookies

    # Verify PKCE S256 invariant: BASE64URL(SHA256(code_verifier)) == code_challenge
    verifier = str(captured["code_verifier"])
    expected_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    assert expected_challenge == code_challenge

    # Authenticated /me succeeds with email_verified=True and ACCOUNT_CORE consent
    client.cookies.set(SESSION_COOKIE_NAME, cb_res.cookies[SESSION_COOKIE_NAME])
    me_res = client.get("/api/v3/auth/me")
    assert me_res.status_code == 200
    me_json = me_res.json()
    assert me_json["email"] == "oauth.investor@example.vn"
    assert me_json["display_name"] == "Trần Minh Quân"
    assert me_json["email_verified"] is True
    assert any(
        c["purpose"] == "ACCOUNT_CORE" and c["active"] is True
        for c in me_json["consents"]
    )

    # Replaying the exact same state token MUST fail single-use check
    replay_res = client.get(
        f"/api/v3/auth/google/callback?code=auth-code-xyz&state={state}",
        follow_redirects=False,
    )
    assert replay_res.status_code == 302
    assert replay_res.headers["location"] == "/auth/login?oauth_error=invalid_state"
    assert store.get_user_by_email("oauth.investor@example.vn") is not None


def test_google_oauth_sanitizes_open_redirect_and_links_existing_unverified_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = GoogleUserProfile(
        sub="google-sub-002",
        email="existing@example.vn",
        email_verified=True,
        display_name="Existing Google Name",
    )
    client, store, _ = _build_oauth_test_app(
        monkeypatch,
        configured=True,
        google_profile=profile,
    )

    reg_res = client.post(
        "/api/v3/auth/register",
        json={
            "email": "existing@example.vn",
            "password": "StrongPassword!2026",
            "display_name": "Tên Gốc Đã Đăng Ký",
            "accepted_consent_version": "2026.01",
            "accept_account_core": True,
            "accept_alert_notifications": False,
        },
    )
    assert reg_res.status_code == 201
    before_user = store.get_user_by_email("existing@example.vn")
    assert before_user is not None
    assert before_user.email_verified_at is None
    original_pw_hash = before_user.password_hash

    # Attempt open redirect via `next=https://evil.example/steal`
    start_res = client.get(
        "/api/v3/auth/google/start?platform=web&next=https://evil.example/steal",
        follow_redirects=False,
    )
    state = parse_qs(urlparse(start_res.headers["location"]).query)["state"][0]
    cb_res = client.get(
        f"/api/v3/auth/google/callback?code=code-link&state={state}",
        follow_redirects=False,
    )
    assert cb_res.status_code == 302
    assert cb_res.headers["location"] == "/"

    after_user = store.get_user_by_email("existing@example.vn")
    assert after_user is not None
    assert after_user.user_id == before_user.user_id
    assert after_user.email_verified_at is not None
    assert after_user.password_hash == original_pw_hash
    assert after_user.display_name == "Tên Gốc Đã Đăng Ký"


def test_google_oauth_mobile_apk_single_use_ticket_exchange(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = GoogleUserProfile(
        sub="google-sub-mobile-001",
        email="apk.user@example.vn",
        email_verified=True,
        display_name="Người Dùng APK",
    )
    client, _, _ = _build_oauth_test_app(
        monkeypatch,
        configured=True,
        google_profile=profile,
    )

    start_res = client.get(
        "/api/v3/auth/google/start?platform=mobile&device_label=Android+APK",
        follow_redirects=False,
    )
    assert start_res.status_code == 302
    state = parse_qs(urlparse(start_res.headers["location"]).query)["state"][0]
    assert state.startswith("m_")

    cb_res = client.get(
        f"/api/v3/auth/google/callback?code=mobile-code-1&state={state}",
        follow_redirects=False,
    )
    assert cb_res.status_code == 302
    deep_link = urlparse(cb_res.headers["location"])
    assert deep_link.scheme == "finintel"
    assert deep_link.netloc == "auth"
    assert deep_link.path == "/google-callback"
    deep_params = parse_qs(deep_link.query)
    assert "session_token" not in deep_params
    ticket = deep_params["ticket"][0]

    # Missing X-Requested-With: FinIntel-Mobile header must be rejected with 403
    no_header_res = client.post(
        "/api/v3/auth/google/mobile-exchange",
        json={"ticket": ticket, "device_label": "Android APK"},
    )
    assert no_header_res.status_code == 403

    # Valid mobile exchange consumes the ticket and mints Bearer session_token
    exchange_res = client.post(
        "/api/v3/auth/google/mobile-exchange",
        headers={"X-Requested-With": MOBILE_CSRF_HEADER_VALUE},
        json={"ticket": ticket, "device_label": "Android APK"},
    )
    assert exchange_res.status_code == 200
    body = exchange_res.json()
    assert body["session_token"]
    assert body["device_label"] == "Android APK"
    assert body["user"]["email"] == "apk.user@example.vn"
    assert body["user"]["email_verified"] is True

    # Replaying the ticket a second time must fail with 401
    replay_res = client.post(
        "/api/v3/auth/google/mobile-exchange",
        headers={"X-Requested-With": MOBILE_CSRF_HEADER_VALUE},
        json={"ticket": ticket, "device_label": "Android APK"},
    )
    assert replay_res.status_code == 401
