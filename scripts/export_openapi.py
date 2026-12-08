"""Offline OpenAPI 3.1 schema exporter for FinIntel Web & Mobile TypeScript codegen.

Exports ``app.openapi()`` purely in memory without connecting to PostgreSQL,
Valkey, or DuckLake (Spec v3 B-12).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path


def _ensure_src_on_path() -> None:
    src_dir = str(Path(__file__).resolve().parent.parent / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)


def export_openapi_schema(*, output_path: Path | None = None) -> dict[str, object]:
    """Generate the FinIntel FastAPI OpenAPI document offline and optionally write JSON."""
    _ensure_src_on_path()
    from finintel.serving.api import create_app

    api = create_app(valkey_url=None)
    schema = api.openapi()
    rendered = json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return dict(schema)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export FinIntel FastAPI OpenAPI JSON offline (zero DB/Valkey)."
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="Optional file path to write OpenAPI JSON (prints to stdout when omitted).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    export_openapi_schema(output_path=args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
