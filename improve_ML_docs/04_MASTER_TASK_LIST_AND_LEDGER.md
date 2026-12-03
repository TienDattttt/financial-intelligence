# Master Task List & Persistent Orchestration Ledger (`improve_ML_docs`)

> **Identity:** `# SDD Ledger — Spec: improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md`  
> **Total Tasks:** `34` (`T0.1`–`T0.6`, `T1.1`–`T1.5`, `T2.1`–`T2.6`, `T3.1`–`T3.6`, `T4.1`–`T4.5`, `T5.1`–`T5.6`)  
> **Recovery Law:** Ngữ cảnh hội thoại có thể bị nén (compaction), còn file sổ cái này và `git log` là **nguồn chân lý bền vững**. Sau mỗi Task, Coordinator bắt buộc cập nhật bảng trạng thái và ghi log commit / debate / ruling vào Phần 2 dưới đây.

---

## 1. Danh mục 34 Tasks & Ma trận phụ thuộc

| Task ID | Module | Plan | Mô tả ngắn | Phụ thuộc | Model Tier gợi ý | Lệnh Verify nhanh | Trạng thái |
|---|---|---|---|---|---|---|---|
| **T0.1** | `ml-p0-integrity` | `PLAN_01` | Vá P0 crash `stopping_folds[:1]` trên block đầu toàn NULL + smoke 5/5 năm | — | Standard/Pro | `pytest tests/unit/test_ml_phase3_contracts.py tests/unit/test_layer4_ml_supervised.py -v` | `[x] COMPLETE` |
| **T0.2** | `ml-p0-integrity` | `PLAN_01` | Vá B-08: hợp nhất WF roles trong `incremental.py`, thêm `run_id` vào `ML_SCORES_SCHEMA` + guard | `T0.1` | Standard/Pro | `pytest tests/unit/test_ml08_model_card.py tests/unit/test_option_b_incremental_transform.py -v` | `[x] COMPLETE` |
| **T0.3** | `ml-p0-integrity` | `PLAN_01` | Vá B-03: `cluster_bootstrap_metrics` hỗ trợ vector ngưỡng $\tau_i$ + xuất `ci95["f2_score"]` | `T0.1` | Standard | `pytest tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T0.4** | `ml-p0-integrity` | `PLAN_01` | Vá bug `incremental.py:1399` mutate `artifact.training.tt99_mrm_gate` trên subset | `T0.2` | Flash/Mid | `pytest tests/unit/test_option_b_incremental_transform.py -v` | `[ ] PENDING` |
| **T0.5** | `ml-p0-integrity` | `PLAN_01` | Bump `MODEL_VERSION = "xgboost-layer4b-v3"`, đồng bộ `scorer.py`, ghi `code_commit_sha` | `T0.2` | Flash/Mid | `pytest tests/unit/test_ml08_model_card.py tests/unit/test_option_b_incremental_transform.py -v` | `[ ] PENDING` |
| **T0.6** | `ml-p0-integrity` | `PLAN_01` | Sửa nhãn UI `PR-AUC` (`ModelCardCharts.tsx:40`) & dọn 3 chỗ stale `"ngành"` | — | Flash/Mid | `npm --prefix frontend run typecheck; npm --prefix frontend run test:unit` | `[ ] PENDING` |
| **T1.1** | `ml-label-engine` | `PLAN_02` | Viết lại `classify_regulatory_headline` vá đủ 7 nhóm lỗi (removals, `155` UPCoM, `129` `diện bị kiểm soát`, `35` `điện`, `26` `dỡ bỏ`, `PBC`, `duy trì`) | `T0.1` | Pro | `pytest tests/unit/test_regulatory_events_collector.py -v` | `[ ] PENDING` |
| **T1.2** | `ml-label-engine` | `PLAN_02` | Thêm `event_stage = "CONTINUATION"` đồng bộ ở `schemas.py`, `regulatory_events_collector.py`, `target.py` | `T1.1` | Standard/Pro | `pytest tests/unit/test_regulatory_events_collector.py tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T1.3** | `ml-label-engine` | `PLAN_02` | Xây `scripts/audit_regulatory_classifier.py` quét toàn bộ `786.587` raw headlines + xuất mẫu `n=240` | `T1.2` | Standard | `python scripts/audit_regulatory_classifier.py --raw-dir data/universe_600_800/raw_regulatory` | `[ ] PENDING` |
| **T1.4** | `ml-label-engine` | `PLAN_02` | Kiểm định thủ công mẫu phân tầng `n=240` (Human-in-the-loop Gate: Precision ≥0,92, Recall ≥0,90) | `T1.3` | Human + Coord | `evaluate_hand_labeled_csv(...)` | `[ ] PENDING` |
| **T1.5** | `ml-label-engine` | `PLAN_02` | Thêm `evaluate_per_event_type_recall` + thí nghiệm WF 2021–2025 so sánh Nhãn cũ vs Nhãn mới | `T1.4`, `T0.3` | Standard/Pro | `pytest tests/unit/test_layer4_ml_supervised.py -v` + sandbox WF run | `[ ] PENDING` |
| **T2.1** | `ml-features-pit` | `PLAN_03` | Vá `TINY_DENOMINATOR` train-serve skew trên `interest_coverage` + cap kinh tế `<= 30.0` | `T1.5` | Standard | `pytest tests/unit/test_layer4_ml.py tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T2.2** | `ml-features-pit` | `PLAN_03` | Tách cờ phá sản `is_negative_equity` & `is_non_positive_ebitda` khỏi `MISSING_DEPRECIATION_DIRECT_CF` | `T2.1` | Standard | `pytest tests/unit/test_layer4_ml.py -v` | `[ ] PENDING` |
| **T2.3** | `ml-features-pit` | `PLAN_03` | Sửa dấu monotone ngược chiều của `accruals_to_assets` (`+1` → `0` `UNCONSTRAINED`) | `T1.5` | Flash/Mid | `pytest tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T2.4** | `ml-features-pit` | `PLAN_03` | Vá B-05: Piotroski partial-sum có điều kiện (`>= 6/9` signals, quy đổi thang `0..9`) | `T1.5` | Standard | `pytest tests/unit/test_layer4_ml.py -v` | `[ ] PENDING` |
| **T2.5** | `ml-features-pit` | `PLAN_03` | Thêm `ocf_to_total_debt` (Beaver #1) + 4 bộ ablation có log JSON trong `run_ml_eval_685.py` | `T2.2`, `T2.4` | Standard/Pro | `pytest tests/unit/test_layer4_ml.py tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T2.6** | `ml-features-pit` | `PLAN_03` | Vá B-06 (per-fold `test_end` feature cutoff — KHÔNG `test_start`) & B-07 (cả 2 vị trí self-inclusion) | `T1.5` | Pro | `pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml_phase3_contracts.py -v` | `[ ] PENDING` |
| **T3.1** | `ml-eval-governance` | `PLAN_03` | Thêm `paired_cluster_bootstrap_delta` (cùng `drawn_clusters`, chuẩn Pawala 2026) vào `evaluate_walk_forward` | `T0.3` | Standard/Pro | `pytest tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T3.2** | `ml-eval-governance` | `PLAN_03` | Thêm `compute_calibration_ece` (10-bin uniform/quantile) + Test 2025 `unique_issuers` & `ci95` (`B-10`) | `T3.1` | Standard | `pytest tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T3.3** | `ml-eval-governance` | `PLAN_03` | Lưu `global_feature_importance` (booster gain + exact TreeSHAP) vào `model_card_meta` (`B-11`) | `T0.2`, `T2.5` | Standard | `pytest tests/unit/test_ml08_model_card.py tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T3.4** | `ml-eval-governance` | `PLAN_03` | Cài đặt `select_champion_model` (`B-09`) + cờ `active_regulatory_distress` khi serve live | `T3.1`, `T1.2`, `T0.2` | Standard/Pro | `pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml08_model_card.py -v` | `[ ] PENDING` |
| **T3.5** | `ml-eval-governance` | `PLAN_03` | Lưu `train_vs_test_23feat_psi.json` & feature deciles tự động trong mỗi ML run artifact (đóng O2) | `T2.5` | Flash/Mid | `pytest tests/unit/test_ml03b_universe_expansion.py -v` | `[ ] PENDING` |
| **T3.6** | `ml-eval-governance` | `PLAN_03` | **E2E Real-Data Verification Gate & Ask-First Publish Approval** (chạy đầy đủ 2021–2025, 2 lần lặp tái lập) | `T0.1`–`T3.5` | Pro + Human | `pytest tests/unit -v` + sandbox `scripts/run_ml_eval_685.py` | `[ ] PENDING` |
| **T4.1** | `ml-code-hardening` | `PLAN_04` | Vá nửa sau `B-14`: thêm `tiny_floor` cho CCC days, `fcf_to_revenue`, `revenue_growth_yoy` | `T2.1` | Standard | `pytest tests/unit/test_layer4_ml.py -v` | `[ ] PENDING` |
| **T4.2** | `ml-code-hardening` | `PLAN_04` | Vá 2 biên PIT restatement tiềm ẩn (`classical_scores.py` `t-8` & `intermediates.py` loss-streak) | `T2.4` | Standard/Pro | `pytest tests/unit/test_layer4_ml.py tests/unit/test_ml_phase3_contracts.py -v` | `[ ] PENDING` |
| **T4.3** | `ml-code-hardening` | `PLAN_04` | Thống nhất `strict_years` (`skipped_year_reasons`) & dọn 12 docstring trỏ doc đã xóa (`O9`/`B-11`) | `T0.2` | Flash/Mid | `pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml08_model_card.py -v` | `[ ] PENDING` |
| **T4.4** | `ml-code-hardening` | `PLAN_04` | Cài đặt **Saerens (2002) Prior-Shift Calibration** + unlabeled SLD EM diagnostic trong `train.py` | `T3.2` | Pro | `pytest tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T4.5** | `ml-code-hardening` | `PLAN_04` | Tự động hóa **Dual-Agent Annotation + Cohen's κ** & lọc disagreement cho `T1.4` (Gilardi 2023) | `T1.3` | Standard | `pytest tests/unit/test_regulatory_events_collector.py -v` | `[ ] PENDING` |
| **T5.1** | `ml-v2-signals-coverage` | `PLAN_05` | Thêm 5 biến thị trường & thanh khoản VN (Shumway/Campbell) từ `market_prices.parquet` + paired ablation | `T3.1`, `T3.6` | Pro | `pytest tests/unit/test_market_signals.py -v` | `[ ] PENDING` |
| **T5.2** | `ml-v2-signals-coverage` | `PLAN_05` | Thêm 5 biến dẫn trước (`WARNING`, `EXCEPT_FOR`/`GOING_CONCERN`, gia hạn, đổi kiểm toán, lãnh đạo) từ `raw_regulatory/` | `T1.5`, `T3.1` | Pro | `pytest tests/unit/test_disclosure_signals.py -v` | `[ ] PENDING` |
| **T5.3** | `ml-v2-signals-coverage` | `PLAN_05` | Thêm **Q4 Audit-Adjustment downward gap** & **Dechow F-Score (2011)** từ `QUARTER`+`ANNUAL` sẵn có | `T3.1`, `T4.1` | Standard/Pro | `pytest tests/unit/test_forensic_proxies.py -v` | `[ ] PENDING` |
| **T5.4** | `ml-v2-signals-coverage` | `PLAN_05` | Triển khai **PIT Accounting-Peer Cluster Standardization** (Hoberg-Phillips 2016) khôi phục peer imputation | `T3.1`, `T2.6` | Pro | `pytest tests/unit/test_layer4_ml_supervised.py -v` | `[ ] PENDING` |
| **T5.5** | `ml-v2-signals-coverage` | `PLAN_05` | Phủ 87 DN UPCOM: Sub-track A **`ANNUAL-685`** (`638k` rows sẵn có) & Sub-track B **Docling CafeF PDF** (`Ask First`) | `T1.5`, `T3.1` | Pro | `pytest tests/unit/test_annual_685_model.py -v` | `[ ] PENDING` |
| **T5.6** | `ml-v2-signals-coverage` | `PLAN_05` | Định lượng **Survivorship Bias 2018–2025 (Shumway 1997)** qua Firecrawl/công bố sàn (`O4`) | `T3.6` | Standard | `pytest tests/unit/test_ml03b_universe_expansion.py -v` | `[ ] PENDING` |

---

## 2. Execution Log, Deferred Minors & Coordinator Rulings

*(Coordinator ghi nối tiếp theo thứ tự thời gian — không bao giờ xóa lịch sử đã ghi.)*

### 2.1 Preflight Conflict Scan
- `Status:` DONE 2026-12-03 ~09:35 (+07). Worktree `~/workspace/financial-intelligence-ml-v3`, branch `feat/ml-v3-remediation`, BASE_SHA `277fe4aade9f20699596bd644108e1c6178ffddf` (main; docs-only commit on top of spec baseline `2fde592`, no ML code changed).
- Linux adaptation: worktree python `.venv/bin/python` (symlink), `data/` symlink read-only, Windows paths in docs do NOT apply.
- `File Overlap Rule:` Các task chạm cùng file (`train.py`, `incremental.py`, `schemas.py`, `tables.py`, `regulatory_events_collector.py`) **chạy tuần tự nghiêm ngặt**; chỉ 2 Reviewer (Reviewer A & Reviewer B) chạy song song trên mỗi diff đóng băng `BASE..HEAD`.
- Preflight BLOCKER: `tests/conftest.py` session-autouse live-PG fixture needs `FININTEL_PG_PASSWORD` + live PG 16 + Valkey; VM replaced 2026-12-03 wiped them (no postgres installed, no `.env`). PG 16.15 restore dispatched to a setup agent 2026-12-03 ~09:35 (apt candidate 16.15-0ubuntu0.24.04.1, trust auth loopback, redis-server for Valkey role). T0.1 coding dispatch waits on PG restore verification. Detail: `.superpowers/sdd/ml-v3/step0-preflight.md`.

### 2.2 Completed Tasks Log
*(Mẫu chuẩn sau khi Coordinator Deep Re-Review ký duyệt:)*
```text
- Task <ID>: COMPLETE (commits <base7>..<head7>, debate=<0|1>, fix_rounds=<0..5>, pytest=<X>/<X> PASS, coord_recheck=CLEAN)
```
- Task T0.1: COMPLETE (commits 277fe4a..b5f14e0, impl cf90ecc + fix-round-1 b5f14e0, debate=1, fix_rounds=1, pytest=43/43 PASS, coord_recheck=CLEAN — coordinator independently re-ran 2 targeted stopping-fold tests, 2 passed in 6.40s, exit 0). Smoke real-data: 1/5 years (2025 PASS, best_n_estimators 60, early_stop 1, calibration 6); 2021–2024 fail-closed per Ruling R1 below.
- Task T0.2: COMPLETE (commits e126d74..a2e3a63, impl a2e3a63, debate=1, fix_rounds=0, pytest=49/49 PASS + 1 pre-existing skip, coord_recheck=CLEAN — coordinator verified V1: final A1 FAILS on BASE e126d74 at test_option_b_incremental_transform.py:1522 `assert ret_roles == ref_roles` (pre-fix IN_SAMPLE_TRAIN vs ref OUT_OF_SAMPLE_WALK_FORWARD, GVR/VRE 2025-03-31), and re-ran the full 49-test cluster personally, 49 passed, 1 skipped in 510.55s, exit 0). First attempt NEEDS_CONTEXT (Ruling R3); second attempt DONE with 2 documented A1 deviations judged VALID by both reviewers.

### 2.3 Deferred Minors (Bắt buộc đưa vào Whole-Branch Final Review)
```text
- T0.1 (from Reviewers A+B, debate 2026-12-03): condition-(3) later-fold guard weaker than downstream calibration predicate (np.unique(...).size >= 1 vs all-rows check); main test never pins WHICH fold was selected (only fold counts); per-feature filter scans in _has_observed_feature_medians; temporal_validation_windows annotation dict[str, list[str] | int] imprecise; fixture label maturity simplified (label_available_at = period_end + 365d vs real Mode B event-driven maturity).
- T0.2 (from Reviewers A+B, debate 2026-12-03): A-M1 helper docstring omits that un-rescored previous rows for dirty issuers are now kept (previously whole issuer dropped); A-M2 7 QG1-dropped filings never compared (retrain-vs-direct input parity unproven); B-M1 helper raises ColumnNotFoundError on old-schema previous (production-unreachable, verified _schema_matches gate); B-M2 A1 run_id assertion uses drop_nulls() so null rows pass silently; B-M3 no key-uniqueness check in helper, duplicate keys in new_ml propagate; B-M4 kept-but-unrescored dirty-issuer rows carry no staleness marker; B-M5 A1 hardcodes 5-column key list instead of ML_SCORES_KEY; B-M6 run_id semantics undocumented (training run vs writing run differ by path); B-M8 no test covers run_id=None paths. Out-of-scope note (B): no-artifact branch still drops WF history for dirty issuers (pre-existing) — track for Final Review.
- (chưa có)
```

### 2.4 Coordinator Rulings (Bắt buộc trình đủ cho Human Partner khi bàn giao)
```text
- Ruling R1 (T0.1, 2026-12-03): Spec §8 M1.1 "train_distress_model() runs 5/5 years 2021–2025" is DEFERRED, not met by T0.1. Verified evidence (report §4, smoke one-year-per-process, POLARS_MAX_THREADS=1): 2025 PASS; 2021–2023 fail-closed InsufficientModelData because Mode B labels mature ~15–18mo after period_end, so no medians-valid stopping fold leaves a surviving calibration window; 2024 selects a stopping fold but MarginPlattCalibrator.fit_margins raises (calibration window only 2 distinct dates, _build_inner_oof_folds requires ≥4). Cause is outside T0.1's file scope (train.py:971-1046 + helpers). Follow-up tasks required before T3.6 gate: (a) early-year horizon / calibration-window design for 2021–2023, (b) Platt inner-OOF minimum-date handling for 2024. Risk if wrong: V1 M1 criterion stays unmet until those land; T3.6 must re-run the 2021–2024 smoke.
- Ruling R2 (T0.1, 2026-12-03): PLAN_01 Task T0.1 Step 1 fixture is corrected to 24 quarterly dates (n_early_dates=2, n_valid_dates=22), not 12 (n_valid_dates=10 as written). With 12 dates the calibration window holds only 2 dates and Platt raises before any assertion can run — proven during GREEN iteration. Old fail-closed test renamed test_preprocessor_raises_when_feature_missing_from_full_train (full-train guard, passes both sides); new discriminating test is test_stopping_fold_raises_when_no_valid_stopping_fold_exists (match="No temporal early-stopping window").
- Ruling R3 (T0.2, 2026-12-03): PLAN_01 Task T0.2 test 2 as written (retrain must produce real OUT_OF_SAMPLE_WALK_FORWARD rows) is UNACHIEVABLE on any available real-data fixture until the R1 follow-up lands — proven by probes: build_ml_artifacts (the reference path) yields 0 WF rows on the ml08 fixture (753 IN_SAMPLE / 158 LIVE / 970 SCREENING_INDICATOR), and per-year WF training fails fail-closed for 2021 (121 rows, 7 dates) and 2024 (483 rows, 19 dates) for the same R1 causes. This is a brief defect, NOT a code defect. T0.2 proceeds under Amendment A: (A1) retrain-equivalence test (retrain role mapping must match build_ml_artifacts exactly, incl. SCREENING_INDICATOR), (A2) guard unit test with hand-built WF rows + end-to-end incremental_score with relabelled SIMULATED WF history (must be labelled simulated in the test docstring). Verbatim part A is deferred to the R1 follow-up task. Also corrected in brief: no _assemble_scores_table in tables.py (inline assembly tables.py:1115-1135; _assemble_ml_scores_table is incremental.py:1004); config field is MLTransformConfig(mode="retrain"), not ml_mode=; serving/queries/ needs NO change (generic _select_existing_columns/_pad_schema_columns).
- (chưa có)
```
