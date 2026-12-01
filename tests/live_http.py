"""Real subprocess HTTP serving for tests over Docker-backed repositories."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import httpx


@contextmanager
def live_api(
    data_root: Path,
    *,
    backend: Literal["parquet", "ducklake"] = "ducklake",
    valkey_url: str | None = None,
) -> Iterator[httpx.Client]:
    """Start the actual FastAPI app, preserving live PG and Valkey connections."""
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join((str(root / "src"), str(root)))
    env["FININTEL_OTEL_ENABLED"] = "0"
    env.pop("PROMETHEUS_MULTIPROC_DIR", None)
    env.pop("prometheus_multiproc_dir", None)
    code = """
import sys
from pathlib import Path
import uvicorn
from finintel.serving.api import create_app
from finintel.storage.repository import ParquetRepository
repo = ParquetRepository(data_root=Path(sys.argv[1]), backend=sys.argv[2])
app = create_app(data_root=Path(sys.argv[1]), repository=repo, valkey_url=sys.argv[3])
uvicorn.run(app, host='127.0.0.1', port=int(sys.argv[4]), log_level='warning')
"""
    url = valkey_url if valkey_url is not None else env["FININTEL_VALKEY_URL"]
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-c", code, str(data_root), backend, url, str(port)],
            cwd=root,
            env=env,
            stdout=log,
            stderr=log,
        )
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=20
            ) as client:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(
                            f"Actual API process exited: {process.returncode}"
                        )
                    try:
                        if client.get("/health/live", timeout=1).status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                else:
                    raise TimeoutError("Actual API process did not become live.")
                yield client
        except BaseException as exc:
            log.seek(0)
            exc.add_note(f"Actual Uvicorn output:\n{log.read()[-8000:]}")
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
