"""Verify SHA-256 checksums and test-restore all 3 PostgreSQL databases into temporary DBs.

Verified Sources:
- PostgreSQL ``pg_restore`` Documentation:
  https://www.postgresql.org/docs/16/app-pgrestore.html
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
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from finintel.storage.object_store import ObjectStoreConfig

DEFAULT_BACKUP_DATABASES: tuple[str, ...] = (
    "ducklake_catalog",
    "dagster_state",
    "finintel_app",
)


def _load_backup_module() -> Any:
    repo_root = str(Path(__file__).resolve().parent.parent)
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    return importlib.import_module("scripts.backup_to_r2")


_REQUIRED_APP_TABLES: tuple[tuple[str, str], ...] = (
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


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _replace_dsn_dbname(base_dsn: str, db_name: str) -> str:
    parsed = urlsplit(base_dsn)
    if parsed.scheme not in ("postgresql", "postgres") or not parsed.netloc:
        raise ValueError("Expected a postgresql:// or postgres:// DSN URI.")
    return urlunsplit(
        (parsed.scheme, parsed.netloc, f"/{db_name}", parsed.query, parsed.fragment)
    )


def verify_backup_checksums(
    backup_dir: Path,
    *,
    databases: Sequence[str] = DEFAULT_BACKUP_DATABASES,
) -> dict[str, str]:
    """Validate that all required ``<db>.dump`` files exist and match SHA-256 digests."""
    expected: dict[str, str] = {}
    manifest_path = backup_dir / "finintel_backup.json"
    sha_path = backup_dir / "SHA256SUMS"

    if manifest_path.is_file():
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        for entry in payload.get("files", []):
            if (
                isinstance(entry, dict)
                and entry.get("filename")
                and entry.get("sha256")
            ):
                expected[str(entry["filename"])] = str(entry["sha256"]).lower()
    elif sha_path.is_file():
        for raw_line in sha_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            if len(parts) == 2:
                expected[parts[1].strip().lstrip("*")] = parts[0].strip().lower()
    else:
        raise FileNotFoundError(
            f"Backup directory {backup_dir} is missing finintel_backup.json and SHA256SUMS."
        )

    verified: dict[str, str] = {}
    for db_name in databases:
        filename = f"{db_name}.dump"
        dump_path = backup_dir / filename
        if not dump_path.is_file():
            raise FileNotFoundError(f"Missing backup dump file: {dump_path}")
        if filename not in expected:
            raise ValueError(f"Checksum manifest is missing entry for {filename}.")
        actual_sha = _sha256_file(dump_path).lower()
        if actual_sha != expected[filename]:
            raise ValueError(
                f"SHA-256 checksum mismatch for {filename}: expected {expected[filename]}, got {actual_sha}."
            )
        verified[db_name] = actual_sha
    return verified


def _run_pg_restore(dump_file: Path, target_dsn: str) -> None:
    backup_mod = _load_backup_module()
    clean_dsn, password = backup_mod.split_dsn_password(target_dsn)
    env = os.environ.copy()
    if password is not None:
        env["PGPASSWORD"] = password
    elif "FININTEL_PG_PASSWORD" in env and not env.get("PGPASSWORD"):
        env["PGPASSWORD"] = env["FININTEL_PG_PASSWORD"]
    cmd = [
        "pg_restore",
        "--no-owner",
        "--no-privileges",
        "--exit-on-error",
        f"--dbname={clean_dsn}",
        str(dump_file),
    ]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        err_msg = (proc.stderr or "").strip().splitlines()
        hint = err_msg[-1][:200] if err_msg else "no stderr output"
        if password:
            hint = hint.replace(password, "***")
        raise RuntimeError(
            f"pg_restore failed for {dump_file.name} with exit code {proc.returncode}: {hint}"
        )


def _inspect_restored_finintel_app(conn: object) -> dict[str, object]:
    import psycopg

    assert isinstance(conn, psycopg.Connection)
    table_counts: dict[str, int] = {}
    for schema_name, table_name in _REQUIRED_APP_TABLES:
        exists = conn.execute(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = %s AND table_name = %s
            """,
            (schema_name, table_name),
        ).fetchone()
        if exists is None:
            raise RuntimeError(
                f"Restored finintel_app is missing required table {schema_name}.{table_name}."
            )
        row = conn.execute(
            psycopg.sql.SQL("SELECT COUNT(*) FROM {}.{}").format(
                psycopg.sql.Identifier(schema_name),
                psycopg.sql.Identifier(table_name),
            )
        ).fetchone()
        table_counts[f"{schema_name}.{table_name}"] = int(row[0]) if row else 0

    schema_exists = conn.execute(
        "SELECT 1 FROM information_schema.schemata WHERE schema_name = 'langgraph_checkpoints'"
    ).fetchone()
    if schema_exists is None:
        raise RuntimeError(
            "Restored finintel_app is missing required schema langgraph_checkpoints."
        )
    v4_migration = (
        Path(__file__).resolve().parent.parent
        / "config"
        / "migrations"
        / "app_v4_001_forensic_agent.sql"
    )
    if v4_migration.is_file():
        with conn.cursor() as cur:
            cur.execute(v4_migration.read_text(encoding="utf-8"))
        conn.commit()
    public_exec = conn.execute(
        """
        SELECT has_function_privilege('public', 'public.check_active_ops_user(uuid)', 'EXECUTE')
        WHERE to_regprocedure('public.check_active_ops_user(uuid)') IS NOT NULL
        """
    ).fetchone()
    if public_exec is not None and bool(public_exec[0]):
        raise RuntimeError(
            "Restored finintel_app grants EXECUTE on public.check_active_ops_user(uuid) to PUBLIC."
        )

    ptr_row = conn.execute(
        "SELECT snapshot_id, run_id, published_at "
        "FROM pipeline_state.active_snapshot WHERE singleton = 1"
    ).fetchone()
    return {
        "row_counts": table_counts,
        "langgraph_checkpoints_schema": True,
        "active_snapshot": {
            "snapshot_id": ptr_row[0],
            "run_id": ptr_row[1],
            "published_at": ptr_row[2],
        }
        if ptr_row is not None
        else None,
    }


def _inspect_restored_ducklake_catalog(conn: object) -> dict[str, object]:
    import psycopg

    assert isinstance(conn, psycopg.Connection)
    rows = conn.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
        ORDER BY table_name
        """
    ).fetchall()
    tables = [str(row[0]) for row in rows]
    pointer: dict[str, object] | None = None
    if "finintel_active_snapshot" in tables:
        ptr = conn.execute(
            "SELECT catalog_alias, snapshot_id, ducklake_version, published_at "
            "FROM finintel_active_snapshot LIMIT 1"
        ).fetchone()
        if ptr is not None:
            pointer = {
                "catalog_alias": str(ptr[0]),
                "snapshot_id": str(ptr[1]),
                "ducklake_version": int(ptr[2]),
                "published_at": str(ptr[3]) if ptr[3] is not None else None,
            }
    return {"public_table_count": len(tables), "active_snapshot": pointer}


def _inspect_restored_dagster_state(conn: object) -> dict[str, object]:
    import psycopg

    assert isinstance(conn, psycopg.Connection)
    rows = conn.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
        """
    ).fetchall()
    return {"public_table_count": len(rows)}


def _load_expected_verification(backup_dir: Path) -> dict[str, Any] | None:
    manifest_path = backup_dir / "finintel_backup.json"
    if not manifest_path.is_file():
        return None
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw = payload.get("verification")
    return raw if isinstance(raw, dict) else None


def _assert_restored_consistency(
    db_reports: dict[str, Any],
    *,
    expected_verification: dict[str, Any] | None,
    require_active_snapshot: bool,
) -> None:
    if expected_verification is not None:
        exp_app = expected_verification.get("finintel_app")
        act_app = db_reports.get("finintel_app")
        if isinstance(exp_app, dict) and isinstance(act_app, dict):
            exp_counts = exp_app.get("row_counts")
            act_counts = act_app.get("row_counts")
            if isinstance(exp_counts, dict) and isinstance(act_counts, dict):
                for tbl, exp_cnt in exp_counts.items():
                    if act_counts.get(tbl) != exp_cnt:
                        raise RuntimeError(
                            f"Restored finintel_app table {tbl} row count mismatch: "
                            f"expected {exp_cnt}, got {act_counts.get(tbl)}."
                        )
            exp_app_snap = exp_app.get("active_snapshot_id")
            act_app_ptr = act_app.get("active_snapshot")
            act_app_snap = (
                act_app_ptr.get("snapshot_id")
                if isinstance(act_app_ptr, dict)
                else None
            )
            if act_app_snap != exp_app_snap:
                raise RuntimeError(
                    f"Restored finintel_app active_snapshot mismatch: "
                    f"expected {exp_app_snap!r}, got {act_app_snap!r}."
                )

        exp_lake = expected_verification.get("ducklake_catalog")
        act_lake = db_reports.get("ducklake_catalog")
        if isinstance(exp_lake, dict) and isinstance(act_lake, dict):
            if act_lake.get("public_table_count") != exp_lake.get("public_table_count"):
                raise RuntimeError(
                    "Restored ducklake_catalog public_table_count mismatch: "
                    f"expected {exp_lake.get('public_table_count')}, "
                    f"got {act_lake.get('public_table_count')}."
                )
            exp_lake_snap = exp_lake.get("active_snapshot_id")
            act_lake_ptr = act_lake.get("active_snapshot")
            act_lake_snap = (
                act_lake_ptr.get("snapshot_id")
                if isinstance(act_lake_ptr, dict)
                else None
            )
            if act_lake_snap != exp_lake_snap:
                raise RuntimeError(
                    f"Restored ducklake_catalog active_snapshot mismatch: "
                    f"expected {exp_lake_snap!r}, got {act_lake_snap!r}."
                )

        exp_dag = expected_verification.get("dagster_state")
        act_dag = db_reports.get("dagster_state")
        if isinstance(exp_dag, dict) and isinstance(act_dag, dict):
            if act_dag.get("public_table_count") != exp_dag.get("public_table_count"):
                raise RuntimeError(
                    "Restored dagster_state public_table_count mismatch: "
                    f"expected {exp_dag.get('public_table_count')}, "
                    f"got {act_dag.get('public_table_count')}."
                )

    lake_report = db_reports.get("ducklake_catalog")
    app_report = db_reports.get("finintel_app")
    lake_ptr = (
        lake_report.get("active_snapshot") if isinstance(lake_report, dict) else None
    )
    app_ptr = (
        app_report.get("active_snapshot") if isinstance(app_report, dict) else None
    )
    lake_sid = lake_ptr.get("snapshot_id") if isinstance(lake_ptr, dict) else None
    app_sid = app_ptr.get("snapshot_id") if isinstance(app_ptr, dict) else None

    if lake_sid is not None and app_sid is not None and lake_sid != app_sid:
        raise RuntimeError(
            f"Split-brain backup detected: ducklake_catalog={lake_sid!r} != finintel_app={app_sid!r}."
        )

    if require_active_snapshot:
        if (
            not isinstance(lake_report, dict)
            or int(lake_report.get("public_table_count", 0)) <= 0
        ):
            raise RuntimeError(
                "Restore drill with --require-active-snapshot failed: ducklake_catalog has 0 public tables."
            )
        if not lake_sid or not app_sid:
            raise RuntimeError(
                "Restore drill with --require-active-snapshot failed: active_snapshot pointer is missing."
            )


def verify_restore_drill(
    backup_dir: Path,
    *,
    admin_dsn: str | None = None,
    databases: Sequence[str] = DEFAULT_BACKUP_DATABASES,
    require_active_snapshot: bool = False,
) -> dict[str, object]:
    """Verify checksums, restore into temporary PostgreSQL DBs, inspect schemas, and clean up."""
    import psycopg
    from psycopg import sql

    checksums = verify_backup_checksums(backup_dir, databases=databases)
    expected_verification = _load_expected_verification(backup_dir)
    backup_mod = _load_backup_module()
    env_admin_dsn = os.environ.get("FININTEL_PG_ADMIN_DSN", "").strip()
    if admin_dsn:
        backup_mod.split_dsn_password(admin_dsn)
        resolved_admin_dsn = admin_dsn
    elif env_admin_dsn:
        backup_mod.split_dsn_password(env_admin_dsn)
        resolved_admin_dsn = env_admin_dsn
    else:
        dsns = backup_mod.resolve_database_dsns(databases)
        resolved_admin_dsn = _replace_dsn_dbname(next(iter(dsns.values())), "postgres")

    _, admin_pw = backup_mod.split_dsn_password(resolved_admin_dsn)
    extra_conn_kwargs: dict[str, Any] = {}
    if (
        admin_pw is None
        and not os.environ.get("PGPASSWORD", "").strip()
        and os.environ.get("FININTEL_PG_PASSWORD", "").strip()
    ):
        extra_conn_kwargs["password"] = os.environ["FININTEL_PG_PASSWORD"].strip()

    suffix = uuid4().hex[:8]
    temp_dbs = {db_name: f"{db_name}_restore_verify_{suffix}" for db_name in databases}
    db_reports: dict[str, Any] = {}

    try:
        with psycopg.connect(
            resolved_admin_dsn, autocommit=True, connect_timeout=10, **extra_conn_kwargs
        ) as admin_conn:
            for temp_db in temp_dbs.values():
                admin_conn.execute(
                    sql.SQL("CREATE DATABASE {}").format(sql.Identifier(temp_db))
                )

        for db_name, temp_db in temp_dbs.items():
            temp_dsn = _replace_dsn_dbname(resolved_admin_dsn, temp_db)
            _run_pg_restore(backup_dir / f"{db_name}.dump", temp_dsn)
            with psycopg.connect(
                temp_dsn, connect_timeout=10, **extra_conn_kwargs
            ) as verify_conn:
                if db_name == "finintel_app":
                    db_reports[db_name] = _inspect_restored_finintel_app(verify_conn)
                elif db_name == "ducklake_catalog":
                    db_reports[db_name] = _inspect_restored_ducklake_catalog(
                        verify_conn
                    )
                else:
                    db_reports[db_name] = _inspect_restored_dagster_state(verify_conn)

        _assert_restored_consistency(
            db_reports,
            expected_verification=expected_verification,
            require_active_snapshot=require_active_snapshot,
        )
    finally:
        with psycopg.connect(
            resolved_admin_dsn, autocommit=True, connect_timeout=10, **extra_conn_kwargs
        ) as admin_conn:
            for temp_db in temp_dbs.values():
                admin_conn.execute(
                    """
                    SELECT pg_terminate_backend(pid)
                    FROM pg_stat_activity
                    WHERE datname = %s AND pid <> pg_backend_pid()
                    """,
                    (temp_db,),
                )
                admin_conn.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {}").format(
                        sql.Identifier(temp_db)
                    )
                )

    return {
        "status": "VERIFIED",
        "checksums_verified": True,
        "checksums": checksums,
        "databases": db_reports,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify SHA-256 backup manifest and test-restore all 3 FinIntel PostgreSQL DBs."
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help="Directory containing <db>.dump files and finintel_backup.json / SHA256SUMS.",
    )
    parser.add_argument(
        "--run-fresh-backup",
        action="store_true",
        help="Create a fresh local 3-DB dump in a temp directory and immediately verify restore.",
    )
    parser.add_argument(
        "--admin-dsn",
        default=None,
        help=(
            "Optional passwordless postgres:// admin DSN URI "
            "(prefer FININTEL_PG_ADMIN_DSN + PGPASSWORD)."
        ),
    )
    parser.add_argument(
        "--require-active-snapshot",
        action="store_true",
        help="Fail unless restored ducklake_catalog and finintel_app both hold a matching active snapshot.",
    )
    args = parser.parse_args(argv)

    effective_admin_dsn: str | None = None
    if args.admin_dsn is not None:
        backup_mod = _load_backup_module()
        try:
            clean_cli_dsn, cli_password = backup_mod.split_dsn_password(args.admin_dsn)
        except ValueError as exc:
            parser.error(str(exc))
        if cli_password is not None:
            parser.error(
                "Do not pass passwords via --admin-dsn; set FININTEL_PG_ADMIN_DSN or PGPASSWORD instead."
            )
        effective_admin_dsn = clean_cli_dsn
    else:
        env_admin = os.environ.get("FININTEL_PG_ADMIN_DSN", "").strip()
        if env_admin:
            effective_admin_dsn = env_admin

    if args.run_fresh_backup:
        backup_mod = _load_backup_module()
        with tempfile.TemporaryDirectory(prefix="finintel_restore_drill_") as tmpdir:
            out_dir = Path(tmpdir)
            backup_mod.run_backup(
                store_cfg=ObjectStoreConfig(backend="local"),
                data_root=Path("data"),
                retention_days=7,
                dry_run=False,
                local_only=True,
                output_dir=out_dir,
            )
            report = verify_restore_drill(
                out_dir,
                admin_dsn=effective_admin_dsn,
                require_active_snapshot=bool(args.require_active_snapshot),
            )
    elif args.backup_dir is not None:
        report = verify_restore_drill(
            args.backup_dir,
            admin_dsn=effective_admin_dsn,
            require_active_snapshot=bool(args.require_active_snapshot),
        )
    else:
        parser.error("Provide --backup-dir or --run-fresh-backup.")

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
