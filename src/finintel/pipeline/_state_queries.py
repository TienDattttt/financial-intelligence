"""Query mixin methods for ``PostgresStateStore`` (watermarks, cooldowns, manifests, GC)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from finintel.exceptions import ContractViolationError


def _now() -> str:
    return datetime.now(UTC).isoformat()


class _PostgresStateQueriesMixin:
    """Repository methods for watermarks, cooldowns, manifests, and curated GC."""

    if TYPE_CHECKING:

        def table_exists(self, table_name: str) -> bool: ...

        def initialize(self) -> None: ...

        def connection(
            self, *, dict_rows: bool = True
        ) -> AbstractContextManager[Any]: ...

        def _one(
            self, query: str, parameters: tuple[object, ...]
        ) -> dict[str, object] | None: ...

    def record_fhsc_watermark(
        self,
        ticker: str,
        statement_type: str,
        period_type: str,
        status: str,
        *,
        run_id: str | None = None,
    ) -> None:
        """Persist the latest full-history FHSC pagination status for early-stop gating."""
        self.initialize()
        now = _now()
        completed_at = now if status in {"COMPLETE", "WINDOW_COMPLETE"} else None
        with self.connection(dict_rows=False) as conn:
            conn.execute(
                """
                INSERT INTO fhsc_pagination_watermarks
                (ticker, statement_type, period_type, last_status, completed_at, last_run_id)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (ticker, statement_type, period_type) DO UPDATE SET
                    last_status = CASE
                        WHEN EXCLUDED.last_status = 'EARLY_STOPPED'
                             AND fhsc_pagination_watermarks.last_status = 'WINDOW_COMPLETE'
                        THEN 'WINDOW_COMPLETE'
                        ELSE EXCLUDED.last_status
                    END,
                    completed_at = CASE
                        WHEN EXCLUDED.last_status IN ('COMPLETE', 'WINDOW_COMPLETE') THEN EXCLUDED.completed_at
                        WHEN EXCLUDED.last_status = 'EARLY_STOPPED' THEN fhsc_pagination_watermarks.completed_at
                        ELSE NULL
                    END,
                    last_run_id = EXCLUDED.last_run_id
                """,
                (ticker, statement_type, period_type, status, completed_at, run_id),
            )

    def has_complete_fhsc_watermark(
        self,
        ticker: str,
        statement_type: str,
        period_type: str,
        *,
        include_window: bool = False,
    ) -> bool:
        """Return True only when full-history FHSC pagination completed cleanly."""
        if not self.table_exists("fhsc_pagination_watermarks"):
            return False
        row = self._one(
            """
            SELECT last_status, completed_at
            FROM fhsc_pagination_watermarks
            WHERE ticker = %s AND statement_type = %s AND period_type = %s
            """,
            (ticker, statement_type, period_type),
        )
        if row is None:
            return False
        return row.get("completed_at") is not None and (
            row.get("last_status") in {"COMPLETE", "EARLY_STOPPED"}
            or (include_window and row.get("last_status") == "WINDOW_COMPLETE")
        )

    @staticmethod
    def _normalize_utc(value: datetime) -> datetime:
        if value.utcoffset() is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @staticmethod
    def _validate_provider_key(provider_key: str) -> str:
        clean = provider_key.strip().lower()
        if not clean:
            raise ValueError("provider_key must be a non-empty string.")
        return clean

    def get_disclosure_cooldown(self, provider_key: str) -> dict[str, object] | None:
        """Return persisted cooldown state for ``provider_key``, or None if absent."""
        clean_key = self._validate_provider_key(provider_key)
        if not self.table_exists("disclosure_cooldowns"):
            return None
        return self._one(
            """
            SELECT provider_key, consecutive_failures, cooldown_until,
                   last_http_status, last_error_type, last_failure_at, updated_at
            FROM disclosure_cooldowns
            WHERE provider_key = %s
            """,
            (clean_key,),
        )

    def active_disclosure_cooldown_until(
        self, provider_key: str, *, now: datetime | None = None
    ) -> datetime | None:
        """Return active UTC cooldown expiry if still in the future, else None."""
        row = self.get_disclosure_cooldown(provider_key)
        if row is None:
            return None
        raw_until = row.get("cooldown_until")
        if not isinstance(raw_until, str) or not raw_until.strip():
            return None
        try:
            cooldown_dt = self._normalize_utc(datetime.fromisoformat(raw_until))
        except ValueError:
            return None
        check_now = self._normalize_utc(now) if now is not None else datetime.now(UTC)
        return cooldown_dt if cooldown_dt > check_now else None

    def record_disclosure_failure(
        self,
        provider_key: str,
        *,
        failure_threshold: int = 5,
        cooldown_seconds: float = 60.0,
        max_cooldown_seconds: float = 900.0,
        retry_after_seconds: float | None = None,
        http_status: int | None = None,
        error_type: str | None = None,
        force_cooldown: bool = False,
        now: datetime | None = None,
    ) -> dict[str, object]:
        """Increment failure count for ``provider_key`` and open cooldown when breached."""
        clean_key = self._validate_provider_key(provider_key)
        if type(failure_threshold) is not int or failure_threshold < 1:
            raise ValueError("failure_threshold must be an integer >= 1.")
        if cooldown_seconds < 0 or max_cooldown_seconds < 0:
            raise ValueError("Cooldown durations must be non-negative.")
        if retry_after_seconds is not None and retry_after_seconds < 0:
            raise ValueError("retry_after_seconds must be non-negative.")

        self.initialize()
        check_now = self._normalize_utc(now) if now is not None else datetime.now(UTC)
        now_iso = check_now.isoformat()

        with self.connection(dict_rows=True) as conn:
            existing = conn.execute(
                """
                SELECT consecutive_failures, cooldown_until
                FROM disclosure_cooldowns
                WHERE provider_key = %s
                FOR UPDATE
                """,
                (clean_key,),
            ).fetchone()
            prev_failures = (
                int(existing["consecutive_failures"]) if existing is not None else 0
            )
            new_failures = prev_failures + 1

            existing_until: datetime | None = None
            if existing is not None and isinstance(existing["cooldown_until"], str):
                try:
                    existing_until = self._normalize_utc(
                        datetime.fromisoformat(existing["cooldown_until"])
                    )
                except ValueError:
                    existing_until = None

            effective_cooldown = 0.0
            if force_cooldown or (
                new_failures >= failure_threshold and cooldown_seconds > 0
            ):
                base_dur = (
                    cooldown_seconds if new_failures >= failure_threshold else 0.0
                )
                if retry_after_seconds is not None and retry_after_seconds > 0:
                    base_dur = max(base_dur, retry_after_seconds)
                if force_cooldown and base_dur <= 0 and cooldown_seconds > 0:
                    base_dur = cooldown_seconds
                if max_cooldown_seconds > 0:
                    effective_cooldown = min(max_cooldown_seconds, base_dur)
                else:
                    effective_cooldown = base_dur

            candidate_until = (
                check_now + timedelta(seconds=effective_cooldown)
                if effective_cooldown > 0
                else None
            )
            if existing_until is not None and existing_until > check_now:
                if candidate_until is None or existing_until > candidate_until:
                    candidate_until = existing_until

            cooldown_until_iso = (
                candidate_until.isoformat() if candidate_until is not None else None
            )
            conn.execute(
                """
                INSERT INTO disclosure_cooldowns
                (provider_key, consecutive_failures, cooldown_until,
                 last_http_status, last_error_type, last_failure_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (provider_key) DO UPDATE SET
                    consecutive_failures = EXCLUDED.consecutive_failures,
                    cooldown_until = EXCLUDED.cooldown_until,
                    last_http_status = EXCLUDED.last_http_status,
                    last_error_type = EXCLUDED.last_error_type,
                    last_failure_at = EXCLUDED.last_failure_at,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    clean_key,
                    new_failures,
                    cooldown_until_iso,
                    http_status,
                    error_type,
                    now_iso,
                    now_iso,
                ),
            )

        return {
            "provider_key": clean_key,
            "consecutive_failures": new_failures,
            "cooldown_until": cooldown_until_iso,
            "last_http_status": http_status,
            "last_error_type": error_type,
            "last_failure_at": now_iso,
            "updated_at": now_iso,
        }

    def reset_disclosure_cooldown(self, provider_key: str) -> None:
        """Reset failure counter and cooldown if an active/non-zero row exists."""
        clean_key = self._validate_provider_key(provider_key)
        if not self.table_exists("disclosure_cooldowns"):
            return
        with self.connection(dict_rows=False) as conn:
            conn.execute(
                """
                UPDATE disclosure_cooldowns
                SET consecutive_failures = 0,
                    cooldown_until = NULL,
                    last_http_status = NULL,
                    last_error_type = NULL,
                    updated_at = %s
                WHERE provider_key = %s
                  AND (consecutive_failures > 0 OR cooldown_until IS NOT NULL)
                """,
                (_now(), clean_key),
            )

    def acquire_host_pacing_slot(
        self,
        host: str,
        *,
        min_interval_seconds: float = 1.75,
        jitter_seconds: float = 0.0,
        sleeper: Callable[[float], None] | None = None,
        now_fn: Callable[[], float] | None = None,
    ) -> float:
        """Reserve the next polite request slot for ``host`` in this ``PostgresStateStore``."""
        from finintel.pipeline._pg_pool import reserve_host_pacing_slot

        return reserve_host_pacing_slot(
            self,
            host,
            min_interval_seconds=min_interval_seconds,
            jitter_seconds=jitter_seconds,
            sleeper=sleeper,
            now_fn=now_fn,
        )

    def list_ticker_sweep_watermarks(self) -> dict[str, dict[str, object]]:
        """Return ``{ticker: watermark_row}`` from ``ticker_watermarks``."""
        if not self.table_exists("ticker_watermarks"):
            return {}
        with self.connection(dict_rows=True) as conn:
            rows = conn.execute(
                """
                SELECT ticker, last_swept_at, last_attempted_at,
                       last_filing_seen_date, consecutive_failures
                FROM ticker_watermarks
                ORDER BY ticker ASC
                """
            ).fetchall()
        return {str(row["ticker"]): dict(row) for row in rows}

    def select_tickers_by_watermark(
        self,
        universe_tickers: Sequence[str],
        *,
        limit: int,
    ) -> tuple[str, ...]:
        """Prioritize never-attempted tickers, then rotate by the oldest attempt."""
        if limit < 1 or not universe_tickers:
            return ()
        cleaned = sorted({t.strip().upper() for t in universe_tickers if t.strip()})
        watermarks = self.list_ticker_sweep_watermarks()

        def rotation_key(ticker: str) -> tuple[bool, str, str]:
            watermark = watermarks.get(ticker, {})
            last_attempt = watermark.get("last_attempted_at") or watermark.get(
                "last_swept_at"
            )
            return last_attempt is not None, str(last_attempt or ""), ticker

        ordered = sorted(cleaned, key=rotation_key)
        return tuple(ordered[:limit])

    def record_ticker_sweep_batch(
        self,
        tickers: Sequence[str],
        *,
        swept_at: str | None = None,
        last_filing_seen_date: str | None = None,
        failed: bool = False,
    ) -> None:
        """Upsert ``ticker_watermarks`` rows for ``tickers`` in one transaction."""
        cleaned = [t.strip().upper() for t in tickers if t.strip()]
        if not cleaned:
            return
        self.initialize()
        stamp = swept_at if swept_at is not None else _now()
        with self.connection(dict_rows=False) as conn:
            with conn.cursor() as cur:
                for ticker in cleaned:
                    if failed:
                        cur.execute(
                            """
                            INSERT INTO ticker_watermarks
                            (ticker, last_attempted_at, consecutive_failures)
                            VALUES (%s, %s, 1)
                            ON CONFLICT (ticker) DO UPDATE SET
                                last_attempted_at = EXCLUDED.last_attempted_at,
                                consecutive_failures = ticker_watermarks.consecutive_failures + 1
                            """,
                            (ticker, stamp),
                        )
                    else:
                        cur.execute(
                            """
                            INSERT INTO ticker_watermarks
                            (ticker, last_swept_at, last_attempted_at, last_filing_seen_date, consecutive_failures)
                            VALUES (%s, %s, %s, %s, 0)
                            ON CONFLICT (ticker) DO UPDATE SET
                                last_swept_at = EXCLUDED.last_swept_at,
                                last_attempted_at = EXCLUDED.last_attempted_at,
                                last_filing_seen_date = COALESCE(
                                    EXCLUDED.last_filing_seen_date,
                                    ticker_watermarks.last_filing_seen_date
                                ),
                                consecutive_failures = 0
                            """,
                            (ticker, stamp, stamp, last_filing_seen_date),
                        )

    def has_archived_filing_on_or_after(self, ticker: str, pub_date: date) -> bool:
        """Return True when ``filings_manifest`` holds an exact-dated filing for ``ticker`` on or after ``pub_date``."""
        clean_ticker = ticker.strip().upper()
        if not clean_ticker or not self.table_exists("filings_manifest"):
            return False
        iso_date = pub_date.isoformat()
        hit = self._one(
            """
            SELECT 1 AS hit
            FROM filings_manifest
            WHERE ticker_at_filing = %s
              AND published_at IS NOT NULL
              AND published_at_basis != 'STATUTORY_LAG'
              AND LEFT(published_at, 10) >= %s
            LIMIT 1
            """,
            (clean_ticker, iso_date),
        )
        return hit is not None

    def get_fhsc_filing_period(self, filing_id: str, ticker: str) -> str | None:
        """Resolve the provider fiscal year/quarter from an existing filing identity."""
        if not self.table_exists("filings_manifest"):
            return None
        row = self._one(
            """
            SELECT fiscal_year, fiscal_quarter, period_type
            FROM filings_manifest
            WHERE filing_id = %s AND ticker_at_filing = %s AND source_provider = 'fhsc'
            """,
            (filing_id, ticker),
        )
        if row is None:
            return None
        year = row.get("fiscal_year")
        quarter = row.get("fiscal_quarter")
        if type(year) is not int:
            return None
        if row.get("period_type") == "ANNUAL":
            return f"{year:04d}"
        if row.get("period_type") == "SEMI_ANNUAL":
            quarter = 2
        if type(quarter) is int and 1 <= quarter <= 4:
            return f"{year:04d}-Q{quarter}"
        return None

    def has_fhsc_successor_after(self, filing_id: str, fetched_after: datetime) -> bool:
        """Check for a newer archived revision of the exact same FHSC statement."""
        if not self.table_exists("filings_manifest"):
            return False
        row = self._one(
            """
            SELECT 1 AS hit
            FROM filings_manifest AS original
            JOIN filings_manifest AS newer
              ON newer.source_provider = original.source_provider
             AND newer.issuer_id = original.issuer_id
             AND newer.statement_type = original.statement_type
             AND newer.statement_scope = original.statement_scope
             AND newer.period_type = original.period_type
             AND newer.period_end_date = original.period_end_date
             AND newer.revision_no > original.revision_no
            WHERE original.filing_id = %s
              AND original.source_provider = 'fhsc'
              AND newer.fetched_at::timestamptz >= %s::timestamptz
            LIMIT 1
            """,
            (filing_id, self._normalize_utc(fetched_after).isoformat()),
        )
        return row is not None

    def list_filings_manifest_by_ids(
        self, filing_ids: Sequence[str]
    ) -> list[dict[str, object]]:
        """Fetch projected manifest rows for snapshot publication."""
        clean_ids = [fid for fid in filing_ids if fid]
        if not clean_ids or not self.table_exists("filings_manifest"):
            return []
        with self.connection(dict_rows=True) as conn:
            rows = conn.execute(
                """
                SELECT filing_id, issuer_id, ticker_at_filing, source_provider,
                       connector_name, statement_type, statement_scope, period_type,
                       period_end_date, published_at, published_at_basis,
                       effective_available_at, audit_status, audit_opinion,
                       revision_no, revision_reason, canonical_content_sha256,
                       payload_file_sha256
                FROM filings_manifest
                WHERE filing_id = ANY(%s)
                """,
                (clean_ids,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_fhsc_manifest_rows(
        self,
        tickers: Sequence[str] | None = None,
        *,
        statement_type: str | None = None,
        statement_scope: str | None = None,
    ) -> list[dict[str, object]]:
        """Fetch FHSC manifest rows optionally filtered by tickers, statement_type, and scope."""
        if not self.table_exists("filings_manifest"):
            return []
        clauses = ["source_provider = 'fhsc'"]
        params: list[object] = []
        if tickers is not None:
            clean = [t for t in tickers if t]
            if not clean:
                return []
            clauses.append("ticker_at_filing = ANY(%s)")
            params.append(clean)
        if statement_type is not None:
            clauses.append("statement_type = %s")
            params.append(statement_type)
        if statement_scope is not None:
            clauses.append("statement_scope = %s")
            params.append(statement_scope)
        sql = (
            f"SELECT * FROM filings_manifest WHERE {' AND '.join(clauses)} "
            "ORDER BY ticker_at_filing, period_end_date, statement_type, revision_no"
        )
        with self.connection(dict_rows=True) as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def list_manifest_period_end_dates(
        self, tickers: Sequence[str]
    ) -> list[dict[str, object]]:
        """Fetch period_end_date metadata for FHSC filings belonging to ``tickers``."""
        clean = [t for t in tickers if t]
        if not clean or not self.table_exists("filings_manifest"):
            return []
        with self.connection(dict_rows=True) as conn:
            rows = conn.execute(
                """
                SELECT ticker_at_filing, period_type, fiscal_year,
                       fiscal_quarter, statement_scope, period_end_date
                FROM filings_manifest
                WHERE source_provider = 'fhsc'
                  AND ticker_at_filing = ANY(%s)
                """,
                (clean,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_fhsc_archive_paths_for_ticker(
        self, ticker: str
    ) -> list[dict[str, object]]:
        """List distinct archived BS/IS raw payload paths for ``ticker``."""
        if not self.table_exists("filings_manifest"):
            return []
        with self.connection(dict_rows=True) as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT statement_type, period_type, raw_archive_path
                FROM filings_manifest
                WHERE source_provider = 'fhsc'
                  AND ticker_at_filing = %s
                  AND statement_type IN ('BALANCE_SHEET', 'INCOME_STATEMENT')
                  AND period_type IN ('QUARTER', 'ANNUAL')
                """,
                (ticker,),
            ).fetchall()
        return [dict(row) for row in rows]

    def has_fhsc_canonical_filing(
        self,
        *,
        issuer_id: str,
        statement_type: str,
        statement_scope: str,
        period_type: str,
        period_end_date: str,
        canonical_content_sha256: str,
    ) -> bool:
        """Check whether an exact canonical FHSC filing already exists in ``filings_manifest``."""
        if not self.table_exists("filings_manifest"):
            return False
        hit = self._one(
            """
            SELECT 1 AS hit
            FROM filings_manifest
            WHERE source_provider = 'fhsc'
              AND issuer_id = %s
              AND statement_type = %s
              AND statement_scope = %s
              AND period_type = %s
              AND period_end_date = %s
              AND canonical_content_sha256 = %s
            LIMIT 1
            """,
            (
                issuer_id,
                statement_type,
                statement_scope,
                period_type,
                period_end_date,
                canonical_content_sha256,
            ),
        )
        return hit is not None

    def get_gc_protection_state(
        self, *, keep_snapshots: int
    ) -> tuple[set[str], dict[str, tuple[str, bool, str]]]:
        """Return protected run IDs and run provenance for fail-closed curated GC."""
        if not self.table_exists("pipeline_runs"):
            raise ContractViolationError(
                "StateStore schema is uninitialized; refusing curated GC."
            )
        with self.connection(dict_rows=False) as conn:
            running_rows = conn.execute(
                "SELECT run_id FROM pipeline_runs WHERE status = 'RUNNING'"
            ).fetchall()
            protected: set[str] = {str(row[0]) for row in running_rows}

            active_row = conn.execute(
                "SELECT run_id FROM active_snapshot WHERE singleton = 1"
            ).fetchone()
            if active_row is not None and active_row[0] is not None:
                protected.add(str(active_row[0]))

            retained_rows = conn.execute(
                """
                SELECT r.run_id
                FROM pipeline_runs AS r
                LEFT JOIN active_snapshot AS a ON a.run_id = r.run_id
                WHERE r.published_snapshot_id IS NOT NULL OR a.snapshot_id IS NOT NULL
                ORDER BY r.snapshot_publish_order DESC NULLS LAST,
                         r.finished_at DESC NULLS LAST,
                         r.seq_id DESC
                LIMIT %s
                """,
                (keep_snapshots,),
            ).fetchall()
            protected.update(str(row[0]) for row in retained_rows)

            all_runs = conn.execute(
                """
                SELECT run_id,
                       COALESCE(cli_args_json::jsonb ->> 'source', 'unknown') AS src,
                       (
                           (cli_args_json::jsonb ->> 'period') IS NULL
                           AND COALESCE(
                               jsonb_array_length(
                                   CASE
                                       WHEN jsonb_typeof(cli_args_json::jsonb -> 'tickers') = 'array'
                                       THEN cli_args_json::jsonb -> 'tickers'
                                       ELSE '[]'::jsonb
                                   END
                               ),
                               0
                           ) = 0
                       ) AS legacy_full,
                       started_at
                FROM pipeline_runs
                """
            ).fetchall()

        run_info: dict[str, tuple[str, bool, str]] = {
            str(row[0]): (str(row[1]), bool(row[2]), str(row[3])) for row in all_runs
        }
        return protected, run_info
