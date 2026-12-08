"""Strict ``sys.meta_path`` import-isolation tests for finintel-api & alert-dispatcher (B-11).

Proves that ``finintel.serving.api``, ``finintel.agents.router``,
``finintel.agents.alert_enqueue``, and ``finintel.alerts.vps_runner`` import cleanly
when ALL ``--group agents`` packages (``langgraph``, ``langchain*``, ``psycopg_pool``,
``pymupdf``) are completely blocked in a fresh Python interpreter subprocess.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

_ISOLATION_PROBE_CODE = """
import importlib
import sys
from importlib.abc import MetaPathFinder

BLOCKED_ROOTS = frozenset({
    "langgraph",
    "langgraph_checkpoint",
    "langgraph_checkpoint_postgres",
    "langchain",
    "langchain_core",
    "langchain_google_genai",
    "langchain_openai",
    "psycopg_pool",
    "pymupdf",
    "fitz",
})


class _BlockAgentDeps(MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        root = fullname.split(".", 1)[0]
        if root in BLOCKED_ROOTS:
            raise ModuleNotFoundError(
                f"Blocked --group agents dependency in finintel-api isolation test: {fullname}",
                name=fullname,
            )
        return None


sys.meta_path.insert(0, _BlockAgentDeps())

# Negative control: blocked packages must raise ModuleNotFoundError.
for forbidden in ("langgraph", "langchain_core", "psycopg_pool", "pymupdf"):
    try:
        importlib.import_module(forbidden)
    except ModuleNotFoundError:
        pass
    else:
        raise AssertionError(f"Expected {forbidden} to be blocked by MetaPathFinder")

# Positive assertions: platform-only serving, agents API/store/enqueue, auth, and alerts modules.
REQUIRED_MODULES = (
    "finintel.domain.compliance_guard",
    "finintel.agents",
    "finintel.agents.schemas",
    "finintel.agents._store_models",
    "finintel.agents._store",
    "finintel.agents._pg_store_extras",
    "finintel.agents._pg_store",
    "finintel.agents.budget",
    "finintel.agents.router",
    "finintel.agents.alert_enqueue",
    "finintel.auth._pg_store",
    "finintel.auth.pdpl_export",
    "finintel.alerts.vps_runner",
    "finintel.serving.api",
)

for mod_name in REQUIRED_MODULES:
    importlib.import_module(mod_name)

# Verify create_app() and offline OpenAPI generation succeed without --group agents.
from finintel.serving.api import create_app

app = create_app(valkey_url=None)
openapi = app.openapi()
paths = openapi.get("paths", {})
expected_v4 = {
    "/api/v4/agents/investigations",
    "/api/v4/agents/investigations/{run_id}",
    "/api/v4/agents/investigations/{run_id}/resume",
    "/api/v4/agents/escalations",
    "/api/v4/agents/escalations/{escalation_id}",
}
missing = expected_v4 - set(paths.keys())
assert not missing, f"Missing V4 paths in OpenAPI: {missing}"
print("IMPORT_ISOLATION_OK")
"""


def test_platform_api_and_alerts_import_without_agent_dependencies() -> None:
    """Fresh Python process with ``--group agents`` blocked imports API, router & vps_runner."""
    env = os.environ.copy()
    src_path = str(REPO_ROOT / "src")
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{src_path}{os.pathsep}{existing_pp}" if existing_pp else src_path
    )

    proc = subprocess.run(
        [sys.executable, "-c", _ISOLATION_PROBE_CODE],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, (
        f"Import isolation probe failed (rc={proc.returncode}):\n"
        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    assert "IMPORT_ISOLATION_OK" in proc.stdout
