"""Live Docker PostgreSQL & Valkey fixtures for standalone Python SDK integration tests."""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from psycopg.conninfo import conninfo_to_dict

REPO_ROOT = Path(__file__).resolve().parents[3]
SDK_SRC = REPO_ROOT / "sdk" / "python" / "src"
MAIN_SRC = REPO_ROOT / "src"


def _bootstrap_repo_paths() -> Any:
    for candidate in (SDK_SRC, MAIN_SRC, REPO_ROOT):
        candidate_str = str(candidate)
        if candidate_str not in sys.path:
            sys.path.insert(0, candidate_str)
    return importlib.import_module("tests.conftest")


@pytest.fixture(scope="session", autouse=True)
def _sdk_live_postgres_valkey_session() -> Iterator[tuple[str, str, str]]:
    """Provision live Docker PG + Valkey when running sdk/python/tests directly."""
    root_conftest = _bootstrap_repo_paths()
    state_store_mod = importlib.import_module("finintel.pipeline.state_store")

    user, password, host, port = root_conftest._pg_connection_params()
    app_dsn = os.getenv(
        "FININTEL_TEST_APP_PG_DSN", ""
    ).strip() or root_conftest._build_test_pg_dsn("finintel_app_test")
    ducklake_dsn = os.getenv(
        "FININTEL_TEST_DUCKLAKE_PG_DSN", ""
    ).strip() or root_conftest._build_test_pg_dsn("ducklake_catalog_test")
    dagster_dsn = os.getenv(
        "FININTEL_TEST_DAGSTER_PG_DSN", ""
    ).strip() or root_conftest._build_test_pg_dsn("dagster_state_test")
    root_conftest._ensure_test_databases(app_dsn, ducklake_dsn, dagster_dsn)

    os.environ["FININTEL_APP_PG_DSN"] = app_dsn
    os.environ["FININTEL_STATE_PG_DSN"] = app_dsn
    os.environ["FININTEL_DUCKLAKE_PG_DSN"] = ducklake_dsn
    os.environ["FININTEL_PG_USER"] = user
    os.environ["FININTEL_PG_PASSWORD"] = password
    os.environ["FININTEL_PG_HOST"] = host
    os.environ["FININTEL_PG_PORT"] = port
    os.environ["FININTEL_DAGSTER_PG_DB"] = conninfo_to_dict(dagster_dsn)["dbname"]
    os.environ.setdefault("FININTEL_VALKEY_URL", "redis://127.0.0.1:6379/15")

    yield app_dsn, ducklake_dsn, dagster_dsn
    state_store_mod.close_all_pools()


@pytest.fixture(autouse=True)
def _sdk_clean_pg_state_between_tests(
    _sdk_live_postgres_valkey_session: tuple[str, str, str],
) -> Iterator[None]:
    """Reset PostgreSQL test tables before each SDK integration test."""
    root_conftest = _bootstrap_repo_paths()
    app_dsn, ducklake_dsn, dagster_dsn = _sdk_live_postgres_valkey_session
    root_conftest._reset_test_databases(app_dsn, ducklake_dsn, dagster_dsn)
    yield
