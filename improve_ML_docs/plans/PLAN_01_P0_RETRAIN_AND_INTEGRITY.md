# Plan 01: P0 Retrain Unblock, Walk-Forward Integrity & Reporting Fixes (`ml-p0-integrity`)

> **For agentic workers:** REQUIRED SUB-SKILL: Execute task-by-task via [`02_ORCHESTRATION_LOOP_PROTOCOL.md`](../02_ORCHESTRATION_LOOP_PROTOCOL.md) (Superpowers `subagent-driven-development` + strict `test-driven-development` + Review Debate + Coordinator Deep Re-Review). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mở khóa hoàn toàn `train_distress_model()` tại `HEAD` trên cả 5 năm `2021–2025`, chấm dứt ghi đè lịch sử Walk-Forward (`B-08`), vá bug `pooled F2 = 0.0` không gây lookahead (`B-03`), chặn mutation TT99 incremental, chuẩn hóa `MODEL_VERSION` + `code_commit_sha`, và sửa các nhãn UI sai bản chất.

**Architecture:** Giữ nguyên kiến trúc 2-way Purged Expanding OOF (không thêm fallback random/grouped CV nào), bổ sung bộ lọc tiền-hợp-lệ (median-observed pre-check) trước khi chọn `stopping_folds`, hợp nhất nhánh retrain của `incremental.py` sang dùng `score_and_explain_with_pit_roles`, nâng cấp `cluster_bootstrap_metrics` nhận vector ngưỡng per-observation $\tau_i$ (đồng dạng với `reference_prevalence`), và cô lập TT99 MRM gate khỏi mutation trên subset dirty issuers.

**Tech Stack:** Python 3.11 (`.venv\Scripts\python.exe`), Polars, NumPy, XGBoost, Pytest, TypeScript/Next.js 16 (chỉ ở `T0.6`).

**Spec:** [`improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md`](../01_SPEC_ML_IMPROVEMENT_V1.md)  
**Knowledge Base:** [`improve_ML_docs/03_KNOWLEDGE_BASE_AND_REFERENCES.md`](../03_KNOWLEDGE_BASE_AND_REFERENCES.md)

## Global Constraints
- **ZERO random/shuffled/grouped CV fallback** (`GATE-ML-4`, `test_temporal_history_cannot_fall_back_to_random_cv` phải luôn PASS).
- **ZERO lookahead bias** trong `cluster_bootstrap_metrics`: mỗi observation ở năm $y$ phải dùng đúng ngưỡng đóng băng $\tau_y$ của năm $y$, tuyệt đối không truyền 1 ngưỡng năm 2025 ngược về 2021–2024.
- **Backward compatibility** với snapshot/parquet cũ thiếu cột `run_id`: mọi reader/projection phải xử lý an toàn cột `run_id` nullable `pl.String`.
- **MODEL_VERSION = `"xgboost-layer4b-v3"`** duy nhất một nguồn chân lý tại `src/finintel/ml/supervised/train.py:92` và được import ở mọi nơi (gồm `private_credit/scorer.py`).
- **TDD bất khả xâm phạm**: RED (chạy thấy FAIL đúng lý do) → GREEN (code tối giản, sạch) → Verify full ML test suite → Commit.

## Review Focus
1. **All-null early blocks trong Purged OOF (`T0.1`):** Khi các block đầu (2018) có 14/23 feature toàn `NULL` nhưng các block sau đủ dữ liệu, `train_distress_model()` phải bỏ qua block đầu và chọn block hợp lệ đầu tiên mà vẫn đảm bảo `valid_inner_folds` sau `stop_label_cutoff` không rỗng.
2. **Double-purging exhaustion (`T0.1`):** Nếu mọi inner fold đều thiếu feature hoặc `stop_label_cutoff` đẩy quá sâu không còn calibration fold, hàm vẫn phải ném `InsufficientModelData` rõ ràng (fail-closed, không bao giờ rơi về shuffled CV).
3. **B-08 overwrite guard (`T0.2`):** Khi chạy `incremental.py` mode `retrain` (kể cả khi có `model_artifact_dir`) hay `incremental_score`, các dòng `OUT_OF_SAMPLE_WALK_FORWARD` của 2021–2024 KHÔNG được bị ghi đè thành `IN_SAMPLE_TRAIN`.
4. **Vector `f2_threshold` alignment (`T0.3`):** Khi `score` có giá trị `NaN`/`inf` bị lọc bởi mask `finite`, mảng `f2_threshold` phải được cắt đồng bộ theo `finite` và trong bootstrap draw `idx` phải index cả `thr_fin[idx]` (nếu thiếu sẽ lệch chiều hoặc sai ngưỡng!).
5. **Partial dirty-issuer TT99 mutation (`T0.4`):** Gọi `_score_ml_with_bundle` cho 1 issuer bẩn không được làm thay đổi (`mutate`) `artifact.training.tt99_mrm_gate` của bundle đang giữ trong bộ nhớ.

---

### Task T0.1: Vá P0 crash `stopping_folds[:1]` trên các block đầu toàn NULL (`train.py`)

**Files:**
- Modify: `src/finintel/ml/supervised/train.py:971-1046`
- Test: `tests/unit/test_ml_phase3_contracts.py`

**Interfaces:**
- Consumes: `_build_inner_oof_folds(train, y_train)` (`train.py:592-644`), `CrossSectionalPreprocessor(features).fit(tr_df)` (`unsupervised.py:168-205`).
- Produces: Helper thuần `_select_valid_stopping_folds(train: pl.DataFrame, y_train: NDArray[np.int8], inner_folds: list[tuple[NDArray[np.intp], NDArray[np.intp]]], *, features: tuple[str, ...], max_stopping_folds: int = 1) -> list[tuple[NDArray[np.intp], NDArray[np.intp]]]` và `_has_observed_feature_medians(frame: pl.DataFrame, features: tuple[str, ...]) -> bool`.

- [ ] **Step 1 (RED): Viết failing test tái hiện đúng crash Fold 0 toàn NULL tại `tests/unit/test_ml_phase3_contracts.py`**

```python
def test_stopping_fold_skips_early_all_null_feature_block_without_random_fallback() -> None:
    """Reproduces HEAD P0 crash where earliest inner block (FY2018) has all-null TTM ratios."""
    train = _make_temporal_training_frame_with_early_null_block(
        early_null_features=("roa", "roic", "interest_coverage"),
        n_early_dates=2,
        n_valid_dates=10,
    )
    result = train_distress_model(
        train,
        validation=None,
        features=SECTOR_ADJUSTED_FEATURES,
        min_unique_positive_issuers=2,
    )
    assert result.oof_strategy == "PURGED_TEMPORAL_OOF"
    assert result.best_n_estimators >= XGB_MIN_ESTIMATORS
    assert result.temporal_validation_windows["early_stop_fold_count"] == 1
    assert result.temporal_validation_windows["calibration_fold_count"] >= 1
```
*(Ghi chú: Helper `_make_temporal_training_frame_with_early_null_block` tạo Polars DataFrame thật với lịch trình quý 2018–2023, `accounting_regime="CORPORATE"`, cột `period_end_date`, `_period_available_at`, `label_available_at = a_t + 365d`, trong đó 2 quý đầu có `roa/roic/interest_coverage = None` và các quý sau có đủ dữ liệu thật đa dạng 2 lớp. Cũng thêm test fail-closed `test_stopping_fold_raises_when_all_blocks_missing_feature` kiểm tra vẫn raise `InsufficientModelData` khi toàn bộ train thiếu 1 feature.)*

> **Ruling R2 (Coordinator, 2026-12-03, T0.1):** Fixture chuẩn là **24 quý (2018–2023)**: gọi helper với `n_early_dates=2, n_valid_dates=22`, KHÔNG phải 12 quý (`n_valid_dates=10`) như snippet trên. Với 12 quý, cửa sổ calibration chỉ còn 2 mốc ngày và `MarginPlattCalibrator.fit_margins` raise `InsufficientModelData` trước khi assertion nào chạy được (đã chứng minh trong lúc GREEN). Test fail-closed cũ đổi tên thành `test_preprocessor_raises_when_feature_missing_from_full_train` (guard cho `prep.fit` toàn train); test phân biệt mới là `test_stopping_fold_raises_when_no_valid_stopping_fold_exists` (`match="No temporal early-stopping window"`).

- [ ] **Step 2 (Verify RED): Chạy pytest xác nhận FAIL đúng lỗi `InsufficientModelData`**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_ml_phase3_contracts.py -k "test_stopping_fold" -v`  
Expected: **FAIL** với `InsufficientModelData: No valid purged temporal early-stopping window.` (đúng triệu chứng P0 ở `train.py:1023`).

- [ ] **Step 3 (GREEN): Cài đặt helper thuần và nối vào `train_distress_model` tại `src/finintel/ml/supervised/train.py:971-1046`**

  - Viết `_has_observed_feature_medians(frame: pl.DataFrame, features: tuple[str, ...]) -> bool`: kiểm tra từng cột trong `features` (sau lọc `is_finite()`) có ít nhất 1 giá trị hữu hạn khác null (tương ứng điều kiện `CrossSectionalPreprocessor.fit` tại `unsupervised.py:195`).
  - Viết `_select_valid_stopping_folds(...)`: duyệt `inner_folds` theo thứ tự thời gian, chọn tối đa `max_stopping_folds` (mặc định `1`) fold thỏa mãn **đồng thời** 3 điều kiện: (1) `np.unique(y_train[va]).size == 2`, (2) `_has_observed_feature_medians(train[tr.tolist()], features)` là `True`, và (3) khi `validation is None`, phải còn ít nhất 1 fold phía sau có `period_end_date >= stop_label_cutoff` (và có ít nhất 1 lớp trong calibration OOF) để tránh chọn fold quá muộn làm cạn calibration window.
  - Thay khối `train.py:1014-1020` để dùng `_select_valid_stopping_folds(...)`. Giữ nguyên fail-closed `raise InsufficientModelData(...)` nếu danh sách rỗng.

- [ ] **Step 4 (Verify GREEN + Real-Data Smoke Gate): Chạy test + smoke test trên 685 issuers**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_ml_phase3_contracts.py tests/unit/test_layer4_ml_supervised.py -v`  
Expected: **PASS 100%**, 0 warnings mới.

Chạy smoke kiểm chứng chỉ-đọc trên dữ liệu thật (`data/universe_600_800/`): dựng `build_expanding_walk_forward_splits` cho `test_years=(2021, 2022, 2023, 2024, 2025)` và xác nhận `train_distress_model()` chạy qua **5/5 năm với `oof_strategy == "PURGED_TEMPORAL_OOF"`** (ghi rõ `best_n_estimators`, `early_stop_fold_count`, `calibration_fold_count` từng năm vào `task-T0.1-report.md`).

- [ ] **Step 5 (Refactor & Commit)**

```powershell
git add src/finintel/ml/supervised/train.py tests/unit/test_ml_phase3_contracts.py
git commit -m "fix(ml): select first preprocessor-valid purged temporal stopping fold"
```

---

### Task T0.2: Vá B-08 — Hợp nhất đường retrain Walk-Forward, thêm `run_id` vào `ML_SCORES_SCHEMA` & chống ghi đè lịch sử

**Files:**
- Modify: `src/finintel/storage/schemas.py:183-217`
- Modify: `src/finintel/ml/tables.py:795-925, 1080-1120`
- Modify: `src/finintel/transform/incremental.py:1020-1075, 1210-1235, 1383-1417, 1744-1805`
- Modify: `src/finintel/serving/queries/` (chỉ nếu projection liệt kê tường minh từng cột `ML_SCORES_SCHEMA` — kiểm tra bằng grep trước khi sửa!)
- Test: `tests/unit/test_ml08_model_card.py`, `tests/unit/test_option_b_incremental_transform.py`

**Interfaces:**
- Consumes: `score_and_explain_with_pit_roles(...)` (`src/finintel/ml/tables.py:795-925`).
- Produces:
  - `ML_SCORES_SCHEMA` thêm `"run_id": pl.String` (nullable cho dữ liệu cũ).
  - `_assemble_ml_scores_table(..., run_id: str | None = None) -> pl.DataFrame` gắn đúng `run_id` vào mọi dòng được chấm.
  - `_train_ml_with_bundle(...)` gọi `score_and_explain_with_pit_roles(...)` (giống `build_ml_artifacts`) thay vì ghi đè 2021–2024 thành `IN_SAMPLE_TRAIN`.
  - Guard tại `incremental_score`: khi ghép `new_ml` vào `previous_ml_scores`, nếu một kỳ quá khứ `< artifact_test_start` đã mang `model_role == "OUT_OF_SAMPLE_WALK_FORWARD"` với cùng `model_version`, **KHÔNG** ghi đè thành `IN_SAMPLE_TRAIN`.

- [ ] **Step 1 (RED): Viết 2 failing tests**
  1. `test_ml08_scores_schema_includes_run_id` trong `tests/unit/test_ml08_model_card.py`: assert `"run_id" in ML_SCORES_SCHEMA.names()` và `scores_table["run_id"]` bằng đúng `run_id` truyền vào.
  2. `test_retrain_with_artifact_dir_preserves_walk_forward_roles_and_incremental_guard` trong `tests/unit/test_option_b_incremental_transform.py`: chạy `run_incremental_analytics_transform(..., ml_mode="retrain", model_artifact_dir=tmp_dir)` trên panel đa năm → assert có dòng `OUT_OF_SAMPLE_WALK_FORWARD` cho năm lịch sử trước `test_start` (không bị biến thành `IN_SAMPLE_TRAIN` toàn bộ); sau đó chạy tiếp `incremental_score` cho 1 dirty issuer có bản ghi lịch sử WF → assert các dòng `OUT_OF_SAMPLE_WALK_FORWARD` lịch sử cùng `model_version` được bảo toàn nguyên vẹn.

  > **Ruling R3 (Coordinator, 2026-12-03, T0.2):** Test 2 gốc KHÔNG ĐẠT ĐƯỢC trên dữ liệu thật hiện có (kể cả `build_ml_artifacts` cũng cho 0 dòng WF) cho tới khi task follow-up R1 mở khóa WF 2021–2024. Thay bằng Amendment A: (A1) retrain-equivalence — mapping role của retrain phải khớp chính xác `build_ml_artifacts` (gồm `SCREENING_INDICATOR`); (A2) guard — unit test `_merge_incremental_ml_scores` với WF rows tự build + end-to-end `incremental_score` với simulated WF history (ghi rõ simulated trong docstring). Chi tiết đầy đủ trong `.superpowers/sdd/ml-v3/task-T0.2-brief.md`. Các sửa brief nhỏ khác: `_assemble_scores_table` không tồn tại ở `tables.py` (assembly inline `tables.py:1115-1135`; `_assemble_ml_scores_table` ở `incremental.py:1004`); config là `MLTransformConfig(mode="retrain")`, không phải `ml_mode=`; `serving/queries/` không cần sửa.

- [ ] **Step 2 (Verify RED)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_ml08_model_card.py tests/unit/test_option_b_incremental_transform.py -k "run_id or walk_forward_roles" -v`  
Expected: **FAIL** (`"run_id"` chưa có trong `ML_SCORES_SCHEMA`, và `_train_ml_with_bundle` trả `0` dòng `OUT_OF_SAMPLE_WALK_FORWARD`).

- [ ] **Step 3 (GREEN): Triển khai tối giản, sạch**
  - `schemas.py:215`: thêm `"run_id": pl.String` ngay sau `"model_version"`.
  - `ml/tables.py`: truyền `run_id: str | None = None` vào `_assemble_scores_table` / `build_ml_artifacts` để điền cột `run_id`.
  - `transform/incremental.py:1214-1230`: trong `_train_ml_with_bundle`, thay block gán cứng `IN_SAMPLE_TRAIN`/`OUT_OF_SAMPLE_LIVE` bằng gọi `score_and_explain_with_pit_roles(...)` (import từ `finintel.ml.tables`), gắn `run_id=run_id` vào `_assemble_ml_scores_table`.
  - `transform/incremental.py:1764-1810`: thêm helper `_merge_incremental_ml_scores(previous_ml_scores, new_ml, *, known_filings, artifact_model_version)` bảo toàn các dòng `OUT_OF_SAMPLE_WALK_FORWARD` cũ có cùng `model_version` không bị `incremental_score` hạ xuống `IN_SAMPLE_TRAIN`.
  - Cập nhật `test_ml08_schema_and_b03_table_boundary_preserved` (nếu test pin chính xác danh sách cột `ML_SCORES_SCHEMA`) để khớp `run_id`.

- [ ] **Step 4 (Verify GREEN)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_ml08_model_card.py tests/unit/test_option_b_incremental_transform.py tests/unit/test_layer4_ml_supervised.py -v`  
Expected: **PASS 100%**.

- [ ] **Step 5 (Commit)**

```powershell
git add src/finintel/storage/schemas.py src/finintel/ml/tables.py src/finintel/transform/incremental.py tests/unit/test_ml08_model_card.py tests/unit/test_option_b_incremental_transform.py
git commit -m "fix(ml): preserve walk-forward roles in artifact retrain and add run_id to ml_scores"
```

---

### Task T0.3: Vá B-03 — `cluster_bootstrap_metrics` hỗ trợ vector ngưỡng per-observation $\tau_i$ và xuất `ci95["f2_score"]`

**Files:**
- Modify: `src/finintel/ml/supervised/train.py:671-733, 1537-1625, 1687-1788, 1837-1871`
- Test: `tests/unit/test_layer4_ml_supervised.py`

**Interfaces:**
- Consumes: `trained.f2_thresholds: dict[str, float]` cho từng năm walk-forward.
- Produces:
  - `_metrics(y, score, *, f2_threshold: float | NDArray[np.floating[Any]] = 0.5, reference_prevalence=None) -> dict[str, float | None]`
  - `cluster_bootstrap_metrics(y, score, issuer_ids, *, reference_prevalence=None, f2_threshold: float | NDArray[np.floating[Any]] = 0.5, n_bootstrap=1000, seed=42) -> dict[str, Any]` với `"f2_score"` nằm trong `metric_keys` và `ci95["f2_score"]` là `[lo, hi]`.

- [ ] **Step 1 (RED): Viết 2 failing tests trong `tests/unit/test_layer4_ml_supervised.py`**
  1. `test_cluster_bootstrap_metrics_supports_per_observation_f2_threshold_vector_and_emits_ci`: Tạo 2 nhóm observation (năm 1 có ngưỡng `0.05`, năm 2 có ngưỡng `0.20`), điểm dự báo nằm trong `[0.06, 0.35]` (< `0.50` — giống hệt thực tế XGBoost FinIntel có `max_p = 0.4228`). Assert `result["point"]["f2_score"] > 0.0`, khớp đúng `fbeta_score(y, score >= thr_vec, beta=2)`, `result["ci95"]["f2_score"]` là list 2 số hữu hạn `[lo, hi]` với `0.0 <= lo <= hi <= 1.0`, và kiểm tra trường hợp có `np.nan` trong `score` vẫn căn chỉnh đúng `thr_vec[finite]`.

  > **Ruling R4 (Coordinator, 2026-12-03, T0.3):** (1) Hàm WF thật là `run_expanding_walk_forward_evaluation` (def `train.py:1705`, call sites `:1947`/`:1963`), brief gốc ghi `evaluate_walk_forward` (`:1687-1870`, call sites `:1848`/`:1863`) là tên/số dòng sai do drift sau T0.1 — ý đồ không đổi, không cần NEEDS_CONTEXT. (2) Test 1 PHẢI ghim giá trị CI (`pytest.approx([0.5714, 0.8155])`) — chỉ kiểm tra biên thì revert phần cắt vector trong bootstrap vẫn pass xanh trong khi CI sai (`[0.5707, 0.7759]`); đã chứng minh bằng probe của cả 2 reviewer. (3) `ci95["f2_score"]` bị rớt ở hạ nguồn (card `ci_clean` + `BootstrapCI95Item` không có trường này) là task follow-up riêng, KHÔNG chặn T0.3 COMPLETE — Spec §8 M1 chỉ yêu cầu CI trong output của hàm, và file list của T0.3 không gồm `tables.py`/`serving/`.
  2. `test_cluster_bootstrap_metrics_rejects_mismatched_f2_threshold_length`: Assert truyền `thr_vec` sai độ dài raise `ContractViolationError`.

- [ ] **Step 2 (Verify RED)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -k "f2_threshold_vector or mismatched_f2_threshold" -v`  
Expected: **FAIL** (`f2_score` không có trong `ci95`, không hỗ trợ vector ngưỡng, hoặc không raise `ContractViolationError`).

- [ ] **Step 3 (GREEN): Triển khai sạch, đồng dạng với `reference_prevalence`**
  - Viết helper nhỏ `_resolve_per_row_array(value: float | NDArray[np.floating[Any]], finite: NDArray[np.bool_], name: str) -> float | NDArray[np.float64]` (dùng chung cho cả `f2_threshold` và kiểm tra độ dài trong `_metrics` và `cluster_bootstrap_metrics`, tránh lặp code!).
  - Trong `cluster_bootstrap_metrics` (`train.py:1571-1610`): thêm `"f2_score"` vào `metric_keys`, cắt `thr_fin` theo `finite`, và trong vòng lặp bootstrap truyền `thr_b = thr_fin[idx] if isinstance(thr_fin, np.ndarray) else thr_fin`.
  - Trong `run_expanding_walk_forward_evaluation` (brief gốc ghi `evaluate_walk_forward` — tên này KHÔNG tồn tại; xem Ruling R4): tích lũy `pooled_f2_thresholds[m]` và `unseen_f2_thresholds[m]` bằng `np.full(n_common, trained.f2_thresholds[m], dtype=np.float64)` cho từng năm `year` (ngưỡng đóng băng OOF của chính năm đó — **0% lookahead**!), rồi truyền `f2_threshold=np.concatenate(pooled_f2_thresholds[m])` vào cả 2 call site `cluster_bootstrap_metrics` (`:1947` và `:1963`).

- [ ] **Step 4 (Verify GREEN)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml_phase3_contracts.py -v`  
Expected: **PASS 100%**.

- [ ] **Step 5 (Commit)**

```powershell
git add src/finintel/ml/supervised/train.py tests/unit/test_layer4_ml_supervised.py
git commit -m "fix(ml): use per-fold f2 threshold vectors in pooled cluster bootstrap and emit f2 CI"
```

---

### Task T0.4: Vá bug `incremental.py` mutate `artifact.training.tt99_mrm_gate` trên subset dirty issuers

**Files:**
- Modify: `src/finintel/transform/incremental.py:1399-1404`
- Test: `tests/unit/test_option_b_incremental_transform.py`

**Interfaces:**
- Consumes: `artifact.training.tt99_mrm_gate` (trạng thái gate được tính trên toàn universe khi retrain), `refresh_tt99_mrm_gate(...)`.
- Produces: `_score_ml_with_bundle` **KHÔNG** mutate `artifact.training.tt99_mrm_gate` bằng subset 1–5 dirty issuers; giữ nguyên `tt99_mrm_gate` của bundle toàn universe (chỉ cập nhật gate khi đủ dữ liệu toàn universe ở pha `retrain` hoặc qua một hàm đánh giá toàn cục rõ ràng).

- [ ] **Step 1 (RED): Viết failing test trong `tests/unit/test_option_b_incremental_transform.py`**

```python
def test_incremental_score_subset_does_not_mutate_bundle_tt99_gate() -> None:
    """Scoring 1 dirty issuer must NOT degrade a READY_FOR_GA universe gate to INSUFFICIENT_TT99_SAMPLES."""
    # Setup bundle with tt99_mrm_gate.verdict == "READY_FOR_GA" and shadow_mode_active == False
    # Call _score_ml_with_bundle on a 1-issuer TT99 dirty subset
    # Assert artifact.training.tt99_mrm_gate.verdict == "READY_FOR_GA"
    # Assert scored TT99 row has pd_display_suppressed == False and calibrated_distress_prob is not None
```

- [ ] **Step 2 (Verify RED)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_option_b_incremental_transform.py -k "does_not_mutate_bundle_tt99_gate" -v`  
Expected: **FAIL** vì `incremental.py:1399` ghi đè `artifact.training.tt99_mrm_gate` thành `INSUFFICIENT_TT99_SAMPLES` và suppress PD.

- [ ] **Step 3 (GREEN): Sửa `src/finintel/transform/incremental.py:1399-1404`**

  - Bỏ lời gọi `refresh_tt99_mrm_gate(artifact.training, eligible, ...)` trên `eligible` subset tại `_score_ml_with_bundle`.
  - Nếu `artifact.training.tt99_mrm_gate is None`, giữ hành vi fail-closed của `score_distress_model` (tự động suppress TT99 khi chưa có gate toàn universe). Ghi 1 dòng comment giải thích rõ nguyên nhân bất biến (universe-level MRM gate chỉ được refresh trên toàn bộ 685 issuers).

- [ ] **Step 4 (Verify GREEN)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_option_b_incremental_transform.py tests/unit/test_ml_phase3_contracts.py -v`  
Expected: **PASS 100%**.

- [ ] **Step 5 (Commit)**

```powershell
git add src/finintel/transform/incremental.py tests/unit/test_option_b_incremental_transform.py
git commit -m "fix(ml): stop incremental dirty-issuer scoring from mutating universe TT99 MRM gate"
```

---

### Task T0.5: Bump `MODEL_VERSION = "xgboost-layer4b-v3"`, đồng bộ `private_credit/scorer.py`, và ghi `code_commit_sha` vào JSON manifests

**Files:**
- Modify: `src/finintel/ml/supervised/train.py:92`
- Modify: `src/finintel/private_credit/scorer.py:178`
- Modify: `src/finintel/transform/incremental.py:1232-1284`
- Modify: `scripts/run_ml_eval_685.py` (chỗ ghi `ml_run_manifest.json` & `latest_model_manifest.json`)
- Test: `tests/unit/test_ml08_model_card.py`, `tests/unit/test_private_credit_phase3.py`

**Interfaces:**
- Produces:
  - `MODEL_VERSION = "xgboost-layer4b-v3"` duy nhất tại `train.py:92`.
  - Helper `resolve_git_commit_sha() -> str` (đọc `git rev-parse --short=12 HEAD` với fallback `"unknown"`, timeout 2s, không bao giờ crash nếu chạy trong container không có `.git`) và ghi key `"code_commit_sha"` vào `run_manifest` và `latest_model_manifest`.

- [ ] **Step 1 (RED): Viết failing tests**
  - `assert MODEL_VERSION == "xgboost-layer4b-v3"`
  - Assert `private_credit/scorer.py` trả `model_version == MODEL_VERSION` (không còn hardcode `"xgboost-layer4b-v2"`).
  - Assert `run_manifest` trả từ `_train_ml_with_bundle` / `build_ml_artifacts` chứa key `"code_commit_sha"` là chuỗi không rỗng.

- [ ] **Step 2 (Verify RED)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_ml08_model_card.py -k "model_version or code_commit_sha" -v`  
Expected: **FAIL** (`xgboost-layer4b-v2 != xgboost-layer4b-v3` và thiếu `code_commit_sha`).

- [ ] **Step 3 (GREEN): Cập nhật đồng bộ**
  - `train.py:92`: đổi `MODEL_VERSION = "xgboost-layer4b-v3"`.
  - `private_credit/scorer.py`: import `MODEL_VERSION` từ `finintel.ml.supervised.train` thay vì string literal `"xgboost-layer4b-v2"`.
  - Thêm helper gọn `resolve_git_commit_sha()` và gắn `"code_commit_sha"` vào `run_manifest` ở `incremental.py`, `ml/tables.py`, và `scripts/run_ml_eval_685.py`.
  - Cập nhật các test cũ có assert cứng `"xgboost-layer4b-v2"` sang import `MODEL_VERSION` (tránh lặp hằng số).

- [ ] **Step 4 (Verify GREEN)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_ml08_model_card.py tests/unit/test_layer4_ml_supervised.py tests/unit/test_option_b_incremental_transform.py -v`  
Expected: **PASS 100%**.

- [ ] **Step 5 (Commit)**

```powershell
git add src/finintel/ml/supervised/train.py src/finintel/private_credit/scorer.py src/finintel/ml/tables.py src/finintel/transform/incremental.py scripts/run_ml_eval_685.py tests/unit/
git commit -m "chore(ml): bump MODEL_VERSION to xgboost-layer4b-v3 and record code_commit_sha in manifests"
```

---

### Task T0.6: Sửa nhãn UI sai bản chất (`PR-AUC` ≠ "Độ chính xác") & dọn 3 chỗ stale `"ngành"`

**Files:**
- Modify: `frontend/src/components/charts/ModelCardCharts.tsx:39-44`
- Modify: `frontend/src/components/methodology/MethodologyModelsTab.tsx:133-138`
- Modify: `frontend/src/app/private-scoring/page.tsx:25-30`
- Modify: `src/finintel/ml/tables.py:704`
- Test: `frontend/tests/unit/methodology_and_a11y.test.tsx`, `tests/unit/test_ml08_model_card.py`

**Interfaces:**
- Produces exact copy:
  - `ModelCardCharts.tsx:40`: `label: "PR-AUC (Precision–Recall; mốc cơ sở = tỷ lệ sự kiện)"` (không chứa từ `"chính xác"`).
  - `MethodologyModelsTab.tsx:134`: `"Chế độ chuẩn hóa đặc trưng so sánh: "` (thay vì `"Chuẩn hóa đặc trưng ngành: "`).
  - `private-scoring/page.tsx:26-29`: `"Z-score toàn thị trường — Vòng quay tài sản"`, `"Z-score toàn thị trường — Chu kỳ tiền mặt"`, `"Z-score toàn thị trường — Nợ / VCSH"`, `"Z-score toàn thị trường — Biên EBIT"`.
  - `src/finintel/ml/tables.py:704`: `"Chế độ chuẩn hóa đặc trưng so sánh: ..."` (thay vì `"ngành"`).

- [ ] **Step 1 (RED): Viết test trong `frontend/tests/unit/methodology_and_a11y.test.tsx` kiểm tra `WALK_FORWARD_METRIC_META.pr_auc.label` không chứa `"chính xác"` và chứa `"Precision"` / `"Recall"`**

- [ ] **Step 2 (Verify RED)**

Run: `npm --prefix frontend run test:unit`  
Expected: **FAIL** trên label cũ `"PR-AUC (Độ chính xác nhóm hiếm)"`.

- [ ] **Step 3 (GREEN): Sửa đúng 4 vị trí trên**

- [ ] **Step 4 (Verify GREEN)**

Run:
```powershell
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run test:unit
.venv\Scripts\python.exe -m pytest tests/unit/test_ml08_model_card.py -v
```
Expected: **PASS 100%**, 0 lỗi type/lint.

- [ ] **Step 5 (Commit)**

```powershell
git add frontend/src/components/charts/ModelCardCharts.tsx frontend/src/components/methodology/MethodologyModelsTab.tsx frontend/src/app/private-scoring/page.tsx src/finintel/ml/tables.py
git commit -m "fix(ui): correct PR-AUC label and remove stale sector-z wording under PIT_REGIME_SYMMETRIC"
```
