# Checkpoint 3 — whole-repository failure evidence

Command: `uv run pytest -q` (exit 1). Real Docker PostgreSQL / Valkey fixtures; no concurrent pytest sessions.

Actual output:
```text
50 failed, 620 passed, 4 skipped, 200 warnings, 2 errors in 1144.63s (0:19:04)
```

This run loaded modules before the final sparse-holdout adapter fix. Its source-header failure was then corrected by adding the required `Verified Sources:` declaration to the newly extracted VAS helper. The final Phase 3 suite and the source-header regression are rerun separately afterward; this document does not claim a green full-suite rerun or subtract fixed cases from the measured totals.

Traceback findings confirmed during triage:

- The new VAS helper lacked the mandatory source header. This is a Phase 3 regression and was fixed.
- Legacy stress tests still expect FX principal loss to double cash borrowing cost, or expect a non-null rate shock without floating-debt evidence. Those expectations conflict with T3.2; the new real-data identity checks cover the corrected behavior.
- Legacy target tests still expect an incomplete positive horizon to be null and use the last negative-quarter disclosure to delay a known positive. Those expectations conflict with T3.4.
- Several ML fixtures lack required label maturity or sufficient purged temporal history. They now fail closed instead of using shuffled CV. The old explicit-holdout test also assumes calibration uses that holdout; the new actual sparse-holdout regression verifies evaluation-only behavior.
- The old MRM boundary test expects READY_FOR_GA with missing/nonfinite evidence. The updated gate deliberately returns DRIFT_BREACH.
- Legacy PIT/serving fixtures still expect absent disclosure/debt evidence to produce public values, and some route checks still require removed document/RAG routes. These are not passing acceptance evidence.
- Remaining failures include snapshot/cache-root assumptions, observability configuration, Dagster/SQL row handling, public route/export behavior, and private-score training fixtures. They have not all been root-caused or migrated; they must not be collectively labeled inherited Phase 2 failures.

No weakened guard, synthetic replacement DB dataset, skipped regression, or mock service was added to turn these gates green. The inherited pagination-adapter unit scenarios in the wildcard ML group are diagnostic coverage, not evidence for live external-provider API correctness. Phase 3 persistence/API acceptance uses the dedicated real archive / live PostgreSQL / Valkey / DuckLake tests.

Exact failing/error test index from the measured run:
```text
FAILED tests/integration/test_option_b_e2e_platform.py::test_suite1_happy_path_full_stack_all_10_routes_gc_and_rollback
FAILED tests/integration/test_option_b_e2e_platform.py::test_suite3_mode_b_regulatory_distress_offline_contract_e2e
FAILED tests/unit/test_arch02_cache_hygiene.py::test_l1b_all_10_caches_evict_stale_snapshot_on_rollover_and_preserve_other_roots
FAILED tests/unit/test_arch02_cache_hygiene.py::test_l1b_ducklake_rollover_eviction_real_store
FAILED tests/unit/test_arch05_observability.py::test_normalize_metric_path_collapses_companies_and_documents_tickers[/api/v2/documents/VNM/investigate-/api/v2/documents/{ticker}/investigate]
FAILED tests/unit/test_arch05_observability.py::test_normalize_metric_path_collapses_companies_and_documents_tickers[/api/v2/documents/HPG-/api/v2/documents/{ticker}]
FAILED tests/unit/test_arch05_observability.py::test_normalize_metric_path_collapses_companies_and_documents_tickers[/api/v2/documents/MWG/filings-/api/v2/documents/{ticker}/filings]
FAILED tests/unit/test_arch05_observability.py::test_observability_config_files_are_valid_and_complete
FAILED tests/unit/test_arch06_automation.py::test_ml_cadence_decoupled_retrain_vs_incremental_scoring
FAILED tests/unit/test_arch06_automation.py::test_published_financial_marts_auto_sync_never_wipes_ml_scores
FAILED tests/unit/test_infra_serving_redteam.py::test_p1_5_boot_guard_warns_loudly_when_active_snapshot_is_empty
FAILED tests/unit/test_layer4_analytics.py::test_verified_source_headers_and_eps_scaling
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
FAILED tests/unit/test_layer5_fastapi_serving.py::test_all_10_routes_etag_304_and_38_lineage_cards
FAILED tests/unit/test_layer5_fastapi_serving.py::test_20_threads_200_concurrent_requests_and_shutdown_close
FAILED tests/unit/test_layer5_fastapi_serving.py::test_security_cors_defaults_semaphore_and_error_sanitization
FAILED tests/unit/test_layer5_fastapi_serving.py::test_sector_risk_summary_high_red_flag_count_matches_screener_min_2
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
FAILED tests/unit/test_v3_b2b_api.py::test_b2b_api_lifecycle_raw_gate_revoke_and_rate_limit
FAILED tests/unit/test_v3_compliance_mrm.py::test_tt99_mrm_gate_verdicts_boundaries_and_nan_inf_guard
FAILED tests/unit/test_v3_fx_stress_bonds.py::test_fx_stress_test_zero_regression_exact_math_and_null_preservation
FAILED tests/unit/test_v3_private_hitl.py::test_private_credit_scoring_with_real_training_result_handles_null_market_features
ERROR tests/unit/test_serving_api.py::test_v2_meta_model_card_valkey_etag_lineage_and_metadata_independence
ERROR tests/unit/test_serving_api.py::test_stress_test_tickers_filter_single_watchlist_nonexistent_and_backward_compat
```

Raw local output: `.phase3-checkpoint-pytest.log`. Checkpoint 3 remains unchecked; Phase 4 has not started.
