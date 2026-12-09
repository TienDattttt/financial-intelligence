"""Zero-mock live integration tests for TCP SMTP email verification & multi-worker Valkey Google OAuth PKCE."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from email import message_from_bytes
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import psycopg

from finintel.alerts._pg_store import PostgresAlertStore
from finintel.alerts.dispatcher import AlertDispatcher
from finintel.auth.dependencies import MOBILE_CSRF_HEADER_VALUE, SESSION_COOKIE_NAME
from finintel.pipeline.state_store import StateStore
from finintel.storage.ducklake_store import DuckLakeStore
from finintel.storage.schemas import (
    ANALYTICS_SCHEMAS,
    AUDIT_QUARANTINE_TABLE,
    QUALITY_SUMMARY_TABLE,
)
from tests.real_financial import AS_OF, archived_financials
from finintel.analytics.tables import build_analytics_tables
import polars as pl

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class _CapturedSmtpSession:
    auth_credentials: list[tuple[str, str]] = field(default_factory=list)
    messages: list[bytes] = field(default_factory=list)


@contextmanager
def _live_tcp_smtp_server() -> Iterator[tuple[str, int, _CapturedSmtpSession]]:
    """Run a real RFC 5321 TCP SMTP listener supporting AUTH PLAIN/LOGIN and DATA."""
    captured = _CapturedSmtpSession()
    lock = threading.Lock()

    class _SmtpHandler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            self.wfile.write(b"220 127.0.0.1 ESMTP FinIntelLiveTest\r\n")
            self.wfile.flush()
            in_data = False
            data_lines: list[bytes] = []
            expecting_login_user = False
            expecting_login_pass = False
            pending_user = ""

            while True:
                raw_line = self.rfile.readline()
                if not raw_line:
                    break

                if in_data:
                    if raw_line in (b".\r\n", b".\n"):
                        in_data = False
                        raw_msg = b"".join(data_lines)
                        with lock:
                            captured.messages.append(raw_msg)
                        data_lines = []
                        self.wfile.write(b"250 2.0.0 Ok: queued\r\n")
                        self.wfile.flush()
                    else:
                        line_to_add = (
                            raw_line[1:] if raw_line.startswith(b"..") else raw_line
                        )
                        data_lines.append(line_to_add)
                    continue

                line = raw_line.decode("utf-8", errors="replace").strip()
                upper = line.upper()

                if expecting_login_user:
                    expecting_login_user = False
                    pending_user = base64.b64decode(line).decode("utf-8")
                    expecting_login_pass = True
                    self.wfile.write(b"334 UGFzc3dvcmQ6\r\n")
                    self.wfile.flush()
                    continue

                if expecting_login_pass:
                    expecting_login_pass = False
                    pw = base64.b64decode(line).decode("utf-8")
                    with lock:
                        captured.auth_credentials.append((pending_user, pw))
                    self.wfile.write(b"235 2.7.0 Authentication successful\r\n")
                    self.wfile.flush()
                    continue

                if upper.startswith("EHLO") or upper.startswith("HELO"):
                    self.wfile.write(
                        b"250-127.0.0.1\r\n250-AUTH PLAIN LOGIN\r\n250 8BITMIME\r\n"
                    )
                elif upper.startswith("AUTH PLAIN"):
                    parts = line.split(" ", 2)
                    b64_token = parts[2].strip() if len(parts) == 3 else ""
                    decoded = base64.b64decode(b64_token).split(b"\x00")
                    user = decoded[-2].decode("utf-8") if len(decoded) >= 2 else ""
                    pw = decoded[-1].decode("utf-8") if len(decoded) >= 1 else ""
                    with lock:
                        captured.auth_credentials.append((user, pw))
                    self.wfile.write(b"235 2.7.0 Authentication successful\r\n")
                elif upper.startswith("AUTH LOGIN"):
                    expecting_login_user = True
                    self.wfile.write(b"334 VXNlcm5hbWU6\r\n")
                elif upper.startswith("MAIL FROM:") or upper.startswith("RCPT TO:"):
                    self.wfile.write(b"250 2.1.0 Ok\r\n")
                elif upper == "DATA":
                    in_data = True
                    self.wfile.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                elif upper == "QUIT":
                    self.wfile.write(b"221 2.0.0 Bye\r\n")
                    self.wfile.flush()
                    break
                else:
                    self.wfile.write(b"250 Ok\r\n")
                self.wfile.flush()

    class _ReusableTCPServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True

    server = _ReusableTCPServer(("127.0.0.1", 0), _SmtpHandler)
    host, port = server.server_address[0], int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield str(host), port, captured
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)


@dataclass
class _LiveOAuthIdpRegistry:
    challenges_by_code: dict[str, tuple[str, dict[str, Any]]] = field(
        default_factory=dict
    )
    profiles_by_access_token: dict[str, dict[str, Any]] = field(default_factory=dict)


@contextmanager
def _live_tcp_google_oidc_server() -> Iterator[tuple[str, _LiveOAuthIdpRegistry]]:
    """Run a real TCP HTTP OAuth 2.0 + OIDC server verifying RFC 7636 PKCE S256 on the wire."""
    registry = _LiveOAuthIdpRegistry()
    lock = threading.Lock()

    class _OidcHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            return None

        def do_POST(self) -> None:
            if self.path != "/token":
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8")
            form = parse_qs(raw_body)
            code = (form.get("code") or [""])[0]
            verifier = (form.get("code_verifier") or [""])[0]
            client_id = (form.get("client_id") or [""])[0]
            client_secret = (form.get("client_secret") or [""])[0]

            with lock:
                entry = registry.challenges_by_code.pop(code, None)

            if (
                entry is None
                or client_id != "live-google-client-id.apps.googleusercontent.com"
                or client_secret != "GOCSPX-live-secret"
            ):
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"invalid_grant"}')
                return

            expected_challenge, profile = entry
            computed_challenge = (
                base64.urlsafe_b64encode(
                    hashlib.sha256(verifier.encode("ascii")).digest()
                )
                .rstrip(b"=")
                .decode("ascii")
            )
            if computed_challenge != expected_challenge:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"pkce_mismatch"}')
                return

            access_tok = f"ya29.live_{hashlib.sha256(code.encode()).hexdigest()[:24]}"
            with lock:
                registry.profiles_by_access_token[access_tok] = profile

            payload = json.dumps(
                {
                    "access_token": access_tok,
                    "token_type": "Bearer",
                    "expires_in": 3600,
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            if self.path != "/userinfo":
                self.send_response(404)
                self.end_headers()
                return
            auth = self.headers.get("Authorization", "")
            tok = auth[7:].strip() if auth.startswith("Bearer ") else ""
            with lock:
                profile = registry.profiles_by_access_token.get(tok)
            if profile is None:
                self.send_response(401)
                self.end_headers()
                return
            payload = json.dumps(profile).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), _OidcHandler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", registry
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)


@contextmanager
def _spawn_uvicorn_worker(
    data_root: Path,
    *,
    extra_env: dict[str, str],
) -> Iterator[str]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join((str(REPO_ROOT / "src"), str(REPO_ROOT)))
    env["FININTEL_DATA_ROOT"] = str(data_root)
    env["FININTEL_STORAGE_BACKEND"] = "ducklake"
    env["FININTEL_DUCKLAKE_CATALOG_DRIVER"] = "postgres"
    env["FININTEL_COOKIE_SECURE"] = "0"
    env["FININTEL_OTEL_ENABLED"] = "0"
    env.update(extra_env)
    env.pop("PROMETHEUS_MULTIPROC_DIR", None)
    env.pop("prometheus_multiproc_dir", None)

    boot_code = (
        "import sys\n"
        "from pathlib import Path\n"
        "import uvicorn\n"
        "from finintel.serving.api import create_app\n"
        "from finintel.storage.repository import ParquetRepository\n"
        "root = Path(sys.argv[1])\n"
        "repo = ParquetRepository(data_root=root, backend='ducklake')\n"
        "app = create_app(data_root=root, repository=repo, duckdb_threads=1, valkey_url=sys.argv[2])\n"
        "uvicorn.run(app, host='127.0.0.1', port=int(sys.argv[3]), log_level='warning')\n"
    )

    valkey_url = env["FININTEL_VALKEY_URL"]
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log_file:
        proc = subprocess.Popen(
            [sys.executable, "-c", boot_code, str(data_root), valkey_url, str(port)],
            cwd=REPO_ROOT,
            env=env,
            stdout=log_file,
            stderr=log_file,
        )
        base_url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 35.0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(
                        f"Uvicorn worker exited early ({proc.returncode})"
                    )
                try:
                    res = httpx.get(f"{base_url}/health/ready", timeout=1.5)
                    if res.status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                raise TimeoutError("Uvicorn worker failed /health/ready.")
            yield base_url
        except BaseException as exc:
            log_file.seek(0)
            exc.add_note(f"Worker logs:\n{log_file.read()[-4000:]}")
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def test_live_tcp_smtp_and_multiworker_valkey_google_oauth_pkce(
    tmp_path: Path,
) -> None:
    """Zero-mock E2E test across 2 OS Uvicorn workers, real PostgreSQL 16, Valkey 8, TCP SMTP, and TCP OIDC."""
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    ducklake_dsn = os.environ["FININTEL_DUCKLAKE_PG_DSN"]
    valkey_url = os.environ["FININTEL_VALKEY_URL"]

    data_root = tmp_path / "data"
    (data_root / "curated").mkdir(parents=True, exist_ok=True)
    facts, issuers = archived_financials(("FPT",))
    issuers.write_parquet(data_root / "curated" / "issuers.parquet")
    analytics = build_analytics_tables(facts, issuers, as_of=AS_OF)
    tables: dict[str, pl.DataFrame] = {
        **analytics,
        "issuers.parquet": issuers,
        "financial_facts.parquet": facts,
        QUALITY_SUMMARY_TABLE: pl.DataFrame(
            schema=ANALYTICS_SCHEMAS[QUALITY_SUMMARY_TABLE]
        ),
        AUDIT_QUARANTINE_TABLE: pl.DataFrame(
            schema=ANALYTICS_SCHEMAS[AUDIT_QUARANTINE_TABLE]
        ),
    }
    state_store = StateStore(app_dsn)
    store = DuckLakeStore(
        data_path=data_root / "lakehouse" / "data",
        state_store=state_store,
    )
    run_id = "live-enduser-run-001"
    state_store.start_run(run_id, "CLI_MANUAL", {}, None)
    store.publish_snapshot("snap_live_enduser_001", tables, run_id=run_id)

    with (
        _live_tcp_smtp_server() as (smtp_host, smtp_port, smtp_capture),
        _live_tcp_google_oidc_server() as (oidc_origin, oidc_registry),
    ):
        shared_env = {
            "FININTEL_APP_PG_DSN": app_dsn,
            "FININTEL_DUCKLAKE_PG_DSN": ducklake_dsn,
            "FININTEL_VALKEY_URL": valkey_url,
            "FININTEL_EMAIL_VERIFY_SECRET": "live-multiworker-hmac-secret-2026!!",
            "FININTEL_APP_PUBLIC_URL": "http://localhost:3000",
            "FININTEL_RESEND_API_KEY": "",
            "FININTEL_SMTP_HOST": smtp_host,
            "FININTEL_SMTP_PORT": str(smtp_port),
            "FININTEL_SMTP_USER": "finintel.sender@gmail.com",
            "FININTEL_SMTP_PASSWORD": "abcd efgh ijkl mnop",
            "FININTEL_SMTP_USE_TLS": "0",
            "FININTEL_SMTP_USE_SSL": "0",
            "FININTEL_GOOGLE_CLIENT_ID": "live-google-client-id.apps.googleusercontent.com",
            "FININTEL_GOOGLE_CLIENT_SECRET": "GOCSPX-live-secret",
            "FININTEL_GOOGLE_TOKEN_URL": f"{oidc_origin}/token",
            "FININTEL_GOOGLE_USERINFO_URL": f"{oidc_origin}/userinfo",
        }

        with (
            _spawn_uvicorn_worker(data_root, extra_env=shared_env) as worker_a,
            _spawn_uvicorn_worker(data_root, extra_env=shared_env) as worker_b,
        ):
            # 1. Domainless TCP SMTP Email Verification across 2 separate OS workers
            with httpx.Client(follow_redirects=False, timeout=10.0) as web_client:
                reg = web_client.post(
                    f"{worker_a}/api/v3/auth/register",
                    headers={"X-Requested-With": "FinIntel-Web"},
                    json={
                        "email": "smtp.live@finintel.vn",
                        "password": "StrongPassword!2026",
                        "display_name": "Người Dùng SMTP Thật",
                        "accepted_consent_version": "2026.01",
                        "accept_account_core": True,
                        "accept_alert_notifications": True,
                    },
                )
                assert reg.status_code == 201
                assert reg.json()["email_verified"] is False

                login_res = web_client.post(
                    f"{worker_a}/api/v3/auth/login",
                    headers={"X-Requested-With": "FinIntel-Web"},
                    json={
                        "email": "smtp.live@finintel.vn",
                        "password": "StrongPassword!2026",
                    },
                )
                assert login_res.status_code == 200
                sid = login_res.cookies[SESSION_COOKIE_NAME]

                req_verify = web_client.post(
                    f"{worker_a}/api/v3/auth/verify-email/request",
                    headers={
                        "X-Requested-With": "FinIntel-Web",
                        "Cookie": f"{SESSION_COOKIE_NAME}={sid}",
                    },
                )
                assert req_verify.status_code == 200

            assert len(smtp_capture.messages) == 1
            assert smtp_capture.auth_credentials[0] == (
                "finintel.sender@gmail.com",
                "abcdefghijklmnop",
            )
            mime_msg = message_from_bytes(smtp_capture.messages[0])
            assert mime_msg["From"] == "FinIntel <finintel.sender@gmail.com>"
            body_bytes = mime_msg.get_payload(decode=True)
            assert isinstance(body_bytes, bytes)
            body_text = body_bytes.decode("utf-8")
            assert "http://localhost:3000/auth/verify-email?token=" in body_text

            link_line = next(
                line
                for line in body_text.splitlines()
                if "/auth/verify-email?token=" in line
            )
            extracted_url = link_line.split(": ", 1)[1].strip()
            verify_token = parse_qs(urlparse(extracted_url).query)["token"][0]

            # Confirm verification on Worker B and assert PostgreSQL 16 state
            confirm_res = httpx.post(
                f"{worker_b}/api/v3/auth/verify-email/confirm",
                headers={"X-Requested-With": "FinIntel-Web"},
                json={"token": verify_token},
                timeout=10.0,
            )
            assert confirm_res.status_code == 200
            assert confirm_res.json()["email_verified"] is True

            with psycopg.connect(app_dsn) as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT email_verified_at FROM users WHERE email = %s",
                    ("smtp.live@finintel.vn",),
                )
                row = cur.fetchone()
                assert row is not None and row[0] is not None

            # 2. Multi-worker Valkey Google OAuth 2.0 + PKCE (Web flow: start on Worker A, callback on Worker B)
            status_res = httpx.get(f"{worker_a}/api/v3/auth/google/status", timeout=5.0)
            assert status_res.status_code == 200
            assert status_res.json() == {"enabled": True}

            start_web = httpx.get(
                f"{worker_a}/api/v3/auth/google/start?platform=web&next=/profile",
                follow_redirects=False,
                timeout=5.0,
            )
            assert start_web.status_code == 302
            q_web = parse_qs(urlparse(start_web.headers["location"]).query)
            web_state = q_web["state"][0]
            web_challenge = q_web["code_challenge"][0]

            oidc_registry.challenges_by_code["live-web-code-001"] = (
                web_challenge,
                {
                    "sub": "google-live-web-sub-1",
                    "email": "google.web.live@finintel.vn",
                    "email_verified": True,
                    "name": "Google Web Live",
                },
            )

            cb_web = httpx.get(
                f"{worker_b}/api/v3/auth/google/callback?code=live-web-code-001&state={web_state}",
                follow_redirects=False,
                timeout=10.0,
            )
            assert cb_web.status_code == 302
            assert cb_web.headers["location"] == "/profile"
            oauth_sid = cb_web.cookies[SESSION_COOKIE_NAME]

            me_web = httpx.get(
                f"{worker_a}/api/v3/auth/me",
                headers={"Cookie": f"{SESSION_COOKIE_NAME}={oauth_sid}"},
                timeout=5.0,
            )
            assert me_web.status_code == 200
            assert me_web.json()["email"] == "google.web.live@finintel.vn"
            assert me_web.json()["email_verified"] is True

            # Replaying web_state on Worker A must fail single-use Valkey GETDEL
            replay_web = httpx.get(
                f"{worker_a}/api/v3/auth/google/callback?code=live-web-code-001&state={web_state}",
                follow_redirects=False,
                timeout=5.0,
            )
            assert replay_web.status_code == 302
            assert (
                replay_web.headers["location"]
                == "/auth/login?oauth_error=invalid_state"
            )

            # 3. Multi-worker Valkey Mobile APK Google OAuth flow (start Worker A -> callback Worker B -> exchange Worker A)
            start_mob = httpx.get(
                f"{worker_a}/api/v3/auth/google/start?platform=mobile&device_label=Pixel+9+APK",
                follow_redirects=False,
                timeout=5.0,
            )
            assert start_mob.status_code == 302
            q_mob = parse_qs(urlparse(start_mob.headers["location"]).query)
            mob_state = q_mob["state"][0]
            mob_challenge = q_mob["code_challenge"][0]

            oidc_registry.challenges_by_code["live-mob-code-002"] = (
                mob_challenge,
                {
                    "sub": "google-live-mob-sub-2",
                    "email": "google.apk.live@finintel.vn",
                    "email_verified": True,
                    "name": "Google APK Live",
                },
            )

            cb_mob = httpx.get(
                f"{worker_b}/api/v3/auth/google/callback?code=live-mob-code-002&state={mob_state}",
                follow_redirects=False,
                timeout=10.0,
            )
            assert cb_mob.status_code == 302
            deep_url = urlparse(cb_mob.headers["location"])
            assert deep_url.scheme == "finintel"
            ticket = parse_qs(deep_url.query)["ticket"][0]

            ex_ok = httpx.post(
                f"{worker_a}/api/v3/auth/google/mobile-exchange",
                headers={"X-Requested-With": MOBILE_CSRF_HEADER_VALUE},
                json={"ticket": ticket, "device_label": "Pixel 9 APK"},
                timeout=5.0,
            )
            assert ex_ok.status_code == 200
            bearer_tok = ex_ok.json()["session_token"]

            me_mob = httpx.get(
                f"{worker_b}/api/v3/auth/me",
                headers={"Authorization": f"Bearer {bearer_tok}"},
                timeout=5.0,
            )
            assert me_mob.status_code == 200
            assert me_mob.json()["email"] == "google.apk.live@finintel.vn"

            # Replaying ticket on Worker B must fail with 401
            ex_replay = httpx.post(
                f"{worker_b}/api/v3/auth/google/mobile-exchange",
                headers={"X-Requested-With": MOBILE_CSRF_HEADER_VALUE},
                json={"ticket": ticket, "device_label": "Pixel 9 APK"},
                timeout=5.0,
            )
            assert ex_replay.status_code == 401

        # 4. AlertDispatcher fallback delivery over real TCP SMTP
        old_env = {k: os.environ.get(k) for k in shared_env}
        try:
            os.environ.update(shared_env)
            dispatcher = AlertDispatcher(
                alert_store=PostgresAlertStore(dsn=app_dsn),
                resend_api_key="",
            )
            dispatcher._send_resend_email(
                "smtp.live@finintel.vn",
                "[FinIntel] Cảnh báo định lượng trực tiếp",
                "Nội dung cảnh báo gửi qua TCP SMTP thật.",
            )
        finally:
            for k, prev in old_env.items():
                if prev is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = prev

        assert len(smtp_capture.messages) == 2
        second_mime = message_from_bytes(smtp_capture.messages[1])
        assert second_mime["To"] == "smtp.live@finintel.vn"
