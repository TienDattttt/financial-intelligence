# Phase 2 continuation — 2026-12-01

Contract: `tasks/plan.md`; task specification: `tasks/todo.md`.

## Scope and rulings

- Continue the existing uncommitted implementation on `codex/complete-phase2-postgres`; preserve all inherited changes. Do not commit inherited Phase 0/1/2 changes as if they were independently verified.
- The current plan supersedes older architecture skills that retain SQLite or RAG.
- Audit existing T2.1–T2.3 claims before completing T2.4. Use Docker PostgreSQL 16, Valkey 8, and archived financial data. No manufactured financial inputs qualify as E2E evidence.
- Only change Phase 2 modules/scripts and directly coupled tests, plus this evidence ledger and task status corrections.
- Stop at Checkpoint 2; do not start Phase 3.

## Initial observations

- PostgreSQL and Valkey: healthy (`docker compose ps`).
- `uv run ruff check src/`: `All checks passed!`.
- `uv run mypy --strict src/finintel/`: `Success: no issues found in 180 source files`.
- `uv run pytest tests/integration/test_postgres_state_store.py -v`: `5 passed in 7.52s` (live Docker DB, two-process contention and pacing).
- Frontend `npm run test:unit`: `27 passed`, `147 passed`, 25.21s.
- Collection baseline: `629 tests collected, 1 error in 13.52s`; `test_layer2_batch_incremental.py` imports the removed `MANIFEST_SCHEMA`.
- Source/config scan: one forbidden reference in a migration comment. Test/script scan: 38 test files and 2 legacy scripts still reference the old persistence implementation.
- RAG scan: one forbidden reference in `test_v3_fair_use_quota.py`.
- The inherited `test_end_to_end_slice.py` manufactures financial values. Its historical green result does not meet the current real-data contract.

## Work sequence

1. Audit live state/publish/reconciliation and capture any failing invariants.
2. Repair Phase 2 production defects and migrate coupled tests/scripts without persistence fallbacks.
3. Replace E2E fixture with archived real filings, verify six stages, DuckLake, real HTTP serving and Valkey.
4. Run exact task commands and checkpoint gates; record output and mark only proven acceptance criteria.

## Final evidence

In progress; no checkpoint completion claimed.

### Continuation decisions and changes

- Reproduced an authority defect with real FPT facts: startup replaced a valid public pointer selecting a retained older snapshot with a newer pipeline journal entry. The new regression failed before the fix and passed afterwards.
- The valid public pointer now governs reconciliation. The application journal is synchronized to it; maintenance reconciles first and no longer contains a competing pointer overwrite. An invalid/missing DuckLake version fails closed. A public pointer with missing application run history also fails closed without inventing history; catalog-backed reads remain intact. Restore orchestration must restore the databases consistently.
- Added real process-death verification: a PostgreSQL trigger blocks promotion only after DuckLake commits, the test kills the owning publisher process, and eight readers retain the previous real financial slice both during the blocked publish and after process death. The two snapshots contain different real archive slices, so reading HEAD would fail the assertions.
- Migrated `StateStore` roots and removed obsolete local catalog keyword arguments in 33 coupled test modules. Migrated remaining SQL placeholders, boolean assignments, PostgreSQL trigger names, Dagster configuration assertions, and real advisory-lock checks.
- Retired `scripts/migrate_universe_to_v2.py` and `scripts/expand_universe_ml03b.py` under T2.4's explicit delete/migrate allowance. Deleted only test functions solely exercising those retired one-off script APIs; active ingestion, ML, publication, and concurrency tests remain.
- Replaced the manufactured `test_end_to_end_slice.py` inputs with original FPT/VNM CAS bytes and original published metadata. Both byte and canonical hashes are checked. The negative case uses an incomplete set of unchanged real statements, rather than fabricating financial values.
- Test database setup now validates three distinct `_test` database names before destructive fixture operations, creates the configured names, and resets the actual state schema between tests. This prevents a schema-mutating test from corrupting all subsequent tests. Dagster uses the configured test database name.
- Watermark recreation seeds its initial revision from the actual existing manifest row count; the migration and runtime DDL agree.
- The mechanical guard recognizes only the seven test-file deletions explicitly authorized by T1.4. Its ordinary unauthorized-deletion checks and self-tests still run.

### Measured outputs

- Initial full suite after fixing collection: `166 failed, 433 passed, 4 skipped, 33 errors in 1236.41s`. This is a regression diagnostic of inherited tests, not zero-mock acceptance evidence.
- First migrated ingestion/normalization/storage/pacing group: `23 failed, 152 passed in 168.04s`.
- Second migrated group: `3 failed, 172 passed in 132.19s`. Remaining failures were the old trigger name and two filesystem fallback assumptions; fixes are under verification.
- `uv run pytest tests/integration/test_end_to_end_slice.py -v`: `2 passed, 1 warning in 14.94s`, using real Docker PostgreSQL/DuckLake/Valkey and real TCP HTTP.
- Real E2E success output: `Real FPT: 45 filings, 6 stages, ... HTTP=200, cache=HIT`; direct Valkey inspection also verifies response persistence.
- Authority/crash verification plus existing updated maintenance test: `5 passed, 1 warning in 32.65s` before the final cleanup of the redundant maintenance block.
- `rg -i "sqlite3|state\\.sqlite|ducklake_catalog\\.sqlite|\\.sqlite" src/ config/ tests/ scripts/`: `0 matches`.
- `uv run ruff check src/ tests/`: `All checks passed!`.
- `uv run mypy --strict src/finintel/`: `Success: no issues found in 180 source files`.
- `uv run python scripts/check_constraints.py --selftest`: `PASS (all violation & control assertions verified)`.
- `uv run python scripts/check_constraints.py`: `PASS (0 floor or ratchet violations)`.
- Frontend `npm run check`: lint/typecheck/build exit 0 (one existing React compiler warning). Frontend unit tests: `27 passed`, `147 passed`.

Full current regression gates and final review remain pending. Do not mark T2.4 or Checkpoint 2 complete yet.
