"""FinIntel V4 Forensic Early-Warning Investigation Agent package.

Import isolation invariant (B-11):
- This package ``__init__`` MUST remain strictly platform-only.
- NEVER import ``langgraph``, ``langchain*``, ``psycopg_pool``, or ``pymupdf``
  at package import time so ``finintel-api`` and ``finintel-alert-dispatcher``
  boot cleanly without ``--group agents``.
"""

from __future__ import annotations

__all__: list[str] = []
