"""Integration tests for Phase 6 Task T6.1 (3-DB PG backup & restore drill)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import pytest

from finintel.analytics.tables import build_analytics_tables
from finintel.auth._pg_store import PostgresAppStore
from finintel.auth.dependencies import UserRole
from finintel.auth.passwords import hash_password, sha256_hex
from finintel.pipeline.state_store import StateStore
from finintel.storage.ducklake_store import DuckLakeStore
from scripts.backup_to_r2 import (
    DEFAULT_BACKUP_DATABASES,
    main as backup_main,
    resolve_database_dsns,
)
from scripts.verify_backup_restore import (
    verify_backup_checksums,
    verify_restore_drill,
)
from tests.real_financial import AS_OF, archived_financials


def _container_pg_dsn(host_dsn: str) -> str:
    parsed = urlsplit(host_dsn)
    userinfo, _, hostport = parsed.netloc.rpartition("@")
    _, _, port = hostport.partition(":")
    target_host = f"postgres:{port}" if port else "postgres"
    netloc = f"{userinfo}@{target_host}" if userinfo else target_host
    return urlunsplit(
        (parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment)
    )


def _seed_live_test_databases(tmp_path: Path) -> str:
    """Seed one real user and one real archived FPT DuckLake snapshot across PG test DBs."""
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    app_store = PostgresAppStore(dsn=app_dsn)
    email = f"backup_drill_{uuid4().hex[:8]}@finintel.vn"
    app_store.create_user(
        user_id=uuid4(),
        email=email,
        email_sha256=sha256_hex(email),
        display_name="Backup Drill Verifier",
        password_hash=hash_password("BackupDrill!2026"),
        role=UserRole.USER,
        consents=[],
    )

    data_root = tmp_path / "backup_seed"
    state = StateStore(data_root=data_root)
    state.initialize()
    run_id = f"run-backup-{uuid4().hex[:8]}"
    snapshot_id = f"snap_backup_{uuid4().hex[:8]}"
    facts, issuers = archived_financials(("FPT",))
    analytics = build_analytics_tables(facts, issuers, as_of=AS_OF)
    state.start_run(run_id, "CLI_MANUAL", {"source": "fhsc"}, None)
    lake = DuckLakeStore(data_path=data_root / "lakehouse" / "data", state_store=state)
    lake.publish_snapshot(
        snapshot_id,
        {**analytics, "issuers.parquet": issuers, "financial_facts.parquet": facts},
        run_id=run_id,
    )
    state.finish_run(run_id, "SUCCEEDED", snapshot_id)
    return snapshot_id


def test_phase6_backup_script_3db_dry_run_and_dsn_resolution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T6.1: backup_to_r2 covers all 3 PG databases cleanly with zero SQLite refs or secret leaks."""
    monkeypatch.setenv("FININTEL_S3_ACCESS_KEY_ID", "SECRET_ACCESS_MUST_NOT_LEAK")
    monkeypatch.setenv("FININTEL_S3_SECRET_ACCESS_KEY", "SECRET_KEY_MUST_NOT_LEAK")

    rc = backup_main(
        [
            "--dry-run",
            "--data-root",
            str(tmp_path),
            "--bucket",
            "finintel-r2-test",
            "--endpoint-url",
            "https://acct123.r2.cloudflarestorage.com",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "SECRET_ACCESS_MUST_NOT_LEAK" not in out
    assert "SECRET_KEY_MUST_NOT_LEAK" not in out
    payload = json.loads(out)
    assert payload["databases"] == list(DEFAULT_BACKUP_DATABASES)

    dsns = resolve_database_dsns()
    assert set(dsns.keys()) == {"ducklake_catalog", "dagster_state", "finintel_app"}


def test_phase6_verify_backup_restore_rejects_corrupted_checksum(
    tmp_path: Path,
) -> None:
    """T6.1: verify_backup_checksums fails closed if any dump file fails SHA-256 verification."""
    manifest_files: list[dict[str, Any]] = []
    for db_name in DEFAULT_BACKUP_DATABASES:
        filename = f"{db_name}.dump"
        (tmp_path / filename).write_bytes(b"PGDMP-test-payload-" + db_name.encode())
        manifest_files.append(
            {"database": db_name, "filename": filename, "sha256": "0" * 64}
        )
    (tmp_path / "finintel_backup.json").write_text(
        json.dumps({"files": manifest_files}), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="SHA-256 checksum mismatch"):
        verify_backup_checksums(tmp_path)


def test_phase6_live_3db_backup_and_restore_drill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T6.1: Run live 3-DB dump & verify_backup_restore drill against Docker PostgreSQL."""
    backup_dir = tmp_path / "pg_backup"
    monkeypatch.setenv(
        "FININTEL_APP_PG_DSN",
        os.environ["FININTEL_TEST_APP_PG_DSN"]
        if "FININTEL_TEST_APP_PG_DSN" in os.environ
        else os.environ["FININTEL_APP_PG_DSN"],
    )
    app_dsn = os.environ["FININTEL_APP_PG_DSN"]
    ducklake_dsn = os.environ["FININTEL_DUCKLAKE_PG_DSN"]
    dagster_dsn = (
        app_dsn.rsplit("/", 1)[0]
        + "/"
        + os.environ.get("FININTEL_DAGSTER_PG_DB", "dagster_state_test")
    )
    monkeypatch.setenv("FININTEL_DAGSTER_PG_DSN", dagster_dsn)

    expected_snapshot_id = _seed_live_test_databases(tmp_path)

    if shutil.which("pg_dump") and shutil.which("pg_restore"):
        assert backup_main(["--local-only", "--output-dir", str(backup_dir)]) == 0
        checksums = verify_backup_checksums(backup_dir)
        assert set(checksums.keys()) == set(DEFAULT_BACKUP_DATABASES)

        report = verify_restore_drill(backup_dir, require_active_snapshot=True)
    else:
        # Windows hosts without local pg_dump/pg_restore run the exact Python backup & verifier scripts inside finintel-api.
        container_out = f"/tmp/t61_drill_{uuid4().hex[:8]}"
        shell_cmd = (
            f"set -eu && rm -rf {container_out} && "
            f"uv run --no-sync python scripts/backup_to_r2.py --local-only --output-dir {container_out} >/dev/null && "
            f"uv run --no-sync python scripts/verify_backup_restore.py --backup-dir {container_out} --require-active-snapshot && "
            f"rm -rf {container_out}"
        )
        proc = subprocess.run(
            [
                "docker",
                "compose",
                "exec",
                "-T",
                "-e",
                f"FININTEL_APP_PG_DSN={_container_pg_dsn(app_dsn)}",
                "-e",
                f"FININTEL_DUCKLAKE_PG_DSN={_container_pg_dsn(ducklake_dsn)}",
                "-e",
                f"FININTEL_DAGSTER_PG_DSN={_container_pg_dsn(dagster_dsn)}",
                "api",
                "sh",
                "-c",
                shell_cmd,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, (
            f"Container 3-DB backup/restore failed: {proc.stderr}\n{proc.stdout}"
        )
        report = json.loads(proc.stdout)

    assert report["status"] == "VERIFIED"
    assert report["checksums_verified"] is True
    databases = report["databases"]
    assert isinstance(databases, dict)
    app_info = databases["finintel_app"]
    lake_info = databases["ducklake_catalog"]
    assert app_info["row_counts"]["public.users"] == 1
    assert app_info["active_snapshot"]["snapshot_id"] == expected_snapshot_id
    assert lake_info["active_snapshot"]["snapshot_id"] == expected_snapshot_id
    assert lake_info["public_table_count"] > 0
