# Phase 3 execution — 2026-12-01

Contract: `tasks/plan.md`; tasks: `tasks/todo.md` T3.1–T3.5.

- User direction: proceed with Phase 3 and leave outstanding Phase 2 work untouched. Checkpoint 2 remains unchecked. Stop at Checkpoint 3.
- Work in the existing `codex/complete-phase2-postgres` checkout, preserving inherited uncommitted changes. Do not bundle inherited edits in Phase 3 commits.
- Execute tasks sequentially. Financial regression evidence uses immutable archived FHSC statements and market data; persistence and HTTP verification use Docker PostgreSQL, Valkey, and DuckLake.
- The current task specification supersedes obsolete skill instructions retaining SQLite/RAG. Missing financial information fails closed except the VAS blank-line conventions explicitly authorized by the task.
- T3.5 specifies `altman-zpp-heuristic-uncalibrated` while its criterion says no `calibrated` substring. Interpret the latter as no claim of calibration: the mandated `uncalibrated` label is retained, and calibrated probability must be null.

## T3.1

Scope: accounting intermediates, ratios, directly coupled tests and persisted borrowing-cost provenance flag.

RED: original real-data capital residual was `54242206000000.0`; blank-zero encoding lost parent equity. Both assertions failed before implementation.

GREEN (live Docker PostgreSQL/DuckLake):
```text
uv run pytest tests/unit/test_analytics_*.py -v -s
VN30 capital identity: rows=429, max_residual=0.0
Golden snapshot: issuers=13, facts=25740, ratios=429, version=2
5 passed in 8.19s
```

PowerShell passes wildcard arguments literally to pytest, so the literal command was attempted and returned `file or directory not found`; the successful equivalent explicitly expands `Get-ChildItem tests/unit/test_analytics_*.py` into pytest arguments. Use that equivalent for later wildcard commands.

The recapitalization fixture is actual HVN history (not HBC, whose selected archive did not contain the assumed recovery). A TT99 legacy fallback is a declared schema-transition scenario on unchanged historical FPT amounts; it is not represented as an actual TT99 filing. Blank VAS deferred-tax zero lines are resolved per filing before TTM, preserving the other quarters' nonzero tax. Missing current tax still yields null.

An orphan full-suite pytest process left by the interrupted Phase 2 turn was still resetting the same test databases. Its command line and PIDs were verified and only those test processes were stopped. Phase 3 DB tests now run sequentially.

The broader inherited `test_layer4_analytics.py` run reported six failures before updating changed formula expectations: four were corrected-contract expectations, two are inherited CLI/config/normalization failures belonging to the explicitly deferred earlier phases. They are not acceptance evidence and remain to be reported at the checkpoint.

## T3.2

RED: all three accounting/repricing/COGS regressions failed against the original implementation. GREEN: expanded equivalent of `uv run pytest tests/unit/test_stress_test*.py -v` → `3 passed in 2.33s` (`.phase3-t32-green.log`). `ruff check` passed; `mypy --strict src/finintel/analytics/` → `Success: no issues found in 14 source files`.

FX principal revaluation changes debt and accounting EBT; only the disclosed FX cash-interest change affects cash interest/CFO. Cash-tax sensitivity uses cash EBT, excluding unrealized principal. Missing FX disclosure under a nonzero FX shock returns null. The default floating share is actual short-term debt / total debt; explicit zero is preserved. Unknown repricing shares under a nonzero rate shock fail closed. The share is persisted and projected into serving inputs. Missing COGS under a DIO shock yields null CFO rather than treating SG&A as inventory cost.

Scoped commits: T3.1 `0f2865c`; T3.2 commit recorded in git. For schema files with inherited edits, only Phase 3 additions were staged from HEAD, preserving prior changes in the working tree.

## T3.3

RED: all four real-history debt/drift/rate/P-E assertions failed before changes. GREEN: expanded equivalent of `uv run pytest tests/unit/test_ui09b_market_valuation.py tests/unit/test_merton_dtd*.py -v` → `14 passed in 23.41s` (`.phase3-t33-final.log`). `ruff` passed; `mypy --strict` → `Success: no issues found in 15 source files`.

The live PostgreSQL/DuckLake fallback regression publishes actual FPT statements/ratios, reads only prices dated <= 2025-06-01, compares P/E to the independent daily engine, then republishes with missing disclosure evidence and verifies fail-closed behavior. Actual annual FPT P/E parity was previously wrong by up to ~1.99 due to weighted EPS vs period-end shares; both paths now use market cap / parent earnings. Canonical ratios persist parent earnings and their actual availability date, so fallback never reconstructs earnings from weighted EPS or dates from period end.

Minimum Merton history is 180 active sessions (179 valid return pairs), within a 365-day/252-session trailing window. Drift is the simple realized return without log-return annualization. Unknown ST/LT debt yields `MISSING_DEBT_DATA`; zero requires explicit amounts or an uncontradicted zero-debt declaration. Time-varying 1Y rates are backward-aligned and reported; they do not replace missing empirical drift. Naive Merton's physical drift formula remains empirical, so this auxiliary rate series is not substituted for physical drift. Existing pure-formula calendars were lengthened and their manual expected formula updated to the new contract, preserving weekend, halt, debt, share, and SHAP assertions.

## T3.4

Implemented and verified. Four regressions (no random-CV fallback, positive censoring, required Mode B cutoff, temporal Platt) were observed failing against the original code, then passed. Additional training and public-score persistence regressions run against original archived observations and Docker PostgreSQL/DuckLake.

Changes: all grouped/shuffled CV code removed; temporal folds now use observation and label maturity dates, with no replacement probabilities for unscorable early folds. Early stopping uses an earlier window; calibration starts only after those early-stopping labels have matured. Platt OOF uses purged chronological predecessor folds. An explicitly supplied validation holdout is now evaluation-only; calibration stays inside train. `TrainingResult` records both window sets and early-stopping label maturity. Published TT99 probabilities, tiers, scores and relative lifts are suppressed unless the gate explicitly permits GA. Scores persist `pd_display_suppressed`.

Mode A positives survive missing t+4 and use the actual first positive evidence date; negatives still require complete quarters. Mode B requires explicit as_of and preserves symmetric horizon maturity.

Scientific evidence from the correctness slice (not a market-wide performance benchmark): 1086 training observations, 69 positive rows, 16 positive issuers before onset filtering. OOF reliability on 81 scored observations has empirical R1→R5 rates `0%, 0%, 50%, 50%, 60%`. Actual 2025 holdout: 56 rows, 1 positive issuer; XGBoost PR-AUC `0.090909`, BSS `-1.53105`, and NON-monotone OOS tier rates. True-unseen slice: 39 rows, zero positives, so discrimination metrics are null. These small slices do not establish generalization or release readiness. Complete three-model metrics are in `.phase3-t34-real-all.log`.

The legacy ML-08 persistence tests manufactured financial statements and regulatory histories. They now read the original archive, compare case-study dates and SHAP drivers to actual evidence, and append an unchanged actual FPT 2026Q3 slice for incremental scoring. The strict exact-filing guard remains enabled; test training cutoff moves to 2025 to provide enough genuine temporal history. Insufficient early walk-forward years are explicitly recorded as skipped, as T3.4 permits. Missing confidence intervals remain null when real bootstrap evidence is insufficient, rather than fabricating intervals. No artificial R4/R5 warning is required for a company the actual model did not flag.

Final expanded equivalent of `uv run pytest tests/unit/test_ml*.py -v`: `14 passed in 64.64s (0:01:04)` (exit 0, `.phase3-t34-final.log`). `ruff check src/finintel/ml/` passed; `mypy --strict src/finintel/ml/` reported `Success: no issues found in 10 source files`. T3.4 acceptance/verification is checked.

## T3.5

Implemented and verified. Scope: shared artifact-directory config/Dagster resolver; private upload metadata/parser, scorer, response contracts, and directly coupled live tests. No schema migration is needed for declarations: dossier metadata is persisted in its existing PostgreSQL JSONB report.

T3.5 scoped verification: `6 passed in 13.80s`; real TCP HTTP E2E returned 201/200 and persisted 120 original FPT values on Docker PG/Valkey/DuckLake with unchanged public snapshot. Scoped commit `e62ca89`.

## Independent review and final fix pass

Read-only reviewer assessed all five Phase 3 commits and coupled working-tree test edits. No DB tests were run concurrently. T3.3–T3.5 verification marks were reopened during the fix pass and restored only after the final 54-test run passed. Findings resolved with RED→GREEN:

1. Missing/nonfinite MRM evidence must never produce READY_FOR_GA.
2. OOF/Platt evaluation membership must not depend on evaluation outcomes; common calibration membership must not switch based on future class counts.
3. Refresh one shared MRM report before every publishing/scoring path, persist the gate, and monitor drift using private raw predictions rather than publicly suppressed scores.
4. Reject unknown feature/label maturity at the trainer boundary, including final refit and explicit holdouts.
5. Pass the actual valuation cutoff through screener and export callers; preserve date-dependent cache isolation.
6. Keep cutoff-bounded price history until PIT alignment/expiry, and preserve shares_source.
7. P/E flags must report missing shares/overflow rather than OK with null.
8. Explicit zero FX exposure/debt/interest must retain cashflow under FX shocks; missing exposure remains unknown.
9. Validate quarterly/noncalendar upload headers and complete period boundaries; fiscal-year IDs must remain consistent across January.
10. Private receipt is availability, not exact public filing or proof of timeliness.

The reviewer declined market-wide efficacy, inherited Phase 2 issues and unrun whole-suite claims; none are being treated as validated. The mechanical checker additionally requires extracting accounting defaults to keep legacy modules within its +10 LOC ratchet; contract-authorized NCI/deferred-tax/receivable zero-line conventions need narrow guard controls, not a general waiver.


## Final task verification after review

All ten review findings were addressed in the single final fix pass; the additional unknown-bonds regression removes the remaining financial-debt zero coercion. Original archive files were not modified. Explicit zero-exposure sensitivity inputs are declared scenarios, not invented filing evidence. The old Merton ML test's random financial/target generator was replaced by original statements, market history and regulatory observations; the pure sensitivity grid is never persisted.

The HTTP regression now uses a unique snapshot per run, asserts actual Valkey `X-Cache: MISS` followed by `HIT`, checks the same historical P/E through JSON and CSV, and verifies 120 original uploaded values in PostgreSQL. It also checks private receipt has no fabricated exact-filing/timeliness evidence and the annual model guard remains active.

Commands (PowerShell wildcard expansion follows the ruling above):
```powershell
$phase3Tests = @((Get-ChildItem tests/unit/test_analytics_*.py).FullName) + @((Get-ChildItem tests/unit/test_stress_test*.py).FullName) + @('tests/unit/test_ui09b_market_valuation.py') + @((Get-ChildItem tests/unit/test_merton_dtd*.py).FullName) + @((Get-ChildItem tests/unit/test_ml*.py).FullName) + @('tests/unit/test_private_credit_phase3.py', 'tests/unit/test_phase3_review_contracts.py', 'tests/integration/test_phase3_private_credit_live.py')
uv run pytest @phase3Tests -v -s --tb=short
```
Actual output (`.phase3-task-verification-final-2.log`, exit 0):
```text
VN30 capital identity: rows=429, max_residual=0.0
Golden snapshot: issuers=13, facts=25740, ratios=429, version=2
Private E2E: HTTP 201/200, original_facts=120, real PG/Valkey/DuckLake, snapshot unchanged, annual model guard active
54 passed, 1 warning in 139.82s (0:02:19)
```

The full rerun reproduced the scientific figures reported under T3.4, including the negative OOS BSS and non-monotone OOS tiers. No predictive-quality release claim is made.

Checkpoint static/frontend gates:
```text
uv run ruff check src/
All checks passed!
uv run mypy --strict src/finintel/
Success: no issues found in 181 source files
uv run python scripts/check_constraints.py --selftest
check_constraints --selftest: PASS (all violation & control assertions verified)
uv run python scripts/check_constraints.py
check_constraints: PASS (0 floor or ratchet violations)
fnm exec --using=default -- npm.cmd --prefix frontend run check
exit 0: lint, TypeScript and Next.js production build passed
```
Frontend log: `.phase3-frontend-check.log` (existing React compiler/hooks warning). The Python warning is the existing Redis `setex` deprecation. No new suppression or test skip was introduced.

The guard permits only the three exact NCI/deferred-tax/receivable expressions mandated by T3.1; its self-test still rejects unknown cash zero-fill. Legacy-module growth was resolved by extracting directly coupled VAS helpers rather than relaxing the LOC ratchet.

Whole-repository `uv run pytest -q` completed with exit 1: `50 failed, 620 passed, 4 skipped, 200 warnings, 2 errors in 1144.63s (0:19:04)`. Checkpoint 3 remains unchecked. Phase 4 has not started. See [exact failure index and triage](phase3-checkpoint-failures.md).


Additional closure of review finding 2/4: the explicit holdout adapter still had the obsolete two-positive calibration minimum even though it is now evaluation-only. A new regression on the actual 2025 holdout (56 onset-eligible rows, one positive) reproduced `InsufficientModelData` (`.phase3-holdout-red.log`). Removed only the holdout outcome-count checks; training/calibration minimums and causal maturity guards remain. Direct execution of this pure model regression passed and confirmed identical fit/calibration parameters (`.phase3-holdout-green.log`). This direct check does not access/reset DB and ran alongside the full suite safely. T3.4 verification is reopened until the required pytest group reruns sequentially after the global session. The ongoing global session loaded code before this final holdout fix; its result will be labeled accordingly.


## Final checkpoint disposition

The final post-checkpoint rerun used the same expanded task command shown above, now including the actual sparse-holdout regression. Output (`.phase3-final-post-checkpoint.log`, exit 0):
```text
55 passed, 1 warning in 135.98s (0:02:15)
```
This includes all 15 tests in the expanded `test_ml*.py` group, the real TCP PostgreSQL/Valkey/DuckLake private-credit E2E, and the review regressions. T3.4 verification is restored to checked. T3.1–T3.5 task acceptance/verification entries are checked against their scoped evidence; neither Checkpoint 2 nor Checkpoint 3 is checked.

The full suite identified a new helper missing the repository's required source declaration. After adding the actual contract/domain references, its regression passed:
```text
uv run pytest tests/unit/test_layer4_analytics.py::test_verified_source_headers_and_eps_scaling -v --tb=short
1 passed in 0.91s
```
Final current-source checks also passed: ruff; strict mypy (181 files); constraints self-test; constraints checker (0 violations). Frontend `npm run check` had already passed and no frontend source was changed in Phase 3.

The measured whole-suite result remains `50 failed, 620 passed, 4 skipped, 200 warnings, 2 errors in 1144.63s (0:19:04)`; it was not rerun in full after the final sparse-holdout/source-header corrections. These measured totals must not be presented as a green final full suite or mechanically reduced to guessed remaining counts. [Failure index and trace-backed triage](phase3-checkpoint-failures.md) records all 52 failure/error names and distinguishes corrected-contract expectations from untriaged earlier-phase/serving/Dagster issues. The remaining suite is not certified zero-mock or release-ready.

**Checkpoint 3: NOT PASSED. Stop here. Phase 4 was not started.** Outstanding earlier-phase work remains untouched per user direction. The real-data scientific slice also does not establish predictive release quality: 2025 holdout has one positive, negative XGBoost BSS, and non-monotone OOS tier event rates. Archived source financials and existing model bundles were not rewritten or promoted for release.
