"""Bounded DuckDB/Parquet snapshot & extension-port loader for VPS alert-dispatcher."""

from __future__ import annotations

import gc
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import duckdb
import polars as pl

from finintel.alerts._merton_snapshot import derive_snapshot_merton_dtd_frame
from finintel.exceptions import ContractViolationError
from finintel.storage import object_store as _object_store_mod
from finintel.storage.ducklake_store import (
    DEFAULT_POSTGRES_DSN_ENV,
    SNAPSHOT_AUDIT_TABLE,
    PostgresActiveSnapshotPointer,
    ensure_ducklake_attached,
    read_postgres_active_snapshot,
    validate_sql_identifier,
)
from finintel.storage.schemas import (
    FILINGS_MANIFEST_TABLE,
    ML_SCORES_TABLE,
    RED_FLAGS_TABLE,
    REGULATORY_EVENTS_TABLE,
)

DEFAULT_DUCKDB_MEMORY_LIMIT = "200MB"
DEFAULT_DUCKDB_THREADS = 1
MERTON_DTD_TABLE = "merton_dtd.parquet"
EXT_BASELINE_KEY = "vps_ext_baseline"

_DUCKDB_MEMORY_LIMIT_RE = re.compile(r"^\d+(KB|MB|GB|TB|KiB|MiB|GiB|TiB)$")
_CORE_TABLES: tuple[str, ...] = (
    "issuers.parquet",
    FILINGS_MANIFEST_TABLE,
    ML_SCORES_TABLE,
    RED_FLAGS_TABLE,
)
_TABLE_DESIRED_COLS: dict[str, tuple[str, ...]] = {
    "issuers.parquet": ("issuer_id", "ticker"),
    FILINGS_MANIFEST_TABLE: (
        "issuer_id",
        "statement_scope",
        "period_type",
        "period_end_date",
        "filing_id",
        "audit_status",
        "audit_opinion",
        "revision_no",
    ),
    ML_SCORES_TABLE: (
        "issuer_id",
        "statement_scope",
        "period_type",
        "period_end_date",
        "risk_tier",
        "model_role",
        "pd_display_suppressed",
        "calibrated_distress_prob",
        "filing_id",
    ),
    RED_FLAGS_TABLE: (
        "issuer_id",
        "statement_scope",
        "period_type",
        "period_end_date",
        "flag_code",
        "severity",
        "flag_title_vn",
        "filing_id",
    ),
    REGULATORY_EVENTS_TABLE: (
        "issuer_id",
        "event_date",
        "effective_from",
        "event_type",
        "event_stage",
        "source_provider",
        "source_url",
        "raw_headline",
    ),
    MERTON_DTD_TABLE: ("issuer_id", "trade_date", "merton_dtd", "dtd_flag"),
}
_EXT_PORT_CANDIDATES: dict[str, tuple[tuple[str, ...], ...]] = {
    REGULATORY_EVENTS_TABLE: (
        ("regulatory_ledger", REGULATORY_EVENTS_TABLE),
        (REGULATORY_EVENTS_TABLE,),
    ),
    MERTON_DTD_TABLE: (
        ("market_prices", MERTON_DTD_TABLE),
        ("merton_dtd", MERTON_DTD_TABLE),
        (MERTON_DTD_TABLE,),
    ),
}
_REG_BASELINE_COLS = (
    "issuer_id",
    "event_date",
    "effective_from",
    "event_type",
    "event_stage",
)


@dataclass(frozen=True)
class CommittedSnapshot:
    """Live committed snapshot metadata in DuckLake or Parquet storage."""

    snapshot_id: str
    ducklake_version: int | None
    snapshot_dir: Path | None = None
    committed_tables: frozenset[str] | None = None


@dataclass(frozen=True)
class LoadedDetectorInputs:
    """All 6 detector inputs plus the updated extension-port baseline JSON."""

    prev_tables: dict[str, pl.DataFrame]
    curr_tables: dict[str, pl.DataFrame]
    prev_reg: pl.DataFrame | None
    curr_reg: pl.DataFrame | None
    prev_dtd: pl.DataFrame | None
    curr_dtd: pl.DataFrame | None
    next_ext_baseline_json: str


def resolve_duckdb_memory_limit(explicit: str | None = None) -> str:
    """Resolve and validate bounded DuckDB memory limit (default ``200MB``)."""
    candidate = (
        explicit.strip()
        if explicit is not None
        else os.getenv("FININTEL_DUCKDB_MEMORY_LIMIT", "").strip()
    )
    if not candidate:
        return DEFAULT_DUCKDB_MEMORY_LIMIT
    if _DUCKDB_MEMORY_LIMIT_RE.fullmatch(candidate) is None:
        raise ContractViolationError(
            "FININTEL_DUCKDB_MEMORY_LIMIT must match '<digits><KB|MB|GB|TB|KiB|MiB|GiB|TiB>'."
        )
    return candidate


def resolve_duckdb_threads(explicit: int | None = None) -> int:
    """Resolve and clamp DuckDB thread count (default ``1``)."""
    if explicit is not None:
        return max(1, min(int(explicit), 64))
    raw = os.getenv("FININTEL_DUCKDB_THREADS", "").strip()
    if not raw:
        return DEFAULT_DUCKDB_THREADS
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise ContractViolationError(
            "FININTEL_DUCKDB_THREADS must be an integer between 1 and 64."
        ) from exc
    return max(1, min(parsed, 64))


def open_bounded_duckdb(
    *,
    memory_limit: str = DEFAULT_DUCKDB_MEMORY_LIMIT,
    threads: int = DEFAULT_DUCKDB_THREADS,
) -> duckdb.DuckDBPyConnection:
    """Open an in-memory DuckDB connection bounded by ``memory_limit`` and ``threads``."""
    con = duckdb.connect(":memory:")
    try:
        con.execute(f"SET memory_limit = '{memory_limit}';")
        con.execute(f"SET threads = {threads};")
        raw_tmp = os.getenv("FININTEL_DUCKDB_TEMP_DIR", "").strip()
        temp_dir = (
            Path(raw_tmp)
            if raw_tmp
            else Path(tempfile.gettempdir()) / "finintel_duckdb_tmp"
        )
        temp_dir.mkdir(parents=True, exist_ok=True)
        escaped_tmp = temp_dir.resolve().as_posix().replace("'", "''")
        con.execute(f"SET temp_directory = '{escaped_tmp}';")
        return con
    except BaseException:
        con.close()
        raise


def attach_ducklake_ro(
    con: duckdb.DuckDBPyConnection,
    *,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
) -> None:
    """Attach the PostgreSQL DuckLake catalog read-only using optional explicit DSN."""
    lakehouse_data_path = (data_root / "lakehouse" / "data").resolve()
    dsn_env = DEFAULT_POSTGRES_DSN_ENV
    prev_val = os.environ.get(dsn_env)
    swapped = False
    if ducklake_pg_dsn is not None and ducklake_pg_dsn.strip():
        os.environ[dsn_env] = ducklake_pg_dsn.strip()
        swapped = True
    try:
        helper = getattr(_object_store_mod, "attach_ducklake_with_object_store", None)
        if callable(helper):
            helper(
                con,
                data_path=lakehouse_data_path,
                catalog_alias=catalog_alias,
                catalog_driver="postgres",
                postgres_dsn_env=dsn_env,
                read_only=True,
            )
        else:
            obj_cfg = _object_store_mod.ObjectStoreConfig.from_env()
            if obj_cfg.is_remote:
                obj_cfg.attach_remote_ducklake(
                    con,
                    catalog_alias=catalog_alias,
                    catalog_driver="postgres",
                    postgres_dsn_env=dsn_env,
                    read_only=True,
                )
            else:
                ensure_ducklake_attached(
                    con,
                    data_path=lakehouse_data_path,
                    catalog_alias=catalog_alias,
                    catalog_driver="postgres",
                    postgres_dsn_env=dsn_env,
                    read_only=True,
                )
    finally:
        if swapped:
            if prev_val is None:
                os.environ.pop(dsn_env, None)
            else:
                os.environ[dsn_env] = prev_val


def _parse_published_at_epoch(snap_dir: Path) -> float:
    meta_path = snap_dir / "_snapshot_meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            raw_dt = meta.get("published_at")
            if isinstance(raw_dt, str) and raw_dt.strip():
                dt = datetime.fromisoformat(raw_dt.strip().replace("Z", "+00:00"))
                return (dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt).timestamp()
        except (OSError, ValueError):
            pass
    try:
        return float(snap_dir.stat().st_mtime)
    except OSError:
        return 0.0


def list_parquet_snapshots(data_root: Path) -> list[CommittedSnapshot]:
    """List immutable Parquet snapshot directories sorted oldest-to-newest."""
    snaps_root = data_root / "published" / "snapshots"
    if not snaps_root.is_dir():
        return []
    dirs = [
        p
        for p in snaps_root.iterdir()
        if p.is_dir()
        and p.name.startswith("snap_")
        and Path(p.name).name == p.name
        and ":" not in p.name
    ]
    dirs.sort(
        key=lambda p: (
            _parse_published_at_epoch(p),
            p.stat().st_mtime_ns if p.exists() else 0,
            p.name,
        )
    )
    return [
        CommittedSnapshot(snapshot_id=p.name, ducklake_version=None, snapshot_dir=p)
        for p in dirs
    ]


def _read_active_ducklake_pointer(
    catalog_alias: str, *, ducklake_pg_dsn: str | None
) -> PostgresActiveSnapshotPointer | None:
    effective_dsn = (
        ducklake_pg_dsn.strip()
        if ducklake_pg_dsn is not None
        else os.getenv(DEFAULT_POSTGRES_DSN_ENV, "").strip()
    ) or None
    if effective_dsn is None:
        return None
    prev_val = os.environ.get(DEFAULT_POSTGRES_DSN_ENV)
    swapped = ducklake_pg_dsn is not None and bool(ducklake_pg_dsn.strip())
    if swapped:
        os.environ[DEFAULT_POSTGRES_DSN_ENV] = effective_dsn
    try:
        return read_postgres_active_snapshot(
            postgres_dsn_env=DEFAULT_POSTGRES_DSN_ENV,
            catalog_alias=catalog_alias,
        )
    finally:
        if swapped:
            if prev_val is None:
                os.environ.pop(DEFAULT_POSTGRES_DSN_ENV, None)
            else:
                os.environ[DEFAULT_POSTGRES_DSN_ENV] = prev_val


def list_ducklake_snapshots(
    con: duckdb.DuckDBPyConnection,
    *,
    catalog_alias: str,
    ducklake_pg_dsn: str | None = None,
) -> list[CommittedSnapshot]:
    """List live DuckLake snapshots capped at ``public.finintel_active_snapshot`` when present."""
    alias = validate_sql_identifier(catalog_alias, label="catalog_alias")
    try:
        live_versions = {
            int(row[0])
            for row in con.execute(
                f"SELECT snapshot_id FROM ducklake_snapshots('{alias}')"
            ).fetchall()
        }
        rows = con.execute(
            f'SELECT snapshot_id, ducklake_version, tables_json FROM "{alias}"."{SNAPSHOT_AUDIT_TABLE}" '
            "ORDER BY ducklake_version ASC"
        ).fetchall()
    except duckdb.CatalogException:
        return []

    active_pointer = _read_active_ducklake_pointer(
        alias, ducklake_pg_dsn=ducklake_pg_dsn
    )
    result: list[CommittedSnapshot] = []
    for row in rows:
        snap_id = str(row[0])
        ver_int = int(row[1])
        if ver_int not in live_versions:
            continue
        if active_pointer is not None:
            if ver_int > int(active_pointer.ducklake_version):
                continue
            if (
                ver_int == int(active_pointer.ducklake_version)
                and snap_id != active_pointer.snapshot_id
            ):
                continue
        if (
            not snap_id.startswith("snap_")
            or Path(snap_id).name != snap_id
            or ":" in snap_id
        ):
            continue
        committed_tables: frozenset[str] | None = None
        if row[2] is not None:
            try:
                parsed = json.loads(str(row[2]))
                if isinstance(parsed, list):
                    committed_tables = frozenset(str(x) for x in parsed)
            except ValueError:
                committed_tables = None
        result.append(
            CommittedSnapshot(
                snapshot_id=snap_id,
                ducklake_version=ver_int,
                snapshot_dir=None,
                committed_tables=committed_tables,
            )
        )
    return result


def discover_committed_snapshots(
    *,
    backend: str,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
    memory_limit: str,
    threads: int,
) -> list[CommittedSnapshot]:
    """Discover live committed snapshots for ``ducklake`` or ``parquet`` storage."""
    if backend == "parquet":
        return list_parquet_snapshots(data_root)
    con = open_bounded_duckdb(memory_limit=memory_limit, threads=threads)
    try:
        attach_ducklake_ro(
            con,
            data_root=data_root,
            ducklake_pg_dsn=ducklake_pg_dsn,
            catalog_alias=catalog_alias,
        )
        return list_ducklake_snapshots(
            con,
            catalog_alias=catalog_alias,
            ducklake_pg_dsn=ducklake_pg_dsn,
        )
    finally:
        con.close()
        gc.collect()


def _select_projected_from_relation(
    con: duckdb.DuckDBPyConnection,
    *,
    describe_sql: str,
    select_sql_template: str,
    params: list[object],
    filename: str,
) -> pl.DataFrame:
    desc_rows = con.execute(describe_sql, params).fetchall()
    available = {str(r[0]) for r in desc_rows}
    desired = _TABLE_DESIRED_COLS.get(filename, ())
    selected = [c for c in desired if c in available]
    cols_sql = ", ".join(f'"{c}"' for c in selected) if selected else "*"
    return con.execute(select_sql_template.format(cols=cols_sql), params).pl()


def _read_snapshot_table(
    con: duckdb.DuckDBPyConnection,
    *,
    backend: str,
    catalog_alias: str,
    snap: CommittedSnapshot,
    filename: str,
) -> pl.DataFrame | None:
    if backend == "ducklake":
        assert snap.ducklake_version is not None
        if snap.committed_tables is not None and filename not in snap.committed_tables:
            return None
        tbl = validate_sql_identifier(
            filename.removesuffix(".parquet"), label="table_name"
        )
        alias = validate_sql_identifier(catalog_alias, label="catalog_alias")
        if snap.committed_tables is None:
            exists = con.execute(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_catalog = ? AND table_schema = 'main' AND table_name = ? LIMIT 1",
                [alias, tbl],
            ).fetchone()
            if exists is None:
                return None
        rel = f'"{alias}"."{tbl}" AT (VERSION => {int(snap.ducklake_version)})'
        return _select_projected_from_relation(
            con,
            describe_sql=f"DESCRIBE SELECT * FROM {rel}",
            select_sql_template=f"SELECT {{cols}} FROM {rel}",
            params=[],
            filename=filename,
        )

    assert snap.snapshot_dir is not None
    file_path = snap.snapshot_dir / filename
    if not file_path.is_file():
        return None
    return _select_projected_from_relation(
        con,
        describe_sql="DESCRIBE SELECT * FROM read_parquet(?)",
        select_sql_template="SELECT {cols} FROM read_parquet(?)",
        params=[str(file_path.resolve())],
        filename=filename,
    )


def _resolve_extension_port_file(data_root: Path, filename: str) -> Path | None:
    for parts in _EXT_PORT_CANDIDATES.get(filename, ()):
        candidate = data_root.joinpath(*parts)
        if candidate.is_file():
            return candidate
    return None


def _date_iso_or_none(val: object) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    text = str(val).strip()
    return text or None


def _parse_iso_date_or_none(raw: object) -> date | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text == "UNKNOWN":
        return None
    return date.fromisoformat(text[:10])


def serialize_ext_baseline(
    curr_reg: pl.DataFrame | None,
    curr_dtd: pl.DataFrame | None,
) -> str:
    """Serialize minimal extension-port baseline rows into compact JSON."""
    reg_rows: list[list[str | None]] = []
    if curr_reg is not None and not curr_reg.is_empty():
        if set(_REG_BASELINE_COLS).issubset(curr_reg.columns):
            deduped = curr_reg.select(list(_REG_BASELINE_COLS)).unique()
            for row in deduped.to_dicts():
                reg_rows.append(
                    [
                        str(row["issuer_id"]),
                        _date_iso_or_none(row.get("event_date")),
                        _date_iso_or_none(row.get("effective_from")),
                        str(row["event_type"]),
                        str(row["event_stage"]),
                    ]
                )

    dtd_rows: list[list[object]] = []
    if (
        curr_dtd is not None
        and not curr_dtd.is_empty()
        and {"issuer_id", "trade_date", "merton_dtd"}.issubset(curr_dtd.columns)
    ):
        valid = curr_dtd.filter(
            pl.col("merton_dtd").is_not_null() & pl.col("merton_dtd").is_finite()
        )
        if "dtd_flag" in valid.columns:
            valid = valid.filter(pl.col("dtd_flag") == "VALID")
        if not valid.is_empty():
            latest = valid.sort(["issuer_id", "trade_date"]).unique(
                subset=["issuer_id"], keep="last"
            )
            for row in latest.select(
                "issuer_id", "trade_date", "merton_dtd"
            ).to_dicts():
                dtd_rows.append(
                    [
                        str(row["issuer_id"]),
                        _date_iso_or_none(row.get("trade_date")),
                        float(row["merton_dtd"]),
                    ]
                )

    return json.dumps(
        {"v": 1, "reg": reg_rows, "dtd": dtd_rows},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _deserialize_prev_reg(
    raw_rows: object, curr_reg: pl.DataFrame | None
) -> pl.DataFrame | None:
    if curr_reg is None or not isinstance(raw_rows, list):
        return None
    if not set(_REG_BASELINE_COLS).issubset(curr_reg.columns):
        return curr_reg.head(0)
    target_schema = curr_reg.select(list(_REG_BASELINE_COLS)).schema
    if not raw_rows:
        return pl.DataFrame(schema=target_schema)

    parsed_rows: list[dict[str, object]] = []
    for item in raw_rows:
        if not isinstance(item, list) or len(item) < 5:
            continue
        ev_raw = (
            _parse_iso_date_or_none(item[1])
            if target_schema["event_date"] == pl.Date
            else item[1]
        )
        eff_raw = (
            _parse_iso_date_or_none(item[2])
            if target_schema["effective_from"] == pl.Date
            else item[2]
        )
        parsed_rows.append(
            {
                "issuer_id": str(item[0]),
                "event_date": ev_raw,
                "effective_from": eff_raw,
                "event_type": str(item[3]),
                "event_stage": str(item[4]),
            }
        )
    return pl.DataFrame(parsed_rows, schema=target_schema)


def _deserialize_prev_dtd(
    raw_rows: object, curr_dtd: pl.DataFrame | None
) -> pl.DataFrame | None:
    if curr_dtd is None or not isinstance(raw_rows, list):
        return None
    trade_dtype = curr_dtd.schema.get("trade_date", pl.Date)
    schema = pl.Schema(
        {
            "issuer_id": pl.String,
            "trade_date": trade_dtype,
            "merton_dtd": pl.Float64,
            "dtd_flag": pl.String,
        }
    )
    if not raw_rows:
        return pl.DataFrame(schema=schema)

    parsed_rows: list[dict[str, object]] = []
    for item in raw_rows:
        if not isinstance(item, list) or len(item) < 3:
            continue
        td_val = _parse_iso_date_or_none(item[1]) if trade_dtype == pl.Date else item[1]
        parsed_rows.append(
            {
                "issuer_id": str(item[0]),
                "trade_date": td_val,
                "merton_dtd": float(item[2]),
                "dtd_flag": "VALID",
            }
        )
    return pl.DataFrame(parsed_rows, schema=schema)


def deserialize_ext_baseline(
    baseline_json: str | None,
    *,
    curr_reg: pl.DataFrame | None,
    curr_dtd: pl.DataFrame | None,
) -> tuple[pl.DataFrame | None, pl.DataFrame | None]:
    """Reconstruct prior regulatory & Merton DataFrames from ``vps_ext_baseline`` JSON."""
    if baseline_json is None:
        return None, None
    try:
        parsed = json.loads(baseline_json)
    except ValueError:
        return None, None
    if not isinstance(parsed, dict):
        return None, None
    prev_reg = _deserialize_prev_reg(parsed.get("reg"), curr_reg)
    prev_dtd = _deserialize_prev_dtd(parsed.get("dtd"), curr_dtd)
    return prev_reg, prev_dtd


def load_extension_port_baseline_from_disk(
    *,
    backend: str,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
    snap: CommittedSnapshot,
    memory_limit: str,
    threads: int,
) -> str:
    """Load current extension-port files under bounded DuckDB and return baseline JSON."""
    curr_reg: pl.DataFrame | None = None
    curr_dtd: pl.DataFrame | None = None
    con = open_bounded_duckdb(memory_limit=memory_limit, threads=threads)
    try:
        if backend == "ducklake":
            attach_ducklake_ro(
                con,
                data_root=data_root,
                ducklake_pg_dsn=ducklake_pg_dsn,
                catalog_alias=catalog_alias,
            )
        curr_reg = _read_snapshot_table(
            con,
            backend=backend,
            catalog_alias=catalog_alias,
            snap=snap,
            filename=REGULATORY_EVENTS_TABLE,
        )
        if curr_reg is None:
            reg_path = _resolve_extension_port_file(data_root, REGULATORY_EVENTS_TABLE)
            if reg_path is not None:
                curr_reg = _select_projected_from_relation(
                    con,
                    describe_sql="DESCRIBE SELECT * FROM read_parquet(?)",
                    select_sql_template="SELECT {cols} FROM read_parquet(?)",
                    params=[str(reg_path.resolve())],
                    filename=REGULATORY_EVENTS_TABLE,
                )

        curr_dtd = _read_snapshot_table(
            con,
            backend=backend,
            catalog_alias=catalog_alias,
            snap=snap,
            filename=MERTON_DTD_TABLE,
        )
        if curr_dtd is None:
            dtd_path = _resolve_extension_port_file(data_root, MERTON_DTD_TABLE)
            if dtd_path is not None:
                curr_dtd = _select_projected_from_relation(
                    con,
                    describe_sql="DESCRIBE SELECT * FROM read_parquet(?)",
                    select_sql_template="SELECT {cols} FROM read_parquet(?)",
                    params=[str(dtd_path.resolve())],
                    filename=MERTON_DTD_TABLE,
                )
        if curr_dtd is None:
            issuers_df = _read_snapshot_table(
                con,
                backend=backend,
                catalog_alias=catalog_alias,
                snap=snap,
                filename="issuers.parquet",
            )
            derived_dtd = derive_snapshot_merton_dtd_frame(
                data_root=data_root,
                issuers_df=issuers_df,
                snapshot_dir=snap.snapshot_dir,
                ducklake_con=con if backend == "ducklake" else None,
                catalog_alias=catalog_alias if backend == "ducklake" else None,
                ducklake_version=snap.ducklake_version,
            )
            if not derived_dtd.is_empty():
                curr_dtd = derived_dtd
    finally:
        con.close()
        gc.collect()

    return serialize_ext_baseline(curr_reg, curr_dtd)


def load_six_tables_sequentially(
    *,
    backend: str,
    data_root: Path,
    ducklake_pg_dsn: str | None,
    catalog_alias: str,
    prev_snap: CommittedSnapshot,
    curr_snap: CommittedSnapshot,
    memory_limit: str,
    threads: int,
    ext_baseline_json: str | None,
) -> LoadedDetectorInputs:
    """Load all 6 detector tables sequentially using bounded DuckDB, then close & GC."""
    prev_tables: dict[str, pl.DataFrame] = {}
    curr_tables: dict[str, pl.DataFrame] = {}
    ext_snap_pairs: dict[str, tuple[pl.DataFrame | None, pl.DataFrame | None]] = {}
    live_ext_frames: dict[str, pl.DataFrame | None] = {
        REGULATORY_EVENTS_TABLE: None,
        MERTON_DTD_TABLE: None,
    }

    con = open_bounded_duckdb(memory_limit=memory_limit, threads=threads)
    try:
        if backend == "ducklake":
            attach_ducklake_ro(
                con,
                data_root=data_root,
                ducklake_pg_dsn=ducklake_pg_dsn,
                catalog_alias=catalog_alias,
            )

        for filename in _CORE_TABLES:
            prev_df = _read_snapshot_table(
                con,
                backend=backend,
                catalog_alias=catalog_alias,
                snap=prev_snap,
                filename=filename,
            )
            if prev_df is not None:
                prev_tables[filename] = prev_df
            curr_df = _read_snapshot_table(
                con,
                backend=backend,
                catalog_alias=catalog_alias,
                snap=curr_snap,
                filename=filename,
            )
            if curr_df is not None:
                curr_tables[filename] = curr_df

        for ext_name in (REGULATORY_EVENTS_TABLE, MERTON_DTD_TABLE):
            prev_ext = _read_snapshot_table(
                con,
                backend=backend,
                catalog_alias=catalog_alias,
                snap=prev_snap,
                filename=ext_name,
            )
            curr_ext = _read_snapshot_table(
                con,
                backend=backend,
                catalog_alias=catalog_alias,
                snap=curr_snap,
                filename=ext_name,
            )
            if curr_ext is None:
                port_path = _resolve_extension_port_file(data_root, ext_name)
                if port_path is not None:
                    curr_ext = _select_projected_from_relation(
                        con,
                        describe_sql="DESCRIBE SELECT * FROM read_parquet(?)",
                        select_sql_template="SELECT {cols} FROM read_parquet(?)",
                        params=[str(port_path.resolve())],
                        filename=ext_name,
                    )
                    live_ext_frames[ext_name] = curr_ext
            if ext_name == MERTON_DTD_TABLE:
                if curr_ext is None:
                    derived_curr = derive_snapshot_merton_dtd_frame(
                        data_root=data_root,
                        issuers_df=curr_tables.get("issuers.parquet"),
                        snapshot_dir=curr_snap.snapshot_dir,
                        ducklake_con=con if backend == "ducklake" else None,
                        catalog_alias=catalog_alias if backend == "ducklake" else None,
                        ducklake_version=curr_snap.ducklake_version,
                    )
                    if not derived_curr.is_empty():
                        curr_ext = derived_curr
                        live_ext_frames[MERTON_DTD_TABLE] = derived_curr
                if prev_ext is None and ext_baseline_json is None:
                    derived_prev = derive_snapshot_merton_dtd_frame(
                        data_root=data_root,
                        issuers_df=prev_tables.get("issuers.parquet"),
                        snapshot_dir=prev_snap.snapshot_dir,
                        ducklake_con=con if backend == "ducklake" else None,
                        catalog_alias=catalog_alias if backend == "ducklake" else None,
                        ducklake_version=prev_snap.ducklake_version,
                    )
                    if not derived_prev.is_empty():
                        prev_ext = derived_prev
            ext_snap_pairs[ext_name] = (prev_ext, curr_ext)
    finally:
        con.close()
        gc.collect()

    prev_reg, curr_reg = ext_snap_pairs[REGULATORY_EVENTS_TABLE]
    prev_dtd, curr_dtd = ext_snap_pairs[MERTON_DTD_TABLE]
    base_prev_reg, base_prev_dtd = deserialize_ext_baseline(
        ext_baseline_json,
        curr_reg=live_ext_frames[REGULATORY_EVENTS_TABLE],
        curr_dtd=live_ext_frames[MERTON_DTD_TABLE],
    )
    if prev_reg is None and live_ext_frames[REGULATORY_EVENTS_TABLE] is not None:
        prev_reg = base_prev_reg
    if prev_dtd is None and live_ext_frames[MERTON_DTD_TABLE] is not None:
        prev_dtd = base_prev_dtd

    next_baseline_json = serialize_ext_baseline(curr_reg, curr_dtd)
    return LoadedDetectorInputs(
        prev_tables=prev_tables,
        curr_tables=curr_tables,
        prev_reg=prev_reg,
        curr_reg=curr_reg,
        prev_dtd=prev_dtd,
        curr_dtd=curr_dtd,
        next_ext_baseline_json=next_baseline_json,
    )
