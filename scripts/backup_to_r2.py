"""Back up all three PostgreSQL databases and a SHA-256 manifest locally or to Cloudflare R2.

Verified Sources:
- Cloudflare R2 Free Tier (10 GB storage, $0 egress): https://developers.cloudflare.com/r2/pricing/
- PostgreSQL ``pg_dump --format=custom``: https://www.postgresql.org/docs/16/app-pgdump.html

Guardrails:
- Lazy-imports ``boto3`` during live upload only so CI ``mvp-checks`` and ``--dry-run``
  execute offline. Zero SQLite references; covers ``ducklake_catalog``, ``dagster_state``,
  and ``finintel_app``.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlsplit, urlunsplit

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


def _create_r2_client(cfg: ObjectStoreConfig) -> Any:
    boto3_mod: Any = importlib.import_module("boto3")
    key_id, secret_key = cfg.resolve_credentials()
    return boto3_mod.client(
        "s3",
        endpoint_url=cfg.endpoint_url,
        region_name=cfg.region,
        aws_access_key_id=key_id,
        aws_secret_access_key=secret_key,
    )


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
            f"postgresql://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{db_name}"
        )
    return resolved


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _run_pg_dump(dsn: str, output_file: Path) -> None:
    cmd = [
        "pg_dump",
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        f"--file={output_file}",
        dsn,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        err_msg = (proc.stderr or "").strip().splitlines()
        hint = err_msg[-1][:200] if err_msg else "no stderr output"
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
