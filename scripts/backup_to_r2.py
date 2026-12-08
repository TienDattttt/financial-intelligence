"""Back up all three PostgreSQL databases and a SHA-256 manifest locally or to Cloudflare R2.

Verified Sources:
- Cloudflare R2 Free Tier (10 GB storage, $0 egress): https://developers.cloudflare.com/r2/pricing/
- Cloudflare R2 S3 SigV4 API: https://developers.cloudflare.com/r2/api/s3/api/
- PostgreSQL ``pg_dump --format=custom``: https://www.postgresql.org/docs/16/app-pgdump.html

Guardrails:
- Lazy-imports ``boto3`` during live upload when installed, falling back to a built-in
  SigV4 S3/R2 client over locked ``httpx`` so CI and CD require zero unlocked PyPI fetches.
- Strips database passwords from ``pg_dump`` CLI ``argv`` and passes ``PGPASSWORD`` via ``env``.
- Zero SQLite references; covers ``ducklake_catalog``, ``dagster_state``, and ``finintel_app``.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import importlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from xml.etree import ElementTree

from finintel.storage.object_store import ObjectStoreConfig

R2_FREE_TIER_BYTES = 10 * (1024**3)
R2_WARN_BYTES = 8 * (1024**3)
DEFAULT_RETENTION_DAYS = 7
DEFAULT_BACKUP_DATABASES: tuple[str, ...] = (
    "ducklake_catalog",
    "dagster_state",
    "finintel_app",
)
_DB_DSN_ENV_MAP: dict[str, str] = {
    "ducklake_catalog": "FININTEL_DUCKLAKE_PG_DSN",
    "dagster_state": "FININTEL_DAGSTER_PG_DSN",
    "finintel_app": "FININTEL_APP_PG_DSN",
}


@dataclass(frozen=True)
class BackupArtifact:
    """Single backup object tracked in Cloudflare R2 for retention pruning."""

    key: str
    size_bytes: int
    created_at: datetime


@dataclass(frozen=True)
class RetentionPlan:
    """Deterministic retention and R2 80% cap pruning plan."""

    keep_keys: tuple[str, ...]
    delete_keys: tuple[str, ...]
    projected_total_bytes: int
    warn_threshold_bytes: int
    exceeds_warn_threshold: bool


def plan_backup_retention(
    *,
    existing_objects: Sequence[BackupArtifact],
    new_artifact: BackupArtifact,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    max_total_bytes: int = R2_WARN_BYTES,
    now: datetime | None = None,
) -> RetentionPlan:
    """Compute which old R2 backups to prune to satisfy age retention and < 8 GB cap."""
    if retention_days < 1 or max_total_bytes < 1:
        raise ValueError("retention_days and max_total_bytes must be >= 1.")

    cutoff = (now or datetime.now(UTC)) - timedelta(days=retention_days)
    delete_keys: list[str] = []
    candidates: list[BackupArtifact] = []
    for obj in existing_objects:
        if obj.key == new_artifact.key:
            continue
        if obj.created_at < cutoff:
            delete_keys.append(obj.key)
        else:
            candidates.append(obj)

    candidates.sort(key=lambda item: item.created_at, reverse=True)
    kept: list[BackupArtifact] = []
    running_bytes = max(0, int(new_artifact.size_bytes))
    for obj in candidates:
        size = max(0, int(obj.size_bytes))
        if running_bytes + size < max_total_bytes:
            kept.append(obj)
            running_bytes += size
        else:
            delete_keys.append(obj.key)

    return RetentionPlan(
        keep_keys=(new_artifact.key, *(obj.key for obj in kept)),
        delete_keys=tuple(sorted(set(delete_keys))),
        projected_total_bytes=running_bytes,
        warn_threshold_bytes=max_total_bytes,
        exceeds_warn_threshold=running_bytes >= max_total_bytes,
    )


def _s3_uri_encode(value: str, *, encode_slash: bool = True) -> str:
    safe_chars = "-_.~" if encode_slash else "/-_.~"
    return quote(value, safe=safe_chars)


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_s3_xml(raw_xml: bytes) -> ElementTree.Element:
    upper_xml = raw_xml.upper()
    if b"<!DOCTYPE" in upper_xml or b"<!ENTITY" in upper_xml:
        raise ValueError(
            "Rejected S3 XML response containing DOCTYPE or ENTITY declaration."
        )
    return ElementTree.fromstring(raw_xml)


class _ListObjectsV2Paginator:
    """Boto3-compatible ``list_objects_v2`` paginator backed by ``_HttpxSigV4R2Client``."""

    def __init__(self, client: _HttpxSigV4R2Client) -> None:
        self._client = client

    def paginate(self, *, Bucket: str, Prefix: str = "") -> Iterator[dict[str, Any]]:
        seen_tokens: set[str] = set()
        continuation_token: str | None = None
        while True:
            query: dict[str, str] = {"list-type": "2", "prefix": Prefix}
            if continuation_token is not None:
                query["continuation-token"] = continuation_token
            raw_xml = self._client._request(
                "GET",
                bucket=Bucket,
                key="",
                query=query,
            )
            root = _parse_s3_xml(raw_xml)
            contents: list[dict[str, Any]] = []
            is_truncated = False
            next_token: str | None = None
            for child in root:
                cname = _xml_local_name(child.tag)
                if cname == "IsTruncated":
                    is_truncated = (child.text or "").strip().lower() == "true"
                elif cname == "NextContinuationToken" and child.text:
                    next_token = child.text.strip()
                elif cname == "Contents":
                    obj_key: str | None = None
                    obj_size = 0
                    obj_modified: datetime | None = None
                    for field in child:
                        fname = _xml_local_name(field.tag)
                        ftext = (field.text or "").strip()
                        if fname == "Key":
                            obj_key = ftext
                        elif fname == "Size" and ftext:
                            obj_size = int(ftext)
                        elif fname == "LastModified" and ftext:
                            obj_modified = datetime.fromisoformat(
                                ftext.replace("Z", "+00:00")
                            ).astimezone(UTC)
                    if obj_key is not None and obj_modified is not None:
                        contents.append(
                            {
                                "Key": obj_key,
                                "Size": obj_size,
                                "LastModified": obj_modified,
                            }
                        )
            yield {"Contents": contents, "IsTruncated": is_truncated}
            if not is_truncated:
                break
            if not next_token or next_token in seen_tokens:
                raise RuntimeError(
                    "R2 list_objects_v2 reported IsTruncated=true without a fresh NextContinuationToken."
                )
            seen_tokens.add(next_token)
            continuation_token = next_token


class _HttpxSigV4R2Client:
    """Minimal SigV4 S3/R2 client over locked ``httpx`` requiring zero ``boto3`` install."""

    def __init__(
        self,
        cfg: ObjectStoreConfig,
        *,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        session_token: str | None = None,
        transport: Any = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        if access_key_id is None or secret_access_key is None:
            resolved_id, resolved_secret = cfg.resolve_credentials()
            self._access_key_id = access_key_id or resolved_id
            self._secret_access_key = secret_access_key or resolved_secret
        else:
            self._access_key_id = access_key_id
            self._secret_access_key = secret_access_key
        self._session_token = (
            session_token if session_token is not None else cfg.resolve_session_token()
        )
        self._cfg = cfg
        self._transport = transport
        self._now_fn = now_fn or (lambda: datetime.now(UTC))

    def _resolve_target(self, bucket: str, key: str) -> tuple[str, str, str]:
        endpoint = (
            self._cfg.endpoint_url or f"https://s3.{self._cfg.region}.amazonaws.com"
        )
        parsed = urlsplit(endpoint)
        if not parsed.scheme or not parsed.netloc:
            raise ValueError("Invalid object store endpoint URL.")
        clean_key = key.lstrip("/")
        if self._cfg.url_style == "vhost" and "." not in bucket:
            host_header = f"{bucket}.{parsed.netloc}"
            canonical_uri = (
                f"/{_s3_uri_encode(clean_key, encode_slash=False)}"
                if clean_key
                else "/"
            )
        else:
            host_header = parsed.netloc
            enc_bucket = _s3_uri_encode(bucket)
            canonical_uri = (
                f"/{enc_bucket}/{_s3_uri_encode(clean_key, encode_slash=False)}"
                if clean_key
                else f"/{enc_bucket}"
            )
        return parsed.scheme, host_header, canonical_uri

    def _request(
        self,
        method: str,
        *,
        bucket: str,
        key: str,
        query: Mapping[str, str] | None = None,
        body: bytes | Iterator[bytes] = b"",
        payload_sha256: str | None = None,
        content_length: int | None = None,
        content_type: str | None = None,
        content_md5: str | None = None,
    ) -> bytes:
        httpx_mod: Any = importlib.import_module("httpx")
        scheme, host_header, canonical_uri = self._resolve_target(bucket, key)
        now = self._now_fn().astimezone(UTC)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        region = self._cfg.region or "auto"

        if payload_sha256 is None:
            if not isinstance(body, bytes):
                raise ValueError("payload_sha256 is required when streaming body.")
            payload_sha256 = hashlib.sha256(body).hexdigest()

        sorted_q = sorted(
            (_s3_uri_encode(k), _s3_uri_encode(v)) for k, v in (query or {}).items()
        )
        canonical_qs = "&".join(f"{ek}={ev}" for ek, ev in sorted_q)

        sign_headers: dict[str, str] = {
            "host": host_header,
            "x-amz-content-sha256": payload_sha256,
            "x-amz-date": amz_date,
        }
        if content_md5 is not None:
            sign_headers["content-md5"] = content_md5
        if content_type is not None:
            sign_headers["content-type"] = content_type
        if self._session_token is not None:
            sign_headers["x-amz-security-token"] = self._session_token

        ordered_hdrs = sorted(sign_headers.items())
        canonical_headers = "".join(f"{hk}:{hv.strip()}\n" for hk, hv in ordered_hdrs)
        signed_headers = ";".join(hk for hk, _ in ordered_hdrs)
        canonical_request = "\n".join(
            [
                method.upper(),
                canonical_uri,
                canonical_qs,
                canonical_headers,
                signed_headers,
                payload_sha256,
            ]
        )
        credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                credential_scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        k_date = _hmac_sha256(
            f"AWS4{self._secret_access_key}".encode("utf-8"), date_stamp
        )
        k_region = _hmac_sha256(k_date, region)
        k_service = _hmac_sha256(k_region, "s3")
        k_signing = _hmac_sha256(k_service, "aws4_request")
        signature = hmac.new(
            k_signing, string_to_sign.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        authorization = (
            f"AWS4-HMAC-SHA256 Credential={self._access_key_id}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )

        wire_headers: dict[str, str] = {
            "Host": host_header,
            "x-amz-content-sha256": payload_sha256,
            "x-amz-date": amz_date,
            "Authorization": authorization,
        }
        if content_md5 is not None:
            wire_headers["Content-MD5"] = content_md5
        if content_type is not None:
            wire_headers["Content-Type"] = content_type
        if content_length is not None:
            wire_headers["Content-Length"] = str(content_length)
        if self._session_token is not None:
            wire_headers["x-amz-security-token"] = self._session_token

        url = f"{scheme}://{host_header}{canonical_uri}"
        if canonical_qs:
            url = f"{url}?{canonical_qs}"

        client_kwargs: dict[str, Any] = {
            "verify": self._cfg.use_ssl,
            "follow_redirects": False,
            "trust_env": False,
            "timeout": httpx_mod.Timeout(60.0, connect=10.0),
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        with httpx_mod.Client(**client_kwargs) as http_client:
            resp = http_client.request(
                method.upper(),
                url,
                headers=wire_headers,
                content=body,
            )
            if resp.status_code >= 400:
                raise RuntimeError(
                    f"R2 S3 {method.upper()} request failed with HTTP {resp.status_code}."
                )
            return bytes(resp.content)

    def upload_file(self, local_path: str | Path, bucket: str, key: str) -> None:
        path = Path(local_path)
        payload_hash = _sha256_file(path)
        size_bytes = path.stat().st_size

        def _stream_chunks() -> Iterator[bytes]:
            with path.open("rb") as fh:
                while chunk := fh.read(1024 * 1024):
                    yield chunk

        self._request(
            "PUT",
            bucket=bucket,
            key=key,
            body=_stream_chunks(),
            payload_sha256=payload_hash,
            content_length=size_bytes,
            content_type="application/octet-stream",
        )

    def get_paginator(self, operation_name: str) -> _ListObjectsV2Paginator:
        if operation_name != "list_objects_v2":
            raise ValueError(f"Unsupported S3 paginator: {operation_name!r}")
        return _ListObjectsV2Paginator(self)

    def delete_objects(
        self, *, Bucket: str, Delete: Mapping[str, Any]
    ) -> dict[str, Any]:
        del_root = ElementTree.Element("Delete")
        quiet_el = ElementTree.SubElement(del_root, "Quiet")
        quiet_el.text = "false"
        for item in Delete.get("Objects", []):
            obj_el = ElementTree.SubElement(del_root, "Object")
            key_el = ElementTree.SubElement(obj_el, "Key")
            key_el.text = str(item["Key"])
        xml_bytes = ElementTree.tostring(
            del_root, encoding="utf-8", xml_declaration=True
        )
        content_md5 = base64.b64encode(
            hashlib.md5(xml_bytes, usedforsecurity=False).digest()
        ).decode("ascii")
        resp_bytes = self._request(
            "POST",
            bucket=Bucket,
            key="",
            query={"delete": ""},
            body=xml_bytes,
            content_length=len(xml_bytes),
            content_type="application/xml",
            content_md5=content_md5,
        )
        deleted: list[dict[str, str]] = []
        errors: list[dict[str, str]] = []
        if resp_bytes.strip():
            root = _parse_s3_xml(resp_bytes)
            for child in root:
                cname = _xml_local_name(child.tag)
                if cname == "Deleted":
                    for sub in child:
                        if _xml_local_name(sub.tag) == "Key" and sub.text:
                            deleted.append({"Key": sub.text})
                elif cname == "Error":
                    err_entry: dict[str, str] = {}
                    for sub in child:
                        sname = _xml_local_name(sub.tag)
                        if sname in ("Key", "Code", "Message") and sub.text is not None:
                            err_entry[sname] = sub.text
                    errors.append(err_entry)
        return {"Deleted": deleted, "Errors": errors}


def _create_r2_client(cfg: ObjectStoreConfig) -> Any:
    key_id, secret_key = cfg.resolve_credentials()
    session_token = cfg.resolve_session_token()
    try:
        boto3_mod: Any = importlib.import_module("boto3")
    except ModuleNotFoundError:
        return _HttpxSigV4R2Client(
            cfg,
            access_key_id=key_id,
            secret_access_key=secret_key,
            session_token=session_token,
        )
    kwargs: dict[str, Any] = {
        "endpoint_url": cfg.endpoint_url,
        "region_name": cfg.region,
        "aws_access_key_id": key_id,
        "aws_secret_access_key": secret_key,
    }
    if session_token is not None:
        kwargs["aws_session_token"] = session_token
    return boto3_mod.client("s3", **kwargs)


def _estimate_local_backup_bytes(data_root: Path) -> int:
    total = 0
    meta_dir = data_root / "metadata"
    if meta_dir.is_dir():
        for p in meta_dir.glob("*.json"):
            total += p.stat().st_size
    return max(total, 1024)


def _replace_dsn_dbname(base_dsn: str, db_name: str) -> str:
    parsed = urlsplit(base_dsn)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("Invalid base PostgreSQL DSN URL.")
    return urlunsplit(
        (parsed.scheme, parsed.netloc, f"/{db_name}", parsed.query, parsed.fragment)
    )


def resolve_database_dsns(
    databases: Sequence[str] = DEFAULT_BACKUP_DATABASES,
) -> dict[str, str]:
    """Resolve libpq DSNs for all requested PostgreSQL databases from env variables."""
    resolved: dict[str, str] = {}
    template_dsn: str | None = None

    for db_name in databases:
        env_name = _DB_DSN_ENV_MAP.get(db_name)
        explicit = os.environ.get(env_name, "").strip() if env_name else ""
        if explicit:
            resolved[db_name] = explicit
            if template_dsn is None:
                template_dsn = explicit

    if template_dsn is None:
        for fallback_env in (
            "FININTEL_DUCKLAKE_PG_DSN",
            "FININTEL_APP_PG_DSN",
            "FININTEL_DAGSTER_PG_DSN",
            "FININTEL_STATE_PG_DSN",
        ):
            candidate = os.environ.get(fallback_env, "").strip()
            if candidate:
                template_dsn = candidate
                break

    if template_dsn is not None:
        for db_name in databases:
            if db_name not in resolved:
                resolved[db_name] = _replace_dsn_dbname(template_dsn, db_name)
        return resolved

    user = (
        os.environ.get("FININTEL_PG_USER", "").strip()
        or os.environ.get("PGUSER", "").strip()
        or "finintel"
    )
    password = (
        os.environ.get("FININTEL_PG_PASSWORD", "").strip()
        or os.environ.get("PGPASSWORD", "").strip()
    )
    host = (
        os.environ.get("FININTEL_PG_HOST", "").strip()
        or os.environ.get("PGHOST", "").strip()
        or "127.0.0.1"
    )
    port = (
        os.environ.get("FININTEL_PG_PORT", "").strip()
        or os.environ.get("PGPORT", "").strip()
        or "5432"
    )
    if not password:
        raise ValueError(
            "PostgreSQL DSN or FININTEL_PG_PASSWORD/PGPASSWORD is required for live backup."
        )
    for db_name in databases:
        resolved[db_name] = (
            f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{db_name}"
        )
    return resolved


def split_dsn_password(dsn: str) -> tuple[str, str | None]:
    """Validate a PostgreSQL connection URI and strip embedded userinfo/query passwords."""
    cleaned = dsn.strip()
    if not cleaned or any(ch in cleaned for ch in ("\x00", "\r", "\n")):
        raise ValueError(
            "Expected a valid postgresql:// or postgres:// DSN URI for pg_dump/pg_restore."
        )
    parsed = urlsplit(cleaned)
    if parsed.scheme not in ("postgresql", "postgres") or not parsed.netloc:
        raise ValueError(
            "Expected a postgresql:// or postgres:// DSN URI for pg_dump/pg_restore."
        )
    userinfo, sep, hostport = parsed.netloc.rpartition("@")
    if not hostport:
        raise ValueError(
            "Expected a non-empty host in PostgreSQL DSN URI for pg_dump/pg_restore."
        )
    password: str | None = None
    if sep:
        raw_user, pw_sep, raw_pw = userinfo.partition(":")
        if pw_sep:
            password = unquote(raw_pw)
        clean_netloc = f"{raw_user}@{hostport}" if raw_user else hostport
    else:
        clean_netloc = parsed.netloc

    clean_query_parts: list[str] = []
    for part in parsed.query.split("&"):
        if not part:
            continue
        key, eq_sep, raw_val = part.partition("=")
        if unquote(key).strip().lower() == "password":
            if eq_sep:
                password = unquote(raw_val)
            continue
        clean_query_parts.append(part)

    clean_dsn = urlunsplit(
        (
            parsed.scheme,
            clean_netloc,
            parsed.path,
            "&".join(clean_query_parts),
            parsed.fragment,
        )
    )
    return clean_dsn, password


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _run_pg_dump(dsn: str, output_file: Path) -> None:
    clean_dsn, password = split_dsn_password(dsn)
    env = os.environ.copy()
    if password is not None:
        env["PGPASSWORD"] = password
    elif "FININTEL_PG_PASSWORD" in env and not env.get("PGPASSWORD"):
        env["PGPASSWORD"] = env["FININTEL_PG_PASSWORD"]
    cmd = [
        "pg_dump",
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        f"--file={output_file}",
        clean_dsn,
    ]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        err_msg = (proc.stderr or "").strip().splitlines()
        hint = err_msg[-1][:200] if err_msg else "no stderr output"
        if password:
            hint = hint.replace(password, "***")
        raise RuntimeError(
            f"pg_dump failed for {output_file.name} with exit code {proc.returncode}: {hint}"
        )


def _collect_source_db_verification(
    databases: Sequence[str],
    dsns: Mapping[str, str],
) -> dict[str, object]:
    """Capture authoritative source-DB counts & snapshot pointers before dumping."""
    psycopg_mod: Any = importlib.import_module("psycopg")
    sql_mod: Any = importlib.import_module("psycopg.sql")

    required_app_tables: tuple[tuple[str, str], ...] = (
        ("public", "users"),
        ("public", "watchlists"),
        ("public", "saved_screens"),
        ("public", "api_keys"),
        ("public", "forensic_investigation_runs"),
        ("public", "forensic_investigation_steps"),
        ("public", "forensic_pdf_extracts"),
        ("public", "forensic_ops_escalations"),
        ("public", "forensic_budget_ledger"),
        ("public", "forensic_budget_reservations"),
        ("pipeline_state", "pipeline_runs"),
        ("pipeline_state", "active_snapshot"),
    )
    report: dict[str, object] = {}
    for db_name in databases:
        dsn = dsns[db_name]
        with psycopg_mod.connect(dsn, connect_timeout=10) as conn:
            if db_name == "finintel_app":
                row_counts: dict[str, int] = {}
                for schema_name, table_name in required_app_tables:
                    exists = conn.execute(
                        """
                        SELECT 1
                        FROM information_schema.tables
                        WHERE table_schema = %s AND table_name = %s
                        """,
                        (schema_name, table_name),
                    ).fetchone()
                    if exists is None:
                        continue
                    row = conn.execute(
                        sql_mod.SQL("SELECT COUNT(*) FROM {}.{}").format(
                            sql_mod.Identifier(schema_name),
                            sql_mod.Identifier(table_name),
                        )
                    ).fetchone()
                    row_counts[f"{schema_name}.{table_name}"] = (
                        int(row[0]) if row else 0
                    )
                ptr_row = None
                if "pipeline_state.active_snapshot" in row_counts:
                    ptr_row = conn.execute(
                        "SELECT snapshot_id FROM pipeline_state.active_snapshot WHERE singleton = 1"
                    ).fetchone()
                report[db_name] = {
                    "row_counts": row_counts,
                    "active_snapshot_id": str(ptr_row[0])
                    if ptr_row is not None and ptr_row[0] is not None
                    else None,
                }
            elif db_name == "ducklake_catalog":
                tables = [
                    str(r[0])
                    for r in conn.execute(
                        """
                        SELECT table_name
                        FROM information_schema.tables
                        WHERE table_schema = 'public'
                        """
                    ).fetchall()
                ]
                ptr_id: str | None = None
                if "finintel_active_snapshot" in tables:
                    ptr = conn.execute(
                        "SELECT snapshot_id FROM finintel_active_snapshot LIMIT 1"
                    ).fetchone()
                    if ptr is not None and ptr[0] is not None:
                        ptr_id = str(ptr[0])
                report[db_name] = {
                    "public_table_count": len(tables),
                    "active_snapshot_id": ptr_id,
                }
            else:
                tables = [
                    str(r[0])
                    for r in conn.execute(
                        """
                        SELECT table_name
                        FROM information_schema.tables
                        WHERE table_schema = 'public'
                        """
                    ).fetchall()
                ]
                report[db_name] = {"public_table_count": len(tables)}
    return report


def _dump_databases_to_dir(
    target_dir: Path,
    *,
    stamp: str,
    databases: Sequence[str],
    dsns: dict[str, str],
    key_prefix: str | None = None,
) -> tuple[list[dict[str, object]], Path, Path, int]:
    target_dir.mkdir(parents=True, exist_ok=True)
    verification = _collect_source_db_verification(databases, dsns)
    file_entries: list[dict[str, object]] = []
    sha_lines: list[str] = []
    total_dump_bytes = 0

    for db_name in databases:
        filename = f"{db_name}.dump"
        dump_path = target_dir / filename
        _run_pg_dump(dsns[db_name], dump_path)
        size_bytes = dump_path.stat().st_size
        checksum = _sha256_file(dump_path)
        total_dump_bytes += size_bytes
        entry: dict[str, object] = {
            "database": db_name,
            "filename": filename,
            "size_bytes": size_bytes,
            "sha256": checksum,
        }
        if key_prefix is not None:
            entry["key"] = f"{key_prefix}/{filename}"
        file_entries.append(entry)
        sha_lines.append(f"{checksum}  {filename}\n")

    sha_path = target_dir / "SHA256SUMS"
    sha_path.write_text("".join(sha_lines), encoding="utf-8")

    manifest_payload = {
        "timestamp_utc": stamp,
        "databases": list(databases),
        "files": file_entries,
        "keys": [entry.get("key", entry["filename"]) for entry in file_entries],
        "verification": verification,
    }
    manifest_path = target_dir / "finintel_backup.json"
    manifest_path.write_text(json.dumps(manifest_payload, indent=2), encoding="utf-8")
    total_bytes = (
        total_dump_bytes + sha_path.stat().st_size + manifest_path.stat().st_size
    )
    return file_entries, manifest_path, sha_path, total_bytes


def run_backup(
    *,
    store_cfg: ObjectStoreConfig,
    data_root: Path,
    retention_days: int,
    dry_run: bool,
    databases: Sequence[str] = DEFAULT_BACKUP_DATABASES,
    local_only: bool = False,
    output_dir: Path | None = None,
) -> dict[str, object]:
    """Execute, dump locally, or dry-run a 3-DB PostgreSQL + SHA-256 backup."""
    now = datetime.now(UTC)
    stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
    backup_dir = store_cfg.s3_key(f"backups/{stamp}")
    backup_key = f"{backup_dir}/finintel_backup.json"
    est_bytes = _estimate_local_backup_bytes(data_root)

    if dry_run:
        plan = plan_backup_retention(
            existing_objects=[],
            new_artifact=BackupArtifact(
                key=backup_key, size_bytes=est_bytes, created_at=now
            ),
            retention_days=retention_days,
            max_total_bytes=R2_WARN_BYTES,
            now=now,
        )
        return {
            "dry_run": True,
            "local_only": bool(local_only),
            "timestamp_utc": stamp,
            "databases": list(databases),
            "target_bucket": store_cfg.bucket,
            "endpoint_url": store_cfg.endpoint_url,
            "backup_key": backup_key,
            "estimated_bytes": est_bytes,
            "retention_days": retention_days,
            "max_total_bytes": R2_WARN_BYTES,
            "keep_keys": list(plan.keep_keys),
            "delete_keys": list(plan.delete_keys),
            "projected_total_bytes": plan.projected_total_bytes,
            "exceeds_warn_threshold": plan.exceeds_warn_threshold,
        }

    dsns = resolve_database_dsns(databases)

    if local_only:
        if output_dir is None:
            raise ValueError("--output-dir is required when --local-only is set.")
        files, manifest_path, sha_path, total_bytes = _dump_databases_to_dir(
            output_dir,
            stamp=stamp,
            databases=databases,
            dsns=dsns,
        )
        return {
            "dry_run": False,
            "local_only": True,
            "timestamp_utc": stamp,
            "databases": list(databases),
            "output_dir": str(output_dir),
            "manifest_path": str(manifest_path),
            "sha256sums_path": str(sha_path),
            "files": files,
            "total_bytes": total_bytes,
        }

    client = _create_r2_client(store_cfg)
    assert store_cfg.bucket is not None

    with tempfile.TemporaryDirectory(prefix="finintel_r2_backup_") as tmpdir:
        tmp_path = Path(tmpdir)
        files, manifest_path, sha_path, uploaded_bytes = _dump_databases_to_dir(
            tmp_path,
            stamp=stamp,
            databases=databases,
            dsns=dsns,
            key_prefix=backup_dir,
        )
        for entry in files:
            filename = str(entry["filename"])
            client.upload_file(
                str(tmp_path / filename), store_cfg.bucket, str(entry["key"])
            )
        client.upload_file(str(sha_path), store_cfg.bucket, f"{backup_dir}/SHA256SUMS")
        client.upload_file(str(manifest_path), store_cfg.bucket, backup_key)

    known_filenames = {f"{db}.dump" for db in databases} | {
        "pg_primary.dump",
        "SHA256SUMS",
        "finintel_backup.json",
    }
    backup_prefix = f"{store_cfg.s3_key('backups').rstrip('/')}/"
    existing: dict[str, list[BackupArtifact]] = {}
    for page in client.get_paginator("list_objects_v2").paginate(
        Bucket=store_cfg.bucket, Prefix=backup_prefix
    ):
        for item in page.get("Contents", []):
            key = str(item["Key"])
            directory, filename = key.rsplit("/", 1)
            if directory == backup_dir or filename not in known_filenames:
                continue
            existing.setdefault(directory, []).append(
                BackupArtifact(
                    key=key,
                    size_bytes=int(item["Size"]),
                    created_at=item["LastModified"].astimezone(UTC),
                )
            )
    plan = plan_backup_retention(
        existing_objects=[
            BackupArtifact(
                key=directory,
                size_bytes=sum(obj.size_bytes for obj in files_grp),
                created_at=max(obj.created_at for obj in files_grp),
            )
            for directory, files_grp in existing.items()
        ],
        new_artifact=BackupArtifact(
            key=backup_dir, size_bytes=uploaded_bytes, created_at=now
        ),
        retention_days=retention_days,
        max_total_bytes=R2_WARN_BYTES,
        now=now,
    )
    delete_keys = [obj.key for group in plan.delete_keys for obj in existing[group]]
    for start in range(0, len(delete_keys), 1000):
        result = client.delete_objects(
            Bucket=store_cfg.bucket,
            Delete={"Objects": [{"Key": k} for k in delete_keys[start : start + 1000]]},
        )
        if result.get("Errors"):
            raise RuntimeError("R2 did not delete every expired backup object.")
    return {
        "dry_run": False,
        "local_only": False,
        "timestamp_utc": stamp,
        "databases": list(databases),
        "target_bucket": store_cfg.bucket,
        "backup_key": backup_key,
        "files": files,
        "uploaded_bytes": uploaded_bytes,
        "deleted_keys": delete_keys,
        "projected_total_bytes": plan.projected_total_bytes,
        "exceeds_warn_threshold": plan.exceeds_warn_threshold,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Backup all 3 FinIntel PostgreSQL databases & manifest locally or to Cloudflare R2."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute backup & retention plan without network I/O.",
    )
    parser.add_argument(
        "--local-only",
        action="store_true",
        help="Write dumps and SHA-256 manifest locally without uploading to R2.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory when using --local-only.",
    )
    parser.add_argument(
        "--data-root", type=Path, default=Path("data"), help="FinIntel data directory."
    )
    parser.add_argument(
        "--bucket",
        default=os.environ.get("FININTEL_OBJECT_STORE_BUCKET"),
        help="R2 bucket name.",
    )
    parser.add_argument(
        "--endpoint-url",
        default=os.environ.get("FININTEL_R2_ENDPOINT_URL"),
        help="R2 S3 endpoint URL.",
    )
    parser.add_argument(
        "--prefix",
        default=os.environ.get("FININTEL_OBJECT_STORE_PREFIX", "finintel/lakehouse"),
    )
    parser.add_argument("--retention-days", type=int, default=DEFAULT_RETENTION_DAYS)
    args = parser.parse_args(argv)

    cfg = ObjectStoreConfig(
        backend="local" if args.local_only else "r2",
        bucket=args.bucket,
        prefix=args.prefix,
        endpoint_url=args.endpoint_url,
        region="auto",
        use_ssl=True,
    )
    result = run_backup(
        store_cfg=cfg,
        data_root=args.data_root,
        retention_days=args.retention_days,
        dry_run=bool(args.dry_run),
        local_only=bool(args.local_only),
        output_dir=args.output_dir,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
