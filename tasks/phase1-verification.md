# T1.4 / Checkpoint 1 — verification, 2026-12-01

Contract: `tasks/plan.md`. Resume at T1.4, the first unchecked task in `tasks/todo.md`. Later checked tasks do not satisfy this missing prerequisite. Stop at Checkpoint 1.

## Scope

Only this session's changes are described here; the existing checkout contains extensive changes from earlier work.

- `tests/unit/test_arch05_observability.py`: replace removed Documents route normalization examples with current Company routes; remove the synthetic HTTP endpoint that fabricated Valkey HIT/MISS headers.
- `tests/unit/test_layer5_fastapi_serving_v2_extensions.py`: assert the current filings route and absence of Documents routes. Route introspection no longer constructs an unnecessary synthetic financial snapshot.
- `tests/integration/test_end_to_end_slice.py`: preserve RED/latency/in-progress/cache outcome metric coverage on the existing real six-stage archived-FPT integration. Also assert absent Documents routes in live OpenAPI and actual HTTP 404 responses. Run the actual Uvicorn app in a subprocess so telemetry is configured before import; no DB, cache, or HTTP object is replaced.

No production API, schema, dependency, or financial formula changes. No source archive writes or Docker teardown. Pre-edit copies of the three tests are retained in `.superpowers/sdd/plan/t14-before-*.py`.

## Live infrastructure and provenance

Commands: `docker compose ps`, `docker compose exec -T postgres psql -U finintel -d postgres -c 'SELECT version();'`, `docker compose exec -T valkey valkey-cli INFO server`, and `docker compose exec -T valkey valkey-cli PING`.

Actual output: PostgreSQL **16.16**, Valkey **8.1.12**, **PONG**. The integration reads original FHSC archive bytes from `data/universe_600_800`, verifies their hashes, and writes only to temporary directories and dedicated PostgreSQL test databases. The isolated diagnostic launcher uses separate `finintel_authority_*_test` databases while the full diagnostic suite uses the standard `*_test` databases.

The existing full suite still contains synthetic financial fixtures, in-memory cache stubs, and HTTP substitutes. Its result is diagnostic coverage, **not zero-mock critical-path acceptance evidence**. The live six-stage test supplies the real critical-path evidence for this task.

## T1.4 residue scan

```powershell
rg -n -i 'rag_query|finintel_rag|DocumentInvestigationPanel|curated_pdf_rag|CROSS_BORDER_LLM_RAG' src/ frontend/src/ config/ tests/
```

Actual output: empty; `rg` exit **1** means no matches. Evidence: `.superpowers/sdd/plan/t14-rag-search.log`.

## Real pipeline, HTTP, cache, and removed routes

```powershell
uv run --no-sync python .superpowers/sdd/plan/run_tests.py -q -s tests/integration/test_end_to_end_slice.py::test_full_end_to_end_6_stage_pipeline_and_lineage_traceability
```

Actual initial result:

```text
Real FPT: 45 filings, 6 stages, snapshot=snap_20261201T032313Z_6cc5c51f-d6a7-44ea-8de6-, HTTP=200, cache=HIT
1 passed, 1 warning in 25.01s
```

The test verifies persisted DuckLake financial data, real PostgreSQL pipeline state, real Valkey response bytes, MISS then HIT, exact RED/cache metrics, OpenAPI route removal, and HTTP 404 for both removed endpoints. Evidence: `.superpowers/sdd/plan/t14-live-e2e.log`.

Route and metric-name checks: `8 passed, 11 deselected, 1 warning in 6.92s`; `.superpowers/sdd/plan/t14-route-contract.log`. Deselection is the explicit scope of that targeted run, not acceptance for the full suite.

Independent review found missing telemetry environment isolation. With `FININTEL_METRICS_ENABLED=0`, the real test reproduced `/metrics` 404: `1 failed, 1 warning in 27.77s`. An initial environment-only fix passed that case, but a second actual run with `PROMETHEUS_MULTIPROC_DIR` configured before Python startup exposed Prometheus's import-time mmap selection: `TypeError: expected str, bytes or os.PathLike object, not NoneType`, `1 failed in 29.19s`.

The final fix launches the real Uvicorn application in a subprocess with telemetry enabled and both uppercase/legacy lowercase multiprocess variables removed **before imports**. The child inherits the dedicated PostgreSQL DSNs and real Valkey URL and points at the actual freshly published temporary DuckLake snapshot. Readiness polls the actual health endpoint; cleanup terminates/waits and escalates to kill only after a timeout. No monkeypatch or substitute server/client is used. The reviewer examined this final correction with no further findings.

Final verification under host metrics disabled and multiprocess directory configured, after scoped typing cleanup:

```text
Real FPT: 45 filings, 6 stages, snapshot=snap_20261201T034059Z_4339cfd5-ad53-4bd4-8250-, HTTP=200, cache=HIT
1 passed in 30.99s
```

Evidence: `.superpowers/sdd/plan/t14-review-env-red.log`, `.superpowers/sdd/plan/t14-review-env-green.log`, `.superpowers/sdd/plan/t14-review-multiproc.log`, `.superpowers/sdd/plan/t14-review-multiproc-green.log`, `.superpowers/sdd/plan/t14-live-final.log`.

## Frontend gates

```powershell
fnm exec --using=default -- npm.cmd --prefix frontend run test:unit
fnm exec --using=default -- npm.cmd --prefix frontend run check
```

Actual results:

```text
Test Files  28 passed (28)
Tests       151 passed (151)
Duration    10.16s
```

`npm run check` exit **0**: ESLint, TypeScript, and production Webpack build passed; all 16 static pages generated. One existing TanStack `react-hooks/incompatible-library` warning remains (zero lint errors). Logs: `.superpowers/sdd/plan/checkpoint1-frontend-unit.log`, `.superpowers/sdd/plan/checkpoint1-frontend-check.log`.

## Python static gates

```powershell
uv run --no-sync ruff check src scripts tests
uv run --no-sync ruff format --check src scripts tests
uv run --no-sync python scripts/check_constraints.py
uv run --no-sync mypy --strict src/finintel/
```

Actual results: **All checks passed!**, **266 files already formatted**, **check_constraints: PASS (0 floor or ratchet violations)**, **Success: no issues found in 184 source files**; all exit **0**. Logs: `.superpowers/sdd/plan/checkpoint1-{ruff,format,constraints,mypy}.log`.

Scoped typing of all three changed tests also passes: `uv run --no-sync mypy --strict tests/integration/test_end_to_end_slice.py tests/unit/test_arch05_observability.py tests/unit/test_layer5_fastapi_serving_v2_extensions.py` → **Success: no issues found in 3 source files** (exit 0). Archive digest and actual Valkey payload types are asserted explicitly; no ignores were added. Evidence: `.superpowers/sdd/plan/t14-mypy-scoped.log`.

Expanded repository skill gate:

```powershell
uv run --no-sync mypy --strict src/finintel scripts/spike_vnstock6.py scripts/spike_option_b.py tests/unit
```

Actual result: **Found 40 errors in 8 files (checked 247 source files)**, exit **1**. Errors include obsolete PIT fallback expectations, a removed pipeline lock attribute, missing ML test annotations, Polars row scalar narrowing, and missing openpyxl typing. This is a failed gate; it is not resolved by the passing production-source-only check. Evidence: `.superpowers/sdd/plan/checkpoint1-mypy-full.log`.

## Full pytest gate

Command: `uv run pytest -q`; raw output: `.superpowers/sdd/plan/checkpoint1-pytest.log`.

Actual output, exit **1**:

```text
44 failed, 644 passed, 4 skipped, 233 warnings, 2 errors in 1484.50s (0:24:44)
```

This diagnostic run started and collected modules **before** this session's focused cleanup. It therefore still reports the three removed Documents-normalization cases and the old Documents OpenAPI assertions. The changed route/normalization checks have a separate fresh run (8 passed), and the final real E2E has a separate fresh run (1 passed). **No failed cases have been subtracted from the measured totals, and no green full-suite rerun is claimed.**

The failures also include cache rollover, observability infrastructure expectations, Dagster scheduling/materialization, analytics CLI, stress/PIT/ML expectations, serving concurrency/security/exports/overlays, and TT99 MRM. Two setup errors remain in `test_serving_api.py`. These are not all root-caused by this task, and are not collectively labeled pre-existing or harmless. The four skipped tests and existing synthetic/stub-based tests do not establish zero-mock acceptance. OTel exports to an absent local collector also logged connection/timeout errors.

## Checkpoint decision

**T1.4 and Checkpoint 1 remain unchecked.** Full pytest and expanded typing gates failed; no later phase is executed in this run. No acceptance guard or test skip was added to turn these failures green. The independent reviewer approved only this session's three-file test delta, not the entire inherited branch.


## Exact full-suite failing/error test index

```text
FAILED tests/unit/test_arch02_cache_hygiene.py::test_l1b_all_10_caches_evict_stale_snapshot_on_rollover_and_preserve_other_roots
FAILED tests/unit/test_arch02_cache_hygiene.py::test_l1b_ducklake_rollover_eviction_real_store
FAILED tests/unit/test_arch05_observability.py::test_normalize_metric_path_collapses_companies_and_documents_tickers[/api/v2/documents/VNM/investigate-/api/v2/documents/{ticker}/investigate]
FAILED tests/unit/test_arch05_observability.py::test_normalize_metric_path_collapses_companies_and_documents_tickers[/api/v2/documents/HPG-/api/v2/documents/{ticker}]
FAILED tests/unit/test_arch05_observability.py::test_normalize_metric_path_collapses_companies_and_documents_tickers[/api/v2/documents/MWG/filings-/api/v2/documents/{ticker}/filings]
FAILED tests/unit/test_arch05_observability.py::test_observability_config_files_are_valid_and_complete
FAILED tests/unit/test_arch06_automation.py::test_ml_cadence_decoupled_retrain_vs_incremental_scoring
FAILED tests/unit/test_arch06_automation.py::test_published_financial_marts_auto_sync_never_wipes_ml_scores
FAILED tests/unit/test_infra_serving_redteam.py::test_p1_5_boot_guard_warns_loudly_when_active_snapshot_is_empty
FAILED tests/unit/test_layer4_analytics.py::test_analytics_cli_outputs_publishable_parquet_tables
FAILED tests/unit/test_layer4_forensic_and_stress.py::test_stress_test_def01_def05_risk01_dso_dio_cogs_clamp_and_regime_guards
FAILED tests/unit/test_layer4_ml.py::test_build_ml_artifacts_scores_tt200_and_tt99_quarters_while_keeping_annual_classical_only
FAILED tests/unit/test_layer4_ml_supervised.py::test_target_uses_latest_delayed_filing_as_label_availability
FAILED tests/unit/test_layer4_ml_supervised.py::test_target_invalidates_missing_quarter_and_honors_corporate_only
FAILED tests/unit/test_layer4_ml_supervised.py::test_fitted_model_respects_interest_and_roa_monotonicity
FAILED tests/unit/test_layer4_ml_supervised.py::test_treeshap_additivity_original_feature_names_and_per_period_peer_medians
FAILED tests/unit/test_layer4_ml_supervised.py::test_ml_pipeline_guardrails_and_publishable_ml_scores_snapshot
FAILED tests/unit/test_layer4_ml_supervised.py::test_calibration_rejects_single_positive_validation_sample
FAILED tests/unit/test_layer4_ml_supervised.py::test_margin_platt_calibrator_oof_raw_margin_single_group_fallback_and_min_positive_issuers
FAILED tests/unit/test_layer4_ml_supervised.py::test_mode_b_regulatory_distress_offline_contract_delisting_and_right_censoring
FAILED tests/unit/test_layer4_ml_supervised.py::test_treeshap_waterfall_other_features_delta_and_vietnamese_display_names
FAILED tests/unit/test_layer4_ml_supervised.py::test_ml04_gate_ml2_symmetric_censoring_continuous_state_first_onset_and_zero_ttm_overlap
FAILED tests/unit/test_layer4_ml_supervised.py::test_ml06_two_way_purged_oof_fair_three_model_calibration_bss_unseen_bootstrap_and_psi
FAILED tests/unit/test_layer4_ml_supervised.py::test_ml07a_credit_risk_triad_ttc_tiers_pit_percentile_lift_and_reliability
FAILED tests/unit/test_layer4_ml_supervised.py::test_p1_1_explain_float32_tolerance_and_two_way_incremental
FAILED tests/unit/test_layer5_fastapi_serving.py::test_20_threads_200_concurrent_requests_and_shutdown_close
FAILED tests/unit/test_layer5_fastapi_serving.py::test_security_cors_defaults_semaphore_and_error_sanitization
FAILED tests/unit/test_layer5_fastapi_serving_v2_extensions.py::test_v2_routes_are_sync_and_v1_route_count_preserved
FAILED tests/unit/test_market_valuation_pit.py::test_p2_6_model_markers_per_row_date_basis_pit_vs_fallback
FAILED tests/unit/test_option_b_dagster.py::test_dagster_yaml_storage_location_and_concurrency_pools
FAILED tests/unit/test_option_b_dagster.py::test_end_to_end_materialize_3_partitions_mock_fhsc_and_disclosures
FAILED tests/unit/test_option_b_dagster.py::test_raw_fhsc_filings_fail_fast_preserves_prior_partition_materializations
FAILED tests/unit/test_option_b_dagster.py::test_blocking_checks_and_pre_publish_audit_protect_active_snapshot
FAILED tests/unit/test_option_b_dagster.py::test_lakehouse_maintenance_job_respects_pipeline_lock_and_preserves_active_files
FAILED tests/unit/test_option_b_dagster.py::test_task06_extension_port_schedules_and_docker_daemon_readonly_webserver
FAILED tests/unit/test_option_b_incremental_transform.py::test_ml_disabled_vs_enabled_guardrails_and_pit_artifacts
FAILED tests/unit/test_phase2_audit_remediation.py::test_d3_annual_broad_coverage_filtering
FAILED tests/unit/test_phase2_audit_remediation.py::test_d8_near_zero_denominator_guards_layer4_and_layer5
FAILED tests/unit/test_serving_latency_budget.py::test_composite_etag_freshness_dtd_query_guard_and_sanitizer
FAILED tests/unit/test_ui05_screener_export.py::test_v1_screener_export_full_dataset_bom_headers_and_etag
FAILED tests/unit/test_ui05_screener_export.py::test_v1_screener_export_filter_sort_parity_and_formula_injection
FAILED tests/unit/test_ui09b_serving_overlay.py::test_v2_market_overlay_real_fpt_and_hbc
FAILED tests/unit/test_v3_compliance_mrm.py::test_tt99_mrm_gate_verdicts_boundaries_and_nan_inf_guard
FAILED tests/unit/test_v3_fx_stress_bonds.py::test_fx_stress_test_zero_regression_exact_math_and_null_preservation
ERROR tests/unit/test_serving_api.py::test_v2_meta_model_card_valkey_etag_lineage_and_metadata_independence
ERROR tests/unit/test_serving_api.py::test_stress_test_tickers_filter_single_watchlist_nonexistent_and_backward_compat
```

## Continuation — final-source verification, 12:37 Asia/Saigon

Earlier stop-at-checkpoint notes above are historical. The user requested continued sequential execution and root-cause repairs; checkpoint prerequisites remain binding.

Exact `uv run pytest -q`, collected from source frozen at 12:06, completed with:

```text
FAILED tests/unit/test_layer5_fastapi_serving.py::test_security_cors_defaults_semaphore_and_error_sanitization
1 failed, 690 passed, 4 skipped, 228 warnings in 1643.57s (0:27:23)
```

Raw log: `.superpowers/sdd/plan/resume-pytest-reviewed-final.log`. This is a regression result, not a zero-mock certification of inherited critical-path tests. The four skips are empirical opt-in cases, not newly introduced skips.

The remaining failure expected 500 after replacing a query method but received a cached 200. Replaced only that test function with original FPT/CMG data, real PostgreSQL/DuckLake/Valkey and Uvicorn TCP HTTP. It holds the actual semaphore for 503, closes the actual owned connection for 500, and temporarily withholds/restores copied DuckLake issuer files for 422/recovery200. CORS and 404 guards remain. No production code changes for this correction. Reviewer flagged unscoped `FLUSHDB` calls; all were removed, with UUID snapshot ownership providing isolation. No query or HTTP replacement remains in the corrected function.

```text
uv run pytest -q tests/unit/test_layer5_fastapi_serving.py::test_security_cors_defaults_semaphore_and_error_sanitization
1 passed, 2 warnings in 11.55s

uv run ruff check src scripts tests sdk/python
All checks passed!
uv run ruff format --check src scripts tests sdk/python
274 files already formatted
uv run python scripts/check_constraints.py --selftest
check_constraints --selftest: PASS (all violation & control assertions verified)
uv run python scripts/check_constraints.py
check_constraints: PASS (0 floor or ratchet violations)
```

Expanded strict mypy passed 251 source files before removal of the redundant Redis client; final scoped mypy of the changed test also passed. Frontend source unchanged: prior 151 unit tests and lint/typecheck/build remain green evidence for that source. Four source archive checksums were compared at 12:12: 4/4 unchanged, 39,279,247 bytes.

Fresh exact full suite started 12:37, log `resume-pytest-sanitizer-final.log`. **T1.4 and Checkpoint 1 remain unchecked pending this result.** Detailed six-phase audit and later production/CI gaps: `tasks/go-live-status-2026-12-01.md`.
