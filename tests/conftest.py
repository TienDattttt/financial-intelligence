"""Session-wide live Docker PostgreSQL & Valkey fixtures for FinIntel tests."""

from __future__ import annotations

import importlib
import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote_plus
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
import pytest

from finintel.pipeline.state_store import PostgresStateStore, close_all_pools
from finintel.storage.repository import clear_repository_caches

REPO_ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = REPO_ROOT / "config" / "migrations"


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register CI strictness options."""
    parser.addoption(
        "--fail-on-skip",
        action="store_true",
        default=False,
        help="Exit non-zero if any collected test in the session is skipped.",
    )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Enforce zero-skip policy when --fail-on-skip is enabled."""
    _ = exitstatus
    if not session.config.getoption("--fail-on-skip", default=False):
        return
    tr = session.config.pluginmanager.get_plugin("terminalreporter")
    skipped = len(tr.stats.get("skipped", [])) if tr is not None else 0
    if skipped > 0:
        session.exitstatus = 1
        print(
            f"\nERROR: --fail-on-skip enforced: {skipped} test(s) were skipped.",
            flush=True,
        )


def _load_dotenv_secrets() -> dict[str, str]:
    env_file = REPO_ROOT / ".env"
    parsed: dict[str, str] = {}
    if not env_file.is_file():
        return parsed
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        parsed[key.strip()] = value.strip().strip('"').strip("'")
    return parsed


def _pg_connection_params() -> tuple[str, str, str, str]:
    dotenv = _load_dotenv_secrets()
    user = (
        os.getenv("FININTEL_PG_USER", "").strip()
        or dotenv.get("FININTEL_PG_USER", "").strip()
        or "finintel"
    )
    password = (
        os.getenv("FININTEL_PG_PASSWORD", "").strip()
        or dotenv.get("FININTEL_PG_PASSWORD", "").strip()
    )
    host = os.getenv("FININTEL_TEST_PG_HOST", "").strip() or "127.0.0.1"
    port = os.getenv("FININTEL_PG_PORT", "").strip() or "5432"
    if not password:
        raise RuntimeError(
            "FININTEL_PG_PASSWORD is required (in env or .env) for live PostgreSQL tests."
        )
    return user, password, host, port


def _build_test_pg_dsn(db_name: str) -> str:
    user, password, host, port = _pg_connection_params()
    return f"postgresql://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{db_name}"


def _ensure_test_databases(app_dsn: str, ducklake_dsn: str, dagster_dsn: str) -> None:
    database_names: list[str] = []
    for dsn in (app_dsn, ducklake_dsn, dagster_dsn):
        name = conninfo_to_dict(dsn).get("dbname", "")
        if not isinstance(name, str) or not name.endswith("_test"):
            raise RuntimeError("Live fixtures require database names ending in _test.")
        database_names.append(name)
    if len(set(database_names)) != 3:
        raise RuntimeError(
            "Live fixtures require three distinct databases ending in _test."
        )
    admin_dsn = _build_test_pg_dsn("postgres")
    with psycopg.connect(admin_dsn, autocommit=True, connect_timeout=5) as admin_conn:
        for db_name in database_names:
            exists = admin_conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s",
                (db_name,),
            ).fetchone()
            if exists is None:
                admin_conn.execute(
                    sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name))
                )

    migration_files = sorted(
        [
            *MIGRATIONS_DIR.glob("app_v3_*.sql"),
            *MIGRATIONS_DIR.glob("app_v4_*.sql"),
            *MIGRATIONS_DIR.glob("pipeline_state_*.sql"),
        ]
    )
    with psycopg.connect(app_dsn, connect_timeout=5) as app_conn:
        app_conn.execute("DROP SCHEMA IF EXISTS pipeline_state CASCADE")
        with app_conn.cursor() as cur:
            for sql_file in migration_files:
                cur.execute(sql_file.read_text(encoding="utf-8"))
        app_conn.commit()

    for dsn in (ducklake_dsn, dagster_dsn):
        with psycopg.connect(dsn, connect_timeout=5) as db_conn:
            with db_conn.cursor() as cur:
                cur.execute(
                    "DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;"
                )
            db_conn.commit()


def _reset_test_databases(app_dsn: str, ducklake_dsn: str, dagster_dsn: str) -> None:
    clear_repository_caches()
    close_all_pools()
    store = PostgresStateStore(dsn=app_dsn)
    with store.connection() as conn:
        conn.execute("DROP SCHEMA IF EXISTS pipeline_state CASCADE")
    store.initialize()

    with psycopg.connect(app_dsn, connect_timeout=5) as app_conn:
        with app_conn.cursor() as cur:
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_type = 'BASE TABLE'
                """
            )
            pub_tables = [str(row[0]) for row in cur.fetchall()]
            if pub_tables:
                joined = ", ".join(f'public."{tbl}"' for tbl in pub_tables)
                cur.execute(f"TRUNCATE TABLE {joined} RESTART IDENTITY CASCADE")
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'langgraph_checkpoints'
                  AND table_type = 'BASE TABLE'
                  AND table_name != 'checkpoint_migrations'
                """
            )
            ckpt_tables = [str(row[0]) for row in cur.fetchall()]
            if ckpt_tables:
                joined_ckpt = ", ".join(
                    f'langgraph_checkpoints."{tbl}"' for tbl in ckpt_tables
                )
                cur.execute(f"TRUNCATE TABLE {joined_ckpt} RESTART IDENTITY CASCADE")
        app_conn.commit()

    for dsn in (ducklake_dsn,):
        with psycopg.connect(dsn, connect_timeout=5) as dl_conn:
            with dl_conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                    """
                )
                count_row = cur.fetchone()
                if count_row is not None and int(count_row[0]) > 0:
                    cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
            dl_conn.commit()

    with psycopg.connect(dagster_dsn, connect_timeout=5) as dg_conn:
        with dg_conn.cursor() as cur:
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_type = 'BASE TABLE'
                  AND table_name != 'alembic_version'
                """
            )
            dg_tables = [str(row[0]) for row in cur.fetchall()]
            if dg_tables:
                joined = ", ".join(f'public."{tbl}"' for tbl in dg_tables)
                cur.execute(f"TRUNCATE TABLE {joined} RESTART IDENTITY CASCADE")
        dg_conn.commit()


@pytest.fixture(scope="session", autouse=True)
def _live_postgres_valkey_session() -> Iterator[tuple[str, str, str]]:
    """Provision live Docker PostgreSQL test DBs and export test DSNs for the session."""
    user, password, host, port = _pg_connection_params()
    app_dsn = os.getenv("FININTEL_TEST_APP_PG_DSN", "").strip() or _build_test_pg_dsn(
        "finintel_app_test"
    )
    ducklake_dsn = os.getenv(
        "FININTEL_TEST_DUCKLAKE_PG_DSN", ""
    ).strip() or _build_test_pg_dsn("ducklake_catalog_test")
    dagster_dsn = os.getenv(
        "FININTEL_TEST_DAGSTER_PG_DSN", ""
    ).strip() or _build_test_pg_dsn("dagster_state_test")
    _ensure_test_databases(app_dsn, ducklake_dsn, dagster_dsn)

    os.environ["FININTEL_APP_PG_DSN"] = app_dsn
    os.environ["FININTEL_STATE_PG_DSN"] = app_dsn
    os.environ["FININTEL_DUCKLAKE_PG_DSN"] = ducklake_dsn
    os.environ["FININTEL_PG_USER"] = user
    os.environ["FININTEL_PG_PASSWORD"] = password
    os.environ["FININTEL_PG_HOST"] = host
    os.environ["FININTEL_PG_PORT"] = port
    dagster_db = conninfo_to_dict(dagster_dsn)["dbname"]
    assert isinstance(dagster_db, str)
    os.environ["FININTEL_DAGSTER_PG_DB"] = dagster_db
    os.environ.setdefault("FININTEL_VALKEY_URL", "redis://127.0.0.1:6379/15")

    yield app_dsn, ducklake_dsn, dagster_dsn

    close_all_pools()


@pytest.fixture(autouse=True)
def _clean_pg_state_between_tests(
    _live_postgres_valkey_session: tuple[str, str, str],
) -> Iterator[None]:
    """Reset PostgreSQL test tables and Valkey test DB 15 before each test."""
    app_dsn, ducklake_dsn, dagster_dsn = _live_postgres_valkey_session
    _reset_test_databases(app_dsn, ducklake_dsn, dagster_dsn)
    valkey_url = os.getenv("FININTEL_VALKEY_URL", "").strip()
    if valkey_url.endswith("/15"):
        try:
            redis_mod = importlib.import_module("redis")
            redis_mod.Redis.from_url(
                valkey_url,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            ).flushdb()
        except Exception:
            pass
    yield


@pytest.fixture
def secondary_pg_deployment() -> Iterator[tuple[str, str]]:
    """A second real deployment: distinct PostgreSQL state and DuckLake databases."""
    suffix = uuid4().hex
    names = (
        f"finintel_secondary_app_{suffix}_test",
        f"finintel_secondary_lake_{suffix}_test",
    )
    admin_dsn = _build_test_pg_dsn("postgres")
    lake_env = f"FININTEL_SECONDARY_LAKE_{suffix.upper()}_DSN"
    created: list[str] = []
    try:
        with psycopg.connect(admin_dsn, autocommit=True) as conn:
            for name in names:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
                created.append(name)
        os.environ[lake_env] = _build_test_pg_dsn(names[1])
        yield _build_test_pg_dsn(names[0]), lake_env
    finally:
        clear_repository_caches()
        close_all_pools()
        os.environ.pop(lake_env, None)
        with psycopg.connect(admin_dsn, autocommit=True) as conn:
            for name in reversed(created):
                assert name.startswith("finintel_secondary_") and name.endswith("_test")
                conn.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                        sql.Identifier(name)
                    )
                )
