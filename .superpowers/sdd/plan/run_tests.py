"""Run diagnostics in isolated Docker PostgreSQL test databases."""

import importlib.util
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / "src"))
sys.path.insert(0, str(root))
import pytest

def main():
    spec = importlib.util.spec_from_file_location("live_setup", root / "tests/conftest.py")
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    for key, name in (
        ("APP", "finintel_authority_app_test"),
        ("DUCKLAKE", "finintel_authority_lake_test"),
        ("DAGSTER", "finintel_authority_dagster_test"),
    ):
        os.environ[f"FININTEL_TEST_{key}_PG_DSN"] = setup._build_test_pg_dsn(name)
    raise SystemExit(pytest.main(sys.argv[1:]))


if __name__ == "__main__":
    main()
