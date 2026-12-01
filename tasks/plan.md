# Implementation Plan: FinIntel Production Go-Live Remediation (Zero-RAG, 100% PostgreSQL, One-Click Docker E2E)

**Source Audit:** Multi-Role Technical & Domain Go-Live Audit (2026-11-30)  
**Task Tracker:** [`tasks/todo.md`](todo.md)  
**Target State:** Production-ready, clean, zero-mock E2E Financial Intelligence platform launched via a single `docker compose up -d --build` command.

---

## 1. Overview & Locked Decisions

This plan resolves all **12 P0 blockers** and **19 P1 gaps** identified in the multi-role audit while executing three mandatory architectural simplifications:

1. **Complete RAG Removal (BE + FE + Infra + Tests):** Remove all RAG/PDF-investigation code, `finintel_rag` database, `pgvector` dependency, `rag_query` quota/consent (`CROSS_BORDER_LLM_RAG`), and frontend RAG UI components.
2. **Complete SQLite Elimination $\rightarrow$ 100% PostgreSQL:** Eliminate `sqlite3`, `state.sqlite`, `ducklake_catalog.sqlite`, and node-local `FileLock` across the entire repository. PostgreSQL becomes the **Single Source of Truth** for pipeline state, manifest, active snapshot pointer, DuckLake catalog, Dagster storage, and application state (with `pg_advisory_lock` + Valkey for distributed locking/pacing/caching).
3. **Unified One-Click Docker Compose E2E:** Consolidate `docker-compose.yml` and `docker-compose.free.yml` into a single hardened `docker-compose.yml` (including a new `frontend/Dockerfile`, Caddy reverse proxy, API, Dagster daemon/webserver, Postgres, Valkey, automated backup, and optional observability profile). Clean up 13 stale `finintel-*` containers currently exited on the host.

---

## 2. AI Coding Agent Operating Contract (Mandatory Rules)

Every AI coding agent executing tasks from [`tasks/todo.md`](todo.md) MUST obey these non-negotiable engineering rules:

1. **Zero Mocks / Zero Fake Data on Critical Paths:**
   - Do **NOT** introduce new `InMemory*` stores, `MagicMock`, or `monkeypatch` to bypass PostgreSQL, Valkey, DuckLake, or HTTP integration.
   - All verification tests for DB, cache, API, and E2E MUST run against real local Docker `postgres:16-alpine` and `valkey:8-alpine` instances and real Parquet/DuckLake snapshots.
2. **Surgical Scope & Atomic Commits:**
   - Execute **one task at a time** in dependency order.
   - Touch ONLY the files listed in the task (plus directly coupled imports/tests). Do not refactor unrelated code.
   - After every task, run its exact **Verification** commands and paste real command output as proof before marking `[x]`.
3. **Fail-Closed Engineering (No Silent Fallbacks):**
   - Never silently coerce missing financial/debt data to `0` unless accounting-mandated (e.g., blank VAS NCI/deferred tax when parent line exists).
   - Never fall back from temporal CV to shuffled CV, from `published_at` to `period_end_date`, or from Postgres to SQLite.
4. **Code Hygiene:**
   - Zero dead code, zero unused imports, zero `# type: ignore` or `eslint-disable` added to silence errors.
   - Pass `ruff check`, `mypy --strict`, `npm run check`, and `pytest` at every checkpoint.
5. **Stop at Checkpoints:**
   - At each `Checkpoint`, verify all green gates before proceeding to the next phase.

---

## 3. Architecture Decisions & Target Topology

```mermaid
flowchart LR
    USER["Browser / B2B Client"] --> CADDY["Caddy Reverse Proxy (HTTP/TLS, 20MB /private-credit, 2MB JSON)"]
    CADDY --> FE["Next.js 16 Frontend (Standalone Docker)"]
    CADDY --> API["FastAPI + Granian (Multi-worker, DuckDB Read-Only)"]
    API --> VALKEY["Valkey 8 (Cache, Quota, Rate Limit, Host Pacing)"]
    API --> PG["PostgreSQL 16 (3 DBs: ducklake_catalog, dagster_state, finintel_app)"]
    API --> DL["DuckLake + Parquet Snapshots (Read-Only Mount / R2)"]
    DAG["Dagster Daemon + Webserver (Single Publish Path)"] --> PG
    DAG --> VALKEY
    DAG --> DL
    BACKUP["Backup Sidecar (pg_dump all 3 DBs -> R2)"] --> PG
```

### Key Architectural Decisions
- **PostgreSQL 16 (`postgres:16-alpine`) replaces `pgvector/pgvector:pg16`:** Since RAG is completely removed, `pgvector` is no longer needed. Only **3 databases** are initialized: `ducklake_catalog`, `dagster_state`, and `finintel_app` (which also hosts schema `pipeline_state` for `PostgresStateStore`).
- **Single Active Snapshot Pointer:** `public.finintel_active_snapshot` in PostgreSQL is the sole authoritative pointer. `reconcile_unpromoted_snapshots()` runs on API/Dagster startup and pre-publish (eliminating 7-day stale windows).
- **Single Publish Engine:** CLI `finintel.pipeline.cli` delegates publishing to the exact same `PipelinePublishService` used by Dagster `published_financial_marts`.
- **Docker Host Cleanup Boundary:** Cleanup targets ONLY `finintel-*` containers and `financial-intelligence_*` / `finintel-*` volumes. Unrelated `financial-distress-*` containers/volumes on the host MUST NOT be touched.

---

## 4. Phase & Dependency Index

Full task specifications (acceptance criteria, exact files, real-infra verification commands) live in [`tasks/todo.md`](todo.md).

| Phase | Goal | Tasks | Depends On |
| :--- | :--- | :--- | :--- |
| **Phase 0** | Docker host cleanup & unified one-click `docker-compose.yml` + `frontend/Dockerfile` | `T0.1` – `T0.2` | None |
| **Phase 1** | Complete RAG removal across BE, FE, DB migrations, infra & tests | `T1.1` – `T1.4` | Phase 0 |
| **Phase 2** | Complete SQLite removal $\rightarrow$ 100% PostgreSQL (`PostgresStateStore`, DuckLake PG catalog, `pg_advisory_lock`) | `T2.1` – `T2.4` | Phase 1 |
| **Phase 3** | Financial Domain (VAS TT200/TT99), Stress FX, Merton DTD, PIT Valuation, Quant ML & Private Credit fixes | `T3.1` – `T3.5` | Phase 2 |
| **Phase 4** | Security/Quota enforcement, Ops/HITL fixes, CLI/Dagster publish unification, Alert hygiene & wiring 4 orphan pipelines | `T4.1` – `T4.4` | Phase 2, Phase 3 |
| **Phase 5** | Serving concurrency, Frontend/Backend workspace & `as_of` parity, Python SDK alignment | `T5.1` – `T5.3` | Phase 3, Phase 4 |
| **Phase 6** | Full 3-DB R2 Backup & restore drill, Zero-Mock CI (live PG/Valkey/Playwright), One-Click E2E Go-Live Gate | `T6.1` – `T6.3` | Phase 5 |

---

## 5. Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| Existing local `state.sqlite` data lost during SQLite removal | Medium | Write a one-time idempotent migration CLI (`scripts/migrate_sqlite_to_pg.py`) if existing local manifest history needs import before deleting SQLite, OR re-ingest cleanly from raw CAS archive into Postgres. |
| Large test suite breaks when stripping `InMemory*` & `sqlite3` | High | Spin up real `postgres:16-alpine` + `valkey:8-alpine` via `docker compose up -d postgres valkey` as the standard `pytest` session fixture with per-test transaction rollback / schema truncation. |
| Removing RAG breaks Frontend OpenAPI generated types | Medium | Regenerate `frontend/src/types/api.generated.ts` directly from the cleaned FastAPI OpenAPI schema right after `T1.2`. |
| Changing VAS formulas (`parent_equity`, `invested_capital`, `stress_test`) alters historical snapshots | High | Rebuild a golden snapshot on real VN30 tickers and verify every accounting identity (`Invested Capital == Net Debt + Equity`, DuPont residual `< 1e-9`) via automated real-data assertions. |

---

## 6. Parallelization Opportunities (For Multi-Agent Execution)

- **Must be Sequential:** `Phase 0` $\rightarrow$ `Phase 1` $\rightarrow$ `Phase 2` (foundational infra, deletion, and persistence migration).
- **Safe to Parallelize after Checkpoint 2:**
  - Stream A: `Phase 3` (`T3.1`–`T3.5` Analytics, Valuation, ML, Private Credit)
  - Stream B: `T4.1`–`T4.2` (Security, Quota, Ops, HITL)
- **Safe to Parallelize after Checkpoint 4:**
  - `T5.1` (Serving concurrency), `T5.2` (Frontend fixes), `T5.3` (Python SDK).
