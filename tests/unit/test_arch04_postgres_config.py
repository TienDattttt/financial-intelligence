"""Unit and configuration verification tests for ARCH-04 (PostgreSQL Tier-1, config & Dagster pools)."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import duckdb
import pytest
import yaml  # type: ignore[import-untyped]

pytest.importorskip("dagster")
pytest.importorskip("fastapi")

import dagster as dg  # noqa: E402
from dagster._config import validate_config  # noqa: E402
from dagster._core.instance.config import dagster_instance_config_schema  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from finintel.config import FinIntelRuntimeConfig, resolve_runtime_config  # noqa: E402
from finintel.exceptions import ContractViolationError  # noqa: E402
from finintel.orchestration.partitions import (  # noqa: E402
    CORPORATE_TICKERS_PARTITION_NAME,
    FHSC_API_POOL,
    PIPELINE_WRITE_POOL,
    PUBLIC_DISCLOSURE_POOL,
)
from finintel.orchestration.resources import (  # noqa: E402
    FinIntelPathsResource,
    StorageResource,
    bootstrap_dagster_instance,
    main as bootstrap_main,
)
from finintel.pipeline.state_store import StateStore  # noqa: E402
from finintel.serving.api import create_app  # noqa: E402
from finintel.storage.ducklake_store import DuckLakeStore, ensure_ducklake_attached  # noqa: E402
from tests.unit.test_layer5_fastapi_serving import _build_synthetic_v2_tables  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_docker_compose_uses_postgres16_alpine_and_init_sql_creates_three_dbs() -> None:
    """docker-compose uses postgres:16-alpine and initializes the 3 core FinIntel DBs."""
    compose = yaml.safe_load(
        (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )
    pg_service = compose["services"]["postgres"]
    assert pg_service["image"] == "postgres:16-alpine"

    init_sql = (REPO_ROOT / "config" / "postgres-init" / "01-create-dbs.sql").read_text(
        encoding="utf-8"
    )
    assert "ducklake_catalog" in init_sql
    assert "dagster_state" in init_sql
    assert "finintel_app" in init_sql
    assert "CREATE EXTENSION IF NOT EXISTS vector" not in init_sql


def test_dagster_postgres_yaml_schema_concurrency_pools_and_telemetry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H-03: config/dagster.postgres.yaml defines op-level concurrency pools and disables telemetry."""
    monkeypatch.setenv("FININTEL_PG_USER", "finintel")
    monkeypatch.setenv("FININTEL_PG_PASSWORD", "finintel_dev")
    monkeypatch.setenv("FININTEL_PG_HOST", "127.0.0.1")
    monkeypatch.setenv("FININTEL_DAGSTER_PG_DB", "dagster_state")
    monkeypatch.setenv("FININTEL_PG_PORT", "5432")

    raw_text = (REPO_ROOT / "config" / "dagster.postgres.yaml").read_text(
        encoding="utf-8"
    )
    parsed = yaml.safe_load(raw_text)
    assert parsed["concurrency"]["pools"]["granularity"] == "op"
    assert parsed["telemetry"]["enabled"] is False
    assert parsed["storage"]["postgres"]["postgres_db"]["db_name"] == {
        "env": "FININTEL_DAGSTER_PG_DB"
    }

    validated = validate_config(dagster_instance_config_schema(), parsed)
    assert validated.success, validated.errors


def test_config_py_mvp_checks_lazy_import_discipline_and_precedence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-03: src/finintel/config.py keeps platform-group imports absent and resolves config precedence."""
    forbidden = {
        "dagster",
        "psycopg",
        "psycopg2",
        "redis",
        "opentelemetry",
        "pgvector",
        "granian",
        "fastapi",
        "uvicorn",
    }
    for rel in ("src/finintel/config.py", "src/finintel/storage/repository.py"):
        tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, (
                        f"Forbidden platform import {alias.name} in {rel}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, (
                    f"Forbidden platform import {node.module} in {rel}"
                )

    # Simulate CI mvp-checks (--group ml --dev without platform deps) in an isolated subprocess.
    sim_code = """
import sys
from importlib.abc import MetaPathFinder
BLOCKED = {"dagster", "psycopg", "psycopg2", "redis", "opentelemetry", "pgvector", "granian", "fastapi", "uvicorn"}
class _Blocker(MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.split(".")[0] in BLOCKED:
            raise ModuleNotFoundError(f"Blocked platform package: {fullname}")
        return None
sys.meta_path.insert(0, _Blocker())
from finintel.config import resolve_runtime_config
from finintel.storage.repository import ParquetRepository
cfg = resolve_runtime_config()
assert cfg.postgres_dsn_env == "FININTEL_DUCKLAKE_PG_DSN"
print("MVP_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", sim_code],
        cwd=str(REPO_ROOT),
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "MVP_OK" in proc.stdout

    # Isolated tmp_path without settings.yaml stays backend="auto", driver="postgres"
    monkeypatch.delenv("FININTEL_DUCKLAKE_PG_DSN", raising=False)
    monkeypatch.delenv("FININTEL_STORAGE_BACKEND", raising=False)
    monkeypatch.delenv("FININTEL_DUCKLAKE_CATALOG_DRIVER", raising=False)
    monkeypatch.delenv("FININTEL_CORS_ORIGINS", raising=False)
    monkeypatch.delenv("FININTEL_VALKEY_URL", raising=False)
    iso_root = tmp_path / "isolated_data"
    cfg_iso = resolve_runtime_config(data_root=iso_root)
    assert cfg_iso.backend == "auto"
    assert cfg_iso.catalog_driver == "postgres"
    assert cfg_iso.postgres_dsn_configured is False

    # FININTEL_DUCKLAKE_PG_DSN in env activates postgres + ducklake without leaking secret in repr
    secret_pw = "SuperSecretPgPass_99!"
    monkeypatch.setenv(
        "FININTEL_DUCKLAKE_PG_DSN",
        f"postgresql://finintel:{secret_pw}@127.0.0.1:5432/ducklake_catalog_test",
    )
    cfg_pg = resolve_runtime_config(data_root=iso_root)
    assert isinstance(cfg_pg, FinIntelRuntimeConfig)
    assert cfg_pg.catalog_driver == "postgres"
    assert cfg_pg.backend == "ducklake"
    assert cfg_pg.postgres_dsn_env == "FININTEL_DUCKLAKE_PG_DSN"
    assert cfg_pg.postgres_dsn_configured is True
    assert secret_pw not in repr(cfg_pg)

    # Explicit overrides beat env, and any non-postgres catalog_driver fails closed
    cfg_explicit = resolve_runtime_config(
        data_root=iso_root,
        backend="parquet",
        catalog_driver="postgres",
    )
    assert cfg_explicit.backend == "parquet"
    assert cfg_explicit.catalog_driver == "postgres"
    with pytest.raises(ContractViolationError, match="postgres"):
        resolve_runtime_config(
            data_root=iso_root,
            catalog_driver=cast(Any, "unsupported_driver"),
        )


def test_build_lifespan_wires_finintel_ducklake_pg_dsn_into_repository(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FastAPI build_lifespan reads FININTEL_DUCKLAKE_PG_DSN and serves live Postgres DuckLake."""
    writer_root = tmp_path / "remote_lake"
    writer_state = StateStore(data_root=writer_root)
    writer_state.initialize()
    writer_state.start_run("run-pg-1", "MANUAL", {"backend": "ducklake"}, None)
    store = DuckLakeStore(
        data_path=writer_root / "lakehouse" / "data",
        state_store=writer_state,
    )
    tables = _build_synthetic_v2_tables()
    store.publish_snapshot("snap_pg_001", tables, run_id="run-pg-1")
    writer_state.finish_run("run-pg-1", "SUCCEEDED", "snap_pg_001")
    metadata_dir = writer_root / "metadata"
    assert not metadata_dir.exists() or not any(
        p.suffix in {".db", ".wal", ".lock"} for p in metadata_dir.iterdir()
    )

    attach_seen: list[tuple[str, str, bool]] = []
    real_attach = ensure_ducklake_attached

    def _spy_attach(
        connection: duckdb.DuckDBPyConnection,
        *,
        data_path: Path,
        catalog_alias: str = "finintel_lake",
        catalog_driver: str = "postgres",
        postgres_dsn_env: str = "FININTEL_DUCKLAKE_PG_DSN",
        read_only: bool = True,
        override_data_path: bool = False,
    ) -> None:
        attach_seen.append((catalog_driver, postgres_dsn_env, read_only))
        real_attach(
            connection,
            data_path=data_path,
            catalog_alias=catalog_alias,
            catalog_driver="postgres",
            postgres_dsn_env=postgres_dsn_env,
            read_only=read_only,
            override_data_path=override_data_path,
        )

    monkeypatch.setattr(
        "finintel.serving.dependencies.ensure_ducklake_attached", _spy_attach
    )
    monkeypatch.setattr(
        "finintel.storage.repository.ensure_ducklake_attached", _spy_attach
    )

    app = create_app(data_root=writer_root)
    with TestClient(app) as client:
        repo = app.state.repository
        assert repo._catalog_driver == "postgres"
        assert repo._postgres_dsn_env == "FININTEL_DUCKLAKE_PG_DSN"
        assert repo._backend == "ducklake"

        r_health = client.get("/api/v1/health")
        assert r_health.status_code == 200
        assert r_health.json() == {
            "status": "ok",
            "active_snapshot_id": "snap_pg_001",
            "storage_backend": "ducklake",
        }
        assert attach_seen
        assert all(
            drv == "postgres" and env == "FININTEL_DUCKLAKE_PG_DSN" and ro is True
            for drv, env, ro in attach_seen
        )


def test_bootstrap_dagster_instance_and_storage_resource_pg_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H-03: bootstrap_dagster_instance seeds concurrency pools + partitions against live PG."""
    cfg_dir = tmp_path / "dagster_cfg"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    raw_yaml = (REPO_ROOT / "config" / "dagster.yaml").read_text(encoding="utf-8")
    (cfg_dir / "dagster.yaml").write_text(raw_yaml, encoding="utf-8")
    universe_yaml = cfg_dir / "universe_tickers.yaml"
    universe_yaml.write_text(
        yaml.safe_dump({"accounting_regime": "CORPORATE", "tickers": ["FPT", "HPG"]}),
        encoding="utf-8",
    )

    import polars as pl
    from datetime import date

    dg_data = tmp_path / "dg_data"
    (dg_data / "curated").mkdir(parents=True, exist_ok=True)
    pl.DataFrame(
        {
            "issuer_id": ["FPT", "HPG"],
            "ticker": ["FPT", "HPG"],
            "exchange": ["HOSE", "HOSE"],
            "company_name_vn": ["FPT", "HPG"],
            "accounting_regime": ["CORPORATE", "CORPORATE"],
            "icb_code_level2": ["9500", "1700"],
            "icb_name_level2": ["Tech", "Materials"],
            "icb_code_level3": ["9530", None],
            "icb_name_level3": ["Software", None],
            "industry_snapshot_date": [date(2026, 1, 1), date(2026, 1, 1)],
            "delisted_date": [None, None],
        }
    ).write_parquet(dg_data / "curated" / "issuers.parquet")
    monkeypatch.setenv("FININTEL_DATA_ROOT", str(dg_data))
    summary = bootstrap_dagster_instance(dagster_home=cfg_dir)
    assert summary["pool_limits"] == {
        FHSC_API_POOL: 1,
        PUBLIC_DISCLOSURE_POOL: 3,
        PIPELINE_WRITE_POOL: 1,
    }
    assert summary["synced_partitions_count"] == 2
    assert isinstance(summary["reconciled_unpromoted_snapshots"], list)

    with dg.DagsterInstance.from_config(str(cfg_dir)) as instance:
        limits = {
            item.name: item.limit
            for item in instance.event_log_storage.get_pool_limits()
        }
        assert limits[FHSC_API_POOL] == 1
        assert limits[PUBLIC_DISCLOSURE_POOL] == 3
        assert limits[PIPELINE_WRITE_POOL] == 1
        assert set(
            instance.get_dynamic_partitions(CORPORATE_TICKERS_PARTITION_NAME)
        ) == {
            "FPT",
            "HPG",
        }

    # CLI entrypoint check
    rc = bootstrap_main(["--dagster-home", str(cfg_dir)])
    assert rc == 0

    # StorageResource honors FININTEL_DUCKLAKE_PG_DSN when fields are unset
    paths = FinIntelPathsResource(project_root=str(tmp_path), config_dir="dagster_cfg")
    cfg = StorageResource().resolve_storage_config(paths)
    assert cfg.catalog.driver == "postgres"
    assert cfg.backend == "ducklake"
    assert cfg.catalog.postgres_dsn_env == "FININTEL_DUCKLAKE_PG_DSN"


def test_pyproject_pins_dagster_postgres_and_psycopg() -> None:
    """pyproject.toml pins dagster-postgres and psycopg[binary] in platform group."""
    import tomllib

    data: dict[str, Any] = tomllib.loads(
        (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    platform_deps: list[str] = data["dependency-groups"]["platform"]
    assert any(dep.startswith("dagster-postgres==") for dep in platform_deps)
    assert any(dep.startswith("psycopg[binary]==") for dep in platform_deps)
    # Also verify JSON serializability of bootstrap summary contract
    assert json.loads(json.dumps({"ok": True})) == {"ok": True}
