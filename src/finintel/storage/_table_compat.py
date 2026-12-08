"""Repository SQL predicate builders, L1 cache opt-out, and DuckLake v9 additive compat helpers.

Verified Sources:
- DuckLake Official Documentation (schema evolution & snapshot time travel):
  https://ducklake.select/docs/stable/
- Polars Official Documentation (typed NULL literal expressions):
  https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.lit.html
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

import polars as pl

from finintel.storage.ducklake_store import validate_sql_identifier

_SCALAR_FILTER_TYPES = (str, bytes, bool, int, float, date, datetime)
_COLLECTION_FILTER_TYPES = (list, tuple, set, frozenset)
_RANGE_BOUND_TYPES = (int, float, date, datetime, str)
_VALIDATED_IDENTIFIERS: set[str] = set()

REPO_L1_TABLE_CACHE_ENV = "FININTEL_REPO_L1_TABLE_CACHE"
_FALSE_ENV_VALUES: frozenset[str] = frozenset({"0", "false", "no", "off"})

# Additive Circular 99/2025/TT-BTC diagnostic columns that may be absent on DuckLake v9 snapshots.
OPTIONAL_RATIOS_ADDITIVE_COLUMNS: Mapping[str, pl.DataType] = {
    "net_debt_pure_cash": pl.Float64(),
    "pure_cash_ratio": pl.Float64(),
    "pure_cash_ratio_flag": pl.String(),
    "tt99_st_inv_reclass_flag": pl.Boolean(),
}


@dataclass(frozen=True)
class FilterRange:
    """Typed range predicate for ``ParquetRepository.read_table(filters=...)``."""

    ge: object | None = None
    le: object | None = None
    gt: object | None = None
    lt: object | None = None

    def __post_init__(self) -> None:
        bounds = (self.ge, self.le, self.gt, self.lt)
        if all(bound is None for bound in bounds):
            raise ValueError(
                "FilterRange requires at least one bound (ge, le, gt, lt)."
            )
        for bound in bounds:
            if bound is None:
                continue
            if isinstance(bound, bool) or not isinstance(bound, _RANGE_BOUND_TYPES):
                raise ValueError(
                    f"Unsupported FilterRange bound type: {type(bound).__name__}."
                )
            if isinstance(bound, float) and not math.isfinite(bound):
                raise ValueError("FilterRange float bounds must be finite.")


@dataclass(frozen=True)
class PreparedTableQuery:
    """Validated projection, filters, and optional-column padding spec for ``read_table``."""

    requested_cols: list[str] | None
    query_cols: list[str] | None
    effective_filters: Mapping[str, object] | None
    missing_optional_dtypes: Mapping[str, pl.DataType]
    force_empty: bool


def resolve_enable_table_data_cache(explicit: bool | None = None) -> bool:
    """Resolve L1 Polars table-data caching from explicit flag or ``FININTEL_REPO_L1_TABLE_CACHE``."""
    if explicit is not None:
        return bool(explicit)
    raw = os.getenv(REPO_L1_TABLE_CACHE_ENV, "1").strip().lower()
    return raw not in _FALSE_ENV_VALUES


def _validate_columns(
    columns: Sequence[str] | None, allowed_columns: set[str], table_name: str
) -> list[str] | None:
    if columns is None:
        return None
    if isinstance(columns, (str, bytes)):
        raise ValueError("columns must be a sequence of column names, not str/bytes.")
    col_list = list(columns)
    if not col_list:
        raise ValueError("columns must not be empty.")
    seen: set[str] = set()
    for col in col_list:
        if not isinstance(col, str) or col not in _VALIDATED_IDENTIFIERS:
            validate_sql_identifier(col, label="column")
            _VALIDATED_IDENTIFIERS.add(col)
        if col in seen:
            raise ValueError(f"Duplicate column requested: {col!r}")
        if col not in allowed_columns:
            raise ValueError(f"Unknown column {col!r} for table {table_name!r}.")
        seen.add(col)
    return col_list


def _build_where_clause(
    filters: Mapping[str, object] | None,
    allowed_columns: set[str],
    table_name: str,
) -> tuple[str, list[object], bool]:
    """Build parameterized SQL WHERE clause safely, returning ``(sql, params, force_empty)``."""
    if not filters:
        return "", [], False

    clauses: list[str] = []
    params: list[object] = []
    force_empty = False

    for col, raw_val in filters.items():
        if not isinstance(col, str) or col not in _VALIDATED_IDENTIFIERS:
            validate_sql_identifier(col, label="filter column")
            _VALIDATED_IDENTIFIERS.add(col)
        if col not in allowed_columns:
            raise ValueError(f"Unknown filter column {col!r} for table {table_name!r}.")
        qcol = f'"{col}"'

        if raw_val is None:
            clauses.append(f"{qcol} IS NULL")
            continue

        if isinstance(raw_val, FilterRange):
            if raw_val.ge is not None:
                clauses.append(f"{qcol} >= ?")
                params.append(raw_val.ge)
            if raw_val.le is not None:
                clauses.append(f"{qcol} <= ?")
                params.append(raw_val.le)
            if raw_val.gt is not None:
                clauses.append(f"{qcol} > ?")
                params.append(raw_val.gt)
            if raw_val.lt is not None:
                clauses.append(f"{qcol} < ?")
                params.append(raw_val.lt)
            continue

        # Explicitly separate str/bytes (and other scalars) from collections so
        # strings NEVER expand into `IN ('F', 'P', 'T')`.
        if isinstance(raw_val, _SCALAR_FILTER_TYPES):
            if isinstance(raw_val, float) and not math.isfinite(raw_val):
                raise ValueError(f"Filter value for {col!r} must be finite.")
            clauses.append(f"{qcol} = ?")
            params.append(raw_val)
            continue

        if isinstance(raw_val, _COLLECTION_FILTER_TYPES):
            items = list(raw_val)
            if not items:
                force_empty = True
                continue
            has_null = False
            non_null: list[object] = []
            for item in items:
                if item is None:
                    has_null = True
                elif isinstance(item, _SCALAR_FILTER_TYPES):
                    if isinstance(item, float) and not math.isfinite(item):
                        raise ValueError(f"Filter value for {col!r} must be finite.")
                    non_null.append(item)
                else:
                    raise ValueError(
                        f"Unsupported element type {type(item).__name__} in filter {col!r}."
                    )
            if isinstance(raw_val, (set, frozenset)):
                non_null = sorted(non_null, key=repr)
            if non_null and has_null:
                placeholders = ", ".join("?" for _ in non_null)
                clauses.append(f"({qcol} IN ({placeholders}) OR {qcol} IS NULL)")
                params.extend(non_null)
            elif non_null:
                placeholders = ", ".join("?" for _ in non_null)
                clauses.append(f"{qcol} IN ({placeholders})")
                params.extend(non_null)
            else:
                clauses.append(f"{qcol} IS NULL")
            continue

        raise ValueError(
            f"Unsupported filter value type {type(raw_val).__name__} for column {col!r}."
        )

    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params, force_empty


def validate_read_table_inputs(
    columns: Sequence[str] | None,
    filters: Mapping[str, object] | None,
) -> None:
    """Fail fast on malformed column or filter identifiers before any storage I/O."""
    if columns is not None:
        if isinstance(columns, (str, bytes)):
            raise ValueError(
                "columns must be a sequence of column names, not str/bytes."
            )
        col_list = list(columns)
        if not col_list:
            raise ValueError("columns must not be empty.")
        seen: set[str] = set()
        for col in col_list:
            if not isinstance(col, str) or col not in _VALIDATED_IDENTIFIERS:
                validate_sql_identifier(col, label="column")
                _VALIDATED_IDENTIFIERS.add(col)
            if col in seen:
                raise ValueError(f"Duplicate column requested: {col!r}")
            seen.add(col)
    if filters is not None:
        for col in filters:
            if not isinstance(col, str) or col not in _VALIDATED_IDENTIFIERS:
                validate_sql_identifier(col, label="filter column")
                _VALIDATED_IDENTIFIERS.add(col)


def prepare_optional_table_request(
    filename: str,
    columns: Sequence[str] | None,
    filters: Mapping[str, object] | None,
    available_columns: tuple[str, ...],
) -> PreparedTableQuery:
    """Validate requested columns/filters, allowing missing v9 TT99 diagnostic columns as NULLs."""
    allowed_set = set(available_columns)
    missing_optional: dict[str, pl.DataType] = (
        {
            col: dtype
            for col, dtype in OPTIONAL_RATIOS_ADDITIVE_COLUMNS.items()
            if col not in allowed_set
        }
        if filename == "financial_ratios.parquet"
        else {}
    )
    if not missing_optional:
        selected_cols = _validate_columns(columns, allowed_set, filename)
        _, _, force_empty = _build_where_clause(filters, allowed_set, filename)
        return PreparedTableQuery(
            requested_cols=selected_cols,
            query_cols=selected_cols,
            effective_filters=filters,
            missing_optional_dtypes={},
            force_empty=force_empty,
        )

    extended_allowed = allowed_set | set(missing_optional)
    requested_cols = _validate_columns(columns, extended_allowed, filename)

    query_cols: list[str] | None
    missing_to_pad: dict[str, pl.DataType] = {}
    if requested_cols is None:
        query_cols = None
    else:
        present_cols = [c for c in requested_cols if c in allowed_set]
        missing_to_pad = {
            c: missing_optional[c] for c in requested_cols if c in missing_optional
        }
        if present_cols:
            query_cols = present_cols
        elif available_columns:
            query_cols = [available_columns[0]]
        else:
            query_cols = None

    effective_filters: dict[str, object] | None = None
    extra_force_empty = False
    if filters:
        kept_filters: dict[str, object] = {}
        for col, raw_val in filters.items():
            if col in missing_optional:
                _build_where_clause({col: raw_val}, {col}, filename)
                if raw_val is None:
                    continue
                if isinstance(raw_val, _COLLECTION_FILTER_TYPES):
                    if any(item is None for item in raw_val):
                        continue
                    extra_force_empty = True
                    continue
                extra_force_empty = True
            else:
                kept_filters[col] = raw_val
        effective_filters = kept_filters or None

    _, _, base_force_empty = _build_where_clause(
        effective_filters, allowed_set, filename
    )
    return PreparedTableQuery(
        requested_cols=requested_cols,
        query_cols=query_cols,
        effective_filters=effective_filters,
        missing_optional_dtypes=missing_to_pad,
        force_empty=base_force_empty or extra_force_empty,
    )


def pad_missing_optional_columns(
    frame: pl.DataFrame,
    *,
    requested_cols: list[str] | None,
    missing_dtypes: Mapping[str, pl.DataType],
) -> pl.DataFrame:
    """Append requested missing v9 TT99 diagnostic columns as typed NULLs in requested order."""
    if not missing_dtypes or requested_cols is None:
        return frame
    pad_exprs = [
        pl.lit(None, dtype=dtype).alias(col) for col, dtype in missing_dtypes.items()
    ]
    return frame.with_columns(pad_exprs).select(requested_cols)


__all__ = [
    "OPTIONAL_RATIOS_ADDITIVE_COLUMNS",
    "REPO_L1_TABLE_CACHE_ENV",
    "FilterRange",
    "PreparedTableQuery",
    "_COLLECTION_FILTER_TYPES",
    "_RANGE_BOUND_TYPES",
    "_SCALAR_FILTER_TYPES",
    "_VALIDATED_IDENTIFIERS",
    "_build_where_clause",
    "_validate_columns",
    "pad_missing_optional_columns",
    "prepare_optional_table_request",
    "resolve_enable_table_data_cache",
    "validate_read_table_inputs",
]
