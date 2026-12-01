"""PostgreSQL persistence for pipeline runs, steps, filing manifest, pacing, and locks.

Verified Sources:
    - PostgreSQL Official Documentation — Advisory Locks:
      https://www.postgresql.org/docs/16/explicit-locking.html#ADVISORY-LOCKS
    - PostgreSQL Official Documentation — Explicit Row-Level Locking (``SELECT ... FOR UPDATE``):
      https://www.postgresql.org/docs/16/sql-select.html#SQL-FOR-UPDATE-SHARE
    - Psycopg 3 Official Documentation — Connections, Row Factories, and Exception Handling:
      https://www.psycopg.org/psycopg3/docs/basic/usage.html
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from finintel.exceptions import ContractViolationError
from finintel.pipeline._pg_pool import (
    DEFAULT_PG_CONNECT_TIMEOUT,
    DEFAULT_STATE_DSN_ENV,
    DEFAULT_STATE_SCHEMA,
    PipelineLockTimeoutError,
    _get_pool,
    _import_psycopg,
    _import_psycopg_rows,
    _resolve_data_root,
    _resolve_state_pg_dsn,
    _thread_lock_depths,
    close_all_pools,
    reserve_host_pacing_slot,
)
from finintel.pipeline._state_ddl import (
    PIPELINE_STATE_TABLES,
    advisory_lock_key,
    build_pipeline_state_ddl,
    validate_schema_name,
)
from finintel.pipeline._state_queries import _PostgresStateQueriesMixin

FHSC_CONNECTOR_VERSION = "0.1.2"
FHSC_KEY_LIFETIME = timedelta(days=30)

__all__ = [
    "DEFAULT_STATE_DSN_ENV",
    "DEFAULT_STATE_SCHEMA",
    "FHSC_CONNECTOR_VERSION",
    "FHSC_KEY_LIFETIME",
    "PipelineLockTimeoutError",
    "PostgresStateStore",
    "StateStore",
    "acquire_host_pacing_slot",
    "close_all_pools",
    "key_fingerprint",
]


def key_fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[-8:]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def acquire_host_pacing_slot(
    store_or_dsn: PostgresStateStore | str,
    host: str,
    *,
    min_interval_seconds: float,
    jitter_seconds: float = 0.0,
    sleeper: Callable[[float], None] | None = None,
    now_fn: Callable[[], float] | None = None,
    schema: str = DEFAULT_STATE_SCHEMA,
) -> float:
    """Reserve the next polite request slot for ``host`` atomically via PostgreSQL."""
    store = (
        store_or_dsn
        if isinstance(store_or_dsn, PostgresStateStore)
        else PostgresStateStore(dsn=store_or_dsn, schema=schema)
    )
    return reserve_host_pacing_slot(
        store,
        host,
        min_interval_seconds=min_interval_seconds,
        jitter_seconds=jitter_seconds,
        sleeper=sleeper,
        now_fn=now_fn,
    )


class PostgresStateStore(_PostgresStateQueriesMixin):
    """PostgreSQL-backed persistence store for pipeline state, manifest, and locks."""

    def __init__(
        self,
        dsn: str | None = None,
        *,
        data_root: Path | None = None,
        schema: str = DEFAULT_STATE_SCHEMA,
        dsn_env: str = DEFAULT_STATE_DSN_ENV,
        pool_size: int = 8,
    ) -> None:
        self._dsn = _resolve_state_pg_dsn(dsn, dsn_env=dsn_env)
        self._dsn_digest = hashlib.sha256(self._dsn.encode("utf-8")).hexdigest()[:12]
        self.schema = validate_schema_name(schema)
        self.dsn_env = dsn_env
        self.data_root = _resolve_data_root(data_root)
        self.metadata_dir = (self.data_root / "metadata").resolve()
        self._pool_size = max(1, int(pool_size))

    def __repr__(self) -> str:
        return (
            f"PostgresStateStore(schema={self.schema!r}, "
            f"data_root={str(self.data_root)!r}, dsn_env={self.dsn_env!r})"
        )

    @property
    def dsn(self) -> str:
        return self._dsn

    @staticmethod
    def is_db_error(exc: BaseException) -> bool:
        """Return True when ``exc`` is a psycopg database exception."""
        psycopg_mod = _import_psycopg()
        return isinstance(exc, psycopg_mod.Error)

    @contextmanager
    def connection(self, *, dict_rows: bool = True) -> Iterator[Any]:
        """Borrow a pooled connection scoped to ``self.schema`` and commit/rollback."""
        pool = _get_pool(self._dsn, self.schema, max_size=self._pool_size)
        conn = pool.acquire()
        rows_mod = _import_psycopg_rows() if dict_rows else None
        prev_factory = getattr(conn, "row_factory", None)
        try:
            if dict_rows and rows_mod is not None:
                conn.row_factory = rows_mod.dict_row
            elif not dict_rows and rows_mod is not None:
                conn.row_factory = rows_mod.tuple_row
            yield conn
            conn.commit()
        except BaseException:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            try:
                if rows_mod is not None:
                    conn.row_factory = prev_factory
            except Exception:
                pass
            pool.release(conn)

    @contextmanager
    def advisory_lock(
        self,
        lock_name: str,
        *,
        timeout: float = 30.0,
        shared: bool = False,
    ) -> Iterator[None]:
        """Acquire a session-scoped PostgreSQL advisory lock across containers/processes."""
        if isinstance(timeout, bool) or not math.isfinite(timeout):
            raise ValueError("timeout must be a finite float.")
        lock_key = advisory_lock_key(self.schema, lock_name)
        depths = _thread_lock_depths()
        depth_key = (self._dsn_digest, self.schema, lock_key)
        entry = depths.get(depth_key)

        if entry is not None:
            excl_depth, shared_depth = entry
            if excl_depth > 0:
                entry[1 if shared else 0] += 1
                try:
                    yield
                finally:
                    entry[1 if shared else 0] -= 1
                    if entry[0] <= 0 and entry[1] <= 0:
                        depths.pop(depth_key, None)
                return
            if shared and shared_depth > 0:
                entry[1] += 1
                try:
                    yield
                finally:
                    entry[1] -= 1
                    if entry[0] <= 0 and entry[1] <= 0:
                        depths.pop(depth_key, None)
                return
            raise ContractViolationError(
                f"Cannot upgrade shared advisory lock {lock_name!r} to exclusive on the same thread."
            )

        psycopg_mod = _import_psycopg()
        lock_conn = psycopg_mod.connect(
            self._dsn, autocommit=True, connect_timeout=DEFAULT_PG_CONNECT_TIMEOUT
        )
        acquired = False
        try:
            if timeout < 0:
                fn = "pg_advisory_lock_shared" if shared else "pg_advisory_lock"
                lock_conn.execute(f"SELECT {fn}(%s)", (lock_key,))
                acquired = True
            else:
                try_fn = (
                    "pg_try_advisory_lock_shared" if shared else "pg_try_advisory_lock"
                )
                deadline = time.monotonic() + float(timeout)
                while True:
                    row = lock_conn.execute(
                        f"SELECT {try_fn}(%s)", (lock_key,)
                    ).fetchone()
                    if row is not None and bool(row[0]):
                        acquired = True
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0.0:
                        raise PipelineLockTimeoutError(
                            f"Timed out waiting for PostgreSQL advisory lock {lock_name!r}."
                        )
                    time.sleep(min(0.05, max(0.005, remaining)))

            depths[depth_key] = [0 if shared else 1, 1 if shared else 0]
            try:
                yield
            finally:
                depths.pop(depth_key, None)
        finally:
            if acquired:
                unlock_fn = (
                    "pg_advisory_unlock_shared" if shared else "pg_advisory_unlock"
                )
                try:
                    lock_conn.execute(f"SELECT {unlock_fn}(%s)", (lock_key,))
                except Exception:
                    pass
            try:
                lock_conn.close()
            except Exception:
                pass

    def table_exists(self, table_name: str) -> bool:
        """Return True if ``table_name`` exists in ``self.schema``."""
        with self.connection(dict_rows=False) as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = %s AND table_name = %s
                LIMIT 1
                """,
                (self.schema, table_name),
            ).fetchone()
        return row is not None

    def initialize(self) -> None:
        """Create schema, tables, indexes, and triggers idempotently in PostgreSQL."""
        if self.table_exists("filing_manifest_watermark") and self.table_exists(
            "filings_manifest"
        ):
            return
        with self.advisory_lock("schema_init", timeout=30.0):
            if self.table_exists("filing_manifest_watermark") and self.table_exists(
                "filings_manifest"
            ):
                return
            with self.connection(dict_rows=False) as conn:
                with conn.cursor() as cur:
                    for statement in build_pipeline_state_ddl(self.schema):
                        cur.execute(statement)

    def truncate_all(self) -> None:
        """Truncate all ``pipeline_state`` tables for isolated test resets."""
        if not self.table_exists("pipeline_runs"):
            return
        with self.connection(dict_rows=False) as conn:
            with conn.cursor() as cur:
                existing = {
                    str(r[0])
                    for r in cur.execute(
                        "SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
                        (self.schema,),
                    ).fetchall()
                }
                targets = [t for t in PIPELINE_STATE_TABLES if t in existing]
                if targets:
                    joined = ", ".join(f'"{self.schema}"."{t}"' for t in targets)
                    cur.execute(f"TRUNCATE TABLE {joined} RESTART IDENTITY CASCADE")
                if "filing_manifest_watermark" in existing:
                    cur.execute(
                        f'INSERT INTO "{self.schema}".filing_manifest_watermark (singleton, revision) '
                        "VALUES (1, 0) ON CONFLICT (singleton) DO UPDATE SET revision = 0"
                    )

    def recover_interrupted_runs(self) -> dict[str, int]:
        """Close abandoned RUNNING records while holding the pipeline advisory lock."""
        now = _now()
        with self.connection(dict_rows=False) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE pipeline_steps
                    SET status = 'FAILED',
                        finished_at = %s,
                        error_type = 'InterruptedRun',
                        error_message = 'The pipeline process stopped before recording an outcome.'
                    WHERE status = 'RUNNING'
                    """,
                    (now,),
                )
                steps_recovered = int(cur.rowcount if cur.rowcount >= 0 else 0)
                cur.execute(
                    """
                    UPDATE pipeline_runs
                    SET status = 'FAILED', finished_at = %s
                    WHERE status = 'RUNNING'
                    """,
                    (now,),
                )
                runs_recovered = int(cur.rowcount if cur.rowcount >= 0 else 0)
        return {
            "runs_recovered": runs_recovered,
            "steps_recovered": steps_recovered,
        }

    def start_run(
        self,
        run_id: str,
        trigger_mode: str,
        arguments: Mapping[str, object],
        git_commit_sha: str | None,
    ) -> None:
        with self.connection(dict_rows=False) as conn:
            conn.execute(
                """
                INSERT INTO pipeline_runs
                (run_id, started_at, status, trigger_mode, cli_args_json, git_commit_sha)
                VALUES (%s, %s, 'RUNNING', %s, %s, %s)
                """,
                (
                    run_id,
                    _now(),
                    trigger_mode,
                    json.dumps(dict(arguments)),
                    git_commit_sha,
                ),
            )

    def finish_run(
        self, run_id: str, status: str, snapshot_id: str | None = None
    ) -> None:
        if status not in {"SUCCEEDED", "PARTIAL_SUCCESS"}:
            snapshot_id = None
        now = _now()
        with self.connection(dict_rows=True) as conn:
            conn.execute(
                "UPDATE pipeline_runs SET status = %s, finished_at = %s WHERE run_id = %s",
                (status, now, run_id),
            )
            if snapshot_id is not None:
                self._set_active_snapshot(conn, snapshot_id, run_id, now)

    def publish_snapshot(self, run_id: str, snapshot_id: str) -> None:
        """Atomically mark a completed run and its snapshot as active."""
        now = _now()
        with self.connection(dict_rows=True) as conn:
            row = conn.execute(
                "SELECT status FROM pipeline_runs WHERE run_id = %s FOR UPDATE",
                (run_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Unknown pipeline run: {run_id}")
            if row["status"] != "RUNNING":
                raise ValueError(
                    f"Pipeline run {run_id} is not publishable from status {row['status']}."
                )
            conn.execute(
                "UPDATE pipeline_runs SET status = 'SUCCEEDED', finished_at = %s WHERE run_id = %s",
                (now, run_id),
            )
            self._set_active_snapshot(conn, snapshot_id, run_id, now)

    @staticmethod
    def _set_active_snapshot(
        conn: Any, snapshot_id: str, run_id: str, published_at: str
    ) -> None:
        conn.execute(
            """
            UPDATE pipeline_runs
            SET published_snapshot_id = COALESCE(
                    published_snapshot_id,
                    (SELECT snapshot_id FROM active_snapshot WHERE singleton = 1)
                ),
                snapshot_publish_order = COALESCE(
                    snapshot_publish_order,
                    (SELECT COALESCE(MAX(snapshot_publish_order), 0) + 1 FROM pipeline_runs)
                )
            WHERE run_id = (SELECT run_id FROM active_snapshot WHERE singleton = 1)
              AND (published_snapshot_id IS NULL OR snapshot_publish_order IS NULL)
            """
        )
        previous = conn.execute(
            "SELECT published_snapshot_id FROM pipeline_runs WHERE run_id = %s",
            (run_id,),
        ).fetchone()
        if previous is not None and previous["published_snapshot_id"] == snapshot_id:
            conn.execute(
                """
                UPDATE active_snapshot SET published_at = %s
                WHERE singleton = 1 AND run_id = %s AND snapshot_id = %s
                """,
                (published_at, run_id, snapshot_id),
            )
            return
        conn.execute(
            """
            UPDATE pipeline_runs
            SET published_snapshot_id = %s,
                snapshot_publish_order = (
                    SELECT COALESCE(MAX(snapshot_publish_order), 0) + 1 FROM pipeline_runs
                )
            WHERE run_id = %s
            """,
            (snapshot_id, run_id),
        )
        conn.execute(
            """
            INSERT INTO active_snapshot (singleton, snapshot_id, run_id, published_at)
            VALUES (1, %s, %s, %s)
            ON CONFLICT (singleton) DO UPDATE SET
                snapshot_id = EXCLUDED.snapshot_id,
                run_id = EXCLUDED.run_id,
                published_at = EXCLUDED.published_at
            """,
            (snapshot_id, run_id, published_at),
        )

    def rollback_active_snapshot(
        self, snapshot_id: str, run_id: str, published_at: str | None = None
    ) -> None:
        """Atomically point ``active_snapshot`` back to a retained ``run_id``."""
        stamp = published_at if published_at is not None else _now()
        with self.connection(dict_rows=False) as conn:
            exists = conn.execute(
                "SELECT 1 FROM pipeline_runs WHERE run_id = %s",
                (run_id,),
            ).fetchone()
            if exists is None:
                raise ContractViolationError(
                    f"Target snapshot run_id {run_id!r} is missing from pipeline_runs."
                )
            conn.execute(
                """
                INSERT INTO active_snapshot (singleton, snapshot_id, run_id, published_at)
                VALUES (1, %s, %s, %s)
                ON CONFLICT (singleton) DO UPDATE SET
                    snapshot_id = EXCLUDED.snapshot_id,
                    run_id = EXCLUDED.run_id,
                    published_at = EXCLUDED.published_at
                """,
                (snapshot_id, run_id, stamp),
            )

    def published_snapshot_ids(self) -> list[str]:
        """Return promoted snapshot IDs, newest first."""
        with self.connection(dict_rows=False) as conn:
            rows = conn.execute(
                """
                SELECT COALESCE(a.snapshot_id, r.published_snapshot_id)
                FROM pipeline_runs AS r
                LEFT JOIN active_snapshot AS a ON a.run_id = r.run_id
                WHERE r.published_snapshot_id IS NOT NULL OR a.snapshot_id IS NOT NULL
                ORDER BY (a.run_id IS NOT NULL) DESC,
                         r.snapshot_publish_order DESC NULLS LAST,
                         r.finished_at DESC NULLS LAST,
                         r.seq_id DESC
                """
            ).fetchall()
        return list(dict.fromkeys(str(row[0]) for row in rows))

    def start_step(self, run_id: str, stage: str) -> int:
        with self.connection(dict_rows=False) as conn:
            row = conn.execute(
                """
                INSERT INTO pipeline_steps (run_id, stage_name, started_at, status)
                VALUES (%s, %s, %s, 'RUNNING')
                RETURNING step_id
                """,
                (run_id, stage, _now()),
            ).fetchone()
            assert row is not None
            return int(row[0])

    def record_attempt(self, step_id: int, attempt: int) -> None:
        with self.connection(dict_rows=False) as conn:
            conn.execute(
                "UPDATE pipeline_steps SET attempt_count = %s WHERE step_id = %s",
                (attempt, step_id),
            )

    def finish_step(
        self,
        step_id: int,
        status: str,
        *,
        issuer_id: str | None = None,
        filing_id: str | None = None,
        error_type: str | None = None,
        error_message: str | None = None,
    ) -> None:
        with self.connection(dict_rows=False) as conn:
            conn.execute(
                """
                UPDATE pipeline_steps
                SET status = %s,
                    finished_at = %s,
                    issuer_id = %s,
                    filing_id = %s,
                    error_type = %s,
                    error_message = %s
                WHERE step_id = %s
                """,
                (
                    status,
                    _now(),
                    issuer_id,
                    filing_id,
                    error_type,
                    error_message,
                    step_id,
                ),
            )

    def register_fhsc_key(self, key: str, provisioned_at: datetime) -> None:
        if not key.strip() or provisioned_at.utcoffset() is None:
            raise ValueError(
                "Provide a key and a timezone-aware provisioning timestamp."
            )
        provisioned_at = provisioned_at.astimezone(UTC)
        with self.connection(dict_rows=False) as conn:
            conn.execute(
                """
                INSERT INTO api_key_registry
                (provider_name, key_fingerprint, provisioned_at, expires_at, package_version)
                VALUES ('fhsc', %s, %s, %s, %s)
                ON CONFLICT (provider_name) DO UPDATE SET
                    key_fingerprint = EXCLUDED.key_fingerprint,
                    provisioned_at = EXCLUDED.provisioned_at,
                    expires_at = EXCLUDED.expires_at,
                    package_version = EXCLUDED.package_version
                """,
                (
                    key_fingerprint(key),
                    provisioned_at.isoformat(),
                    (provisioned_at + FHSC_KEY_LIFETIME).isoformat(),
                    f"vnstock-oapi=={FHSC_CONNECTOR_VERSION}",
                ),
            )

    def get_key(self, provider: str) -> dict[str, object] | None:
        if not self.table_exists("api_key_registry"):
            return None
        return self._one(
            "SELECT * FROM api_key_registry WHERE provider_name = %s", (provider,)
        )

    def get_run(self, run_id: str) -> dict[str, object] | None:
        return self._one("SELECT * FROM pipeline_runs WHERE run_id = %s", (run_id,))

    def completed_normalizations(self, source: str) -> list[tuple[str, bool]]:
        """List succeeded normalization steps for a source, newest first."""
        with self.connection(dict_rows=False) as conn:
            rows = conn.execute(
                """
                SELECT r.run_id,
                       (r.cli_args_json::jsonb ->> 'period') IS NULL
                       AND COALESCE(
                           jsonb_array_length(
                               CASE
                                   WHEN jsonb_typeof(r.cli_args_json::jsonb -> 'tickers') = 'array'
                                   THEN r.cli_args_json::jsonb -> 'tickers'
                                   ELSE '[]'::jsonb
                               END
                           ),
                           0
                       ) = 0
                FROM pipeline_runs AS r
                JOIN pipeline_steps AS s ON s.run_id = r.run_id
                WHERE s.stage_name = 'NORMALIZE'
                  AND s.status = 'SUCCEEDED'
                  AND (r.cli_args_json::jsonb ->> 'source') = %s
                ORDER BY s.step_id DESC
                """,
                (source,),
            ).fetchall()
        return [(str(row[0]), bool(row[1])) for row in rows]

    def list_completed_normalizations_all(self) -> list[tuple[str, bool]]:
        """List succeeded normalization runs across all sources, newest first."""
        if not self.table_exists("pipeline_runs"):
            return []
        with self.connection(dict_rows=False) as conn:
            rows = conn.execute(
                """
                SELECT r.run_id,
                       (r.cli_args_json::jsonb ->> 'period') IS NULL
                       AND COALESCE(
                           jsonb_array_length(
                               CASE
                                   WHEN jsonb_typeof(r.cli_args_json::jsonb -> 'tickers') = 'array'
                                   THEN r.cli_args_json::jsonb -> 'tickers'
                                   ELSE '[]'::jsonb
                               END
                           ),
                           0
                       ) = 0
                FROM pipeline_runs AS r
                JOIN pipeline_steps AS s ON s.run_id = r.run_id
                WHERE s.stage_name = 'NORMALIZE' AND s.status = 'SUCCEEDED'
                ORDER BY s.step_id DESC
                """
            ).fetchall()
        return [(str(row[0]), bool(row[1])) for row in rows]

    def list_steps(self, run_id: str) -> list[dict[str, object]]:
        with self.connection(dict_rows=True) as conn:
            return [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM pipeline_steps WHERE run_id = %s ORDER BY step_id",
                    (run_id,),
                ).fetchall()
            ]

    def filing_manifest_revision(self) -> int:
        """Return the transactionally recorded revision of material archive changes."""
        if not self.table_exists("filing_manifest_watermark"):
            return 0
        with self.connection(dict_rows=False) as conn:
            row = conn.execute(
                "SELECT revision FROM filing_manifest_watermark WHERE singleton = 1"
            ).fetchone()
        return int(row[0]) if row is not None else 0

    def active_snapshot(self) -> dict[str, object] | None:
        if not self.table_exists("active_snapshot"):
            return None
        return self._one("SELECT * FROM active_snapshot WHERE singleton = 1", ())

    def _one(
        self, query: str, parameters: tuple[object, ...]
    ) -> dict[str, object] | None:
        with self.connection(dict_rows=True) as conn:
            row = conn.execute(query, parameters).fetchone()
            return dict(row) if row is not None else None


StateStore = PostgresStateStore
