# Plan 03: Features, Preprocessing, PIT Fixes & Evaluation Governance (`ml-features-pit` + `ml-eval-governance`)

> **For agentic workers:** REQUIRED SUB-SKILL: Execute task-by-task via [`02_ORCHESTRATION_LOOP_PROTOCOL.md`](../02_ORCHESTRATION_LOOP_PROTOCOL.md) (Superpowers `subagent-driven-development` + strict `test-driven-development` + Review Debate + Coordinator Deep Re-Review). **Phụ thuộc:** Hoàn tất toàn bộ `PLAN_01` (`T0.1`–`T0.6`) và `PLAN_02` (`T1.1`–`T1.5`).

**Goal:** Sửa triệt để các lỗi làm méo feature & PIT (`TINY_DENOMINATOR` skew, negative-denominator censoring, monotone ngược dấu trên `accruals_to_assets`, Piotroski null `18,1% → <6%`, B-06 & B-07), kiểm định khoa học các nguồn tín hiệu mới (`ocf_to_total_debt`, 4Q deltas, biến thị trường Shumway), và xây dựng hệ thống đánh giá/quản trị chặt chẽ (**paired issuer-clustered bootstrap 95% CI cho $\Delta\text{PR-AUC}$**, ECE + reliability bins, Test 2025 CI + `unique_issuers`, global booster gain + TreeSHAP trong `model_card_meta`, luật chọn model bằng văn bản, và cờ `already_distressed_at_t` khi serve live).

**Architecture:** Mọi sửa đổi feature đều cô lập thành thay đổi nguyên tử, có unit test TDD trước, và mọi quyết định đưa/giữ feature trong `SECTOR_ADJUSTED_FEATURES` đều phải đi qua cùng một **cổng ablation đã ghi log JSON** sử dụng **paired issuer-clustered bootstrap 95% CI trên $\Delta\text{PR-AUC}$** (thay vì so sánh 2 marginal CI rời nhau). B-06 sửa bằng PIT cutoff theo `test_end` từng năm lịch sử (tuyệt đối **không** dùng `test_start`!).

**Tech Stack:** Python 3.11 (`.venv\Scripts\python.exe`), Polars, NumPy, SciPy, XGBoost, Scikit-learn, Pytest.

**Spec:** [`improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md`](../01_SPEC_ML_IMPROVEMENT_V1.md)  
**Knowledge Base:** [`improve_ML_docs/03_KNOWLEDGE_BASE_AND_REFERENCES.md`](../03_KNOWLEDGE_BASE_AND_REFERENCES.md)

## Global Constraints
- **KHÔNG BAO GIỜ** materialize test features tại `test_start` (xóa sạch test set về `0` dòng!).
- **KHÔNG** dùng Isotonic calibration trên OOF nhỏ (nguy cơ bậc thang overfit); chỉ bổ sung đo ECE & reliability curve.
- **KHÔNG** tự ý cắt `piotroski_f_score` trước khi hoàn thành sửa partial sum (`T2.4`) và đo lại gain trên nhãn sạch `M2`.
- **KHÔNG** trộn `ANNUAL` vào tập huấn luyện `QUARTER` trong V1 (hoãn sang V2 `ANNUAL-685`).
- **Mọi thay đổi feature/model đều bị chặn bởi cổng thống kê hợp lệ:** Paired issuer-clustered bootstrap 95% CI trên $\Delta\text{PR-AUC} = \text{PR}(M_{\text{new}}) - \text{PR}(M_{\text{base}})$ loại trừ `0` (hoặc cải thiện rõ trên yearly-mean + giảm variance mà không tụt pooled ngoài biên noise), kèm ngân sách giả thuyết đã đăng ký trước (chỉ thử 4 tổ hợp đã định rõ tại `T2.5`–`T2.6`, không grid-search mò mẫm trên Test 2025!).

## Review Focus
1. **Non-monotone cliff ở `interest_coverage` (`T2.1`):** DN lãi có lãi vay `0 đ` (`NO_INTEREST_EXPENSE`) và DN lãi có lãi vay `50 triệu đ` (`TINY_DENOMINATOR`) phải nhận cùng mức trần thuận lợi (không để rơi từ `153,71` xuống median `4,85`); ngược lại DN **lỗ** (`ebit_ttm <= 0`) với `TINY_DENOMINATOR` KHÔNG được nhận giá trị thuận lợi!
2. **Insolvency vs Direct-CF Disentanglement (`T2.2`):** DN có `NEGATIVE_OR_ZERO_EQUITY` (`35,6%` distress) hoặc `NON_POSITIVE_EBITDA` (`38,7%` distress) phải có cờ nhị phân tường minh tách rời hoàn toàn khỏi `MISSING_DEPRECIATION_DIRECT_CF` (`8,9%` distress) và khỏi private-credit missing market features.
3. **B-06 Test Feature Materialization (`T2.6`):** Khi chạy Walk-Forward cho năm `2021`, `test_raw` phải dùng `feature_as_of = min(as_of, date(2022, 5, 1))` (cuối mùa công bố FY2021) để chặn ICB 2026 và override cross-provider năm 2023–2026, đồng thời **vẫn giữ 100% các quý hợp lệ của năm 2021** và vẫn dùng `as_of` để chấm nhãn 12 tháng tương lai `(a_t, a_t + 365d]`.
4. **B-07 Both Sites (`T2.6`):** Cả `temporal_split.py` (`attach_pit_sector_z_features`) LẪN `intermediates.py` (`_compute_pit_cross_sectional_asset_size_pct`) phải loại chính issuer đang xét ra khỏi pool cùng ngày (strictly `< cur_d` hoặc leave-one-issuer-out khi `pool_size >= 2`), và xử lý an toàn khi là doanh nghiệp nộp sớm nhất quý (`pool_other` rỗng → `None` cho `sector_z`, `50.0` cho percentile).
5. **Paired Bootstrap Cluster Alignment (`T3.1`):** Hai model so sánh trong `paired_cluster_bootstrap_delta` phải được bootstrap trên **CÙNG `drawn_clusters`** trong từng vòng lặp $b = 1..B$ để tận dụng hiệp phương sai dương $\text{Cov}(A, B) > 0$.

---

## PART A — Module M3: Features, Preprocessing & PIT (`ml-features-pit`)

### Task T2.1: Vá `TINY_DENOMINATOR` train-serve skew & chuẩn hóa cap thuận lợi cho `interest_coverage`

**Files:**
- Modify: `src/finintel/ml/unsupervised.py:178-183, 227-260`
- Test: `tests/unit/test_layer4_ml.py`

**Interfaces:**
- Consumes: `interest_coverage_flag ∈ {"NO_INTEREST_EXPENSE", "TINY_DENOMINATOR", ...}`, `ebit_ttm`.
- Produces:
  - `FAVORABLE_INTEREST_COVERAGE_FLAGS = frozenset({"NO_INTEREST_EXPENSE", "TINY_DENOMINATOR"})`.
  - Cap kinh tế có nguyên tắc thay cho p95 biến động mạnh (`153,71` → `99,88`): `INTEREST_COVERAGE_FAVORABLE_CAP = 30.0` (hoặc `min(self._p95, 30.0)` — khóa hằng số `min(float(self._p95), 30.0)` để vừa tuân dữ liệu train vừa chặn giá trị ngoại lai tùy ý `153,71`), áp dụng khi `(interest_coverage_flag in FAVORABLE_INTEREST_COVERAGE_FLAGS) & (ebit_ttm > 0)`.
  - Đảm bảo `interest_coverage_missing == 0.0` cho cả 2 cờ thuận lợi khi `ebit_ttm > 0`, và giữ `NULL` (cờ missing = `1.0`) khi `ebit_ttm <= 0` hoặc `ebit_ttm` null.

- [ ] **Step 1 (RED): Viết failing test trong `tests/unit/test_layer4_ml.py`**

```python
def test_preprocessor_treats_profitable_tiny_denominator_same_as_no_interest_expense() -> None:
    """Eliminates non-monotone cliff (153.71 -> 4.85) on interest_coverage (#2 booster feature)."""
    # Build train frame with healthy firms + profitable NO_INTEREST_EXPENSE + profitable TINY_DENOMINATOR + loss TINY_DENOMINATOR
    # Fit CrossSectionalPreprocessor and call impute()
    # Assert profitable TINY_DENOMINATOR imputed value == profitable NO_INTEREST_EXPENSE value <= 30.0
    # Assert both have interest_coverage_missing == 0.0
    # Assert loss-making (ebit_ttm <= 0) TINY_DENOMINATOR does NOT receive the favorable cap
```

- [ ] **Step 2 (Verify RED)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py -k "profitable_tiny_denominator" -v`  
Expected: **FAIL** (row `TINY_DENOMINATOR` bị impute xuống median và `interest_coverage_missing == 1.0`).

- [ ] **Step 3 (GREEN):** Cập nhật `unsupervised.py:178-183, 233-238` với hằng số `FAVORABLE_INTEREST_COVERAGE_FLAGS` và `INTEREST_COVERAGE_FAVORABLE_MAX = 30.0`.
- [ ] **Step 4 (Verify GREEN):** `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py tests/unit/test_layer4_ml_supervised.py -v` → **PASS 100%**.
- [ ] **Step 5 (Commit):** `git commit -m "fix(ml): align TINY_DENOMINATOR interest_coverage handling with NO_INTEREST_EXPENSE and cap favorable value"`

---

### Task T2.2: Tách cờ phá sản mẫu số âm (`is_negative_equity`, `is_non_positive_ebitda`) khỏi artefact báo cáo (`MISSING_DEPRECIATION_DIRECT_CF`)

**Files:**
- Modify: `src/finintel/analytics/ratios.py` (xuất 2 cờ chuẩn sạch kiểu `Float64` / `Int8`: `is_negative_equity` từ `equity <= 0 | parent_equity <= 0` và `is_non_positive_ebitda` từ `net_debt_to_ebitda_flag == "NON_POSITIVE_EBITDA"`)
- Modify: `src/finintel/ml/supervised/train.py:53-91` (khai báo trong `ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS` với monotone `+1` để kiểm định ablation, không làm vỡ 23-feature contract cũ cho đến khi vượt cổng ablation!)
- Test: `tests/unit/test_layer4_ml.py`

**Interfaces:**
- Produces: 2 cột deterministic trong `calculate_ratios(periods)`:
  - `is_negative_equity` (`Float64`, `1.0` khi `BS_TOTAL_EQUITY <= 0` hoặc `parent_equity <= 0`, `0.0` khi dương, `None` chỉ khi cả 2 input thiếu).
  - `is_non_positive_ebitda` (`Float64`, `1.0` khi `net_debt_to_ebitda_flag == "NON_POSITIVE_EBITDA"`, `0.0` khi `ebitda_ttm > 0`, `None` khi `MISSING_DEPRECIATION_DIRECT_CF` hoặc `MISSING_INPUT`).

- [ ] **Step 1 (RED): Viết failing test kiểm chứng tách biệt 3 trường hợp:**
  - DN vốn chủ âm → `is_negative_equity == 1.0`.
  - DN EBITDA ≤ 0 → `is_non_positive_ebitda == 1.0`.
  - DN trình bày lưu chuyển tiền tệ trực tiếp thiếu khấu hao (`MISSING_DEPRECIATION_DIRECT_CF`) → `is_non_positive_ebitda is None` (KHÔNG bị đánh dấu là EBITDA âm!).
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py -k "negative_equity_and_non_positive_ebitda_flags" -v`
- [ ] **Step 3 (GREEN):** Cài đặt 2 biểu thức thuần trong `ratios.py` và khai báo monotone `+1` trong `ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS` (`train.py`).
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py tests/unit/test_layer4_ml_supervised.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): separate negative-equity and non-positive-EBITDA insolvency flags from direct-CF missingness"`

---

### Task T2.3: Sửa dấu monotone constraint ngược chiều của `accruals_to_assets` (`+1` → `0` `UNCONSTRAINED`)

**Files:**
- Modify: `src/finintel/ml/supervised/train.py:58-66`
- Test: `tests/unit/test_layer4_ml_supervised.py`

**Interfaces:**
- Produces: Chuyển `"accruals_to_assets"` từ `POSITIVE` sang `UNCONSTRAINED` (`monotone = 0`) vì tương quan thực nghiệm âm trên cả train (`-0,091`) và test (`-0,050`) do DN VN gặp distress ghi nhận trích lập/lỗ khiến `NI << CFO` (accruals âm sâu).

- [ ] **Step 1 (RED): Viết failing test `test_accruals_to_assets_is_unconstrained_monotone`** assert `_constraints(("accruals_to_assets",)) == (0,)`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -k "accruals_to_assets_is_unconstrained" -v` (FAIL vì đang là `(1,)`).
- [ ] **Step 3 (GREEN):** Di chuyển `"accruals_to_assets"` từ `POSITIVE` sang `UNCONSTRAINED` tại `train.py:60-65`, giữ nguyên `len(BASE_FEATURES) == 23` và `len(SECTOR_ADJUSTED_FEATURES) == 23` (kiểm tra rõ bằng test!).
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "fix(ml): relax inverted monotone constraint on accruals_to_assets to unconstrained"`

---

### Task T2.4: Vá B-05 — Piotroski F-Score partial-sum có điều kiện (`>= 6/9` valid components)

**Files:**
- Modify: `src/finintel/ml/classical_scores.py:152-168`
- Test: `tests/unit/test_layer4_ml.py`

**Interfaces:**
- Produces: Hằng số `PIOTROSKI_MIN_VALID_COMPONENTS = 6`. Khi `piotroski_valid_components_count >= 6`, tính `piotroski_f_score` theo tổng chuẩn hóa quy đổi về thang `0..9` (`round(9.0 * valid_sum / valid_count)` ép về `Int8`) — hoặc tổng nguyên trên các thành phần hợp lệ kèm `piotroski_valid_components_count` (**CHỌN DỨT KHOÁT:** quy đổi tỷ lệ `round(9 * sum / count)` để thang đo `0..9` nhất quán giữa DN có `8/9` và `9/9` signals, không làm thiên lệch điểm thấp hơn 1 điểm chỉ vì thiếu 1 dòng lưu chuyển tiền tệ phát hành cổ phiếu!). Khi `valid_count < 6` → giữ `None`.

- [ ] **Step 1 (RED): Viết failing test `test_piotroski_f_score_computes_scaled_partial_score_at_6_to_8_signals`**
  - 8/9 signals đều `True` (1 signal `None`) → `piotroski_valid_components_count == 8` và `piotroski_f_score == 9` (không còn `None`!).
  - 6/9 signals với 4 `True` / 2 `False` → `piotroski_valid_components_count == 6` và `piotroski_f_score == 6`.
  - 5/9 signals → `piotroski_valid_components_count == 5` và `piotroski_f_score is None` (fail-closed dưới ngưỡng tối thiểu).
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py -k "piotroski_f_score_computes_scaled_partial" -v`
- [ ] **Step 3 (GREEN):** Cập nhật `src/finintel/ml/classical_scores.py:152-168` (lưu ý kiểm tra các test cũ trong `test_layer4_ml.py` có test case thiếu <6 hoặc 8/9 thành phần không và cập nhật rõ ràng).
- [ ] **Step 4 (Verify GREEN + Real-Data Check):** Chạy pytest + xác nhận trên active Snapshot 22 tỷ lệ null `piotroski_f_score` trên ML-scored rows giảm từ `18,14%` xuống `< 6%`.
- [ ] **Step 5 (Commit):** `git commit -m "fix(ml): compute scaled Piotroski F-score when at least 6 of 9 signals are valid"`

---

### Task T2.5: Bổ sung `ocf_to_total_debt` (Beaver 1966 #1) & Khung Ablation có log cho 4 giả thuyết đã đăng ký trước

**Files:**
- Modify: `src/finintel/analytics/ratios.py` (thêm `ocf_to_total_debt` + `ocf_to_total_debt_flag` với guard `NO_FINANCIAL_DEBT` khi `total_debt <= 0`)
- Modify: `src/finintel/storage/schemas.py` (nếu `FINANCIAL_RATIOS_SCHEMA` liệt kê tường minh các tỷ số — kiểm tra bằng grep trước khi sửa!)
- Modify: `src/finintel/ml/supervised/train.py:67-91` (thêm `"ocf_to_total_debt": -1` vào `ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS` và định nghĩa hằng số 4 tập ứng viên ablation: `BEAVER_INSOLVENCY_ABLATION_FEATURES`, `DELTA_4Q_ABLATION_FEATURES`, `SHUMWAY_MARKET_ABLATION_FEATURES`, `PARSIMONIOUS_VN_CORE_FEATURES`)
- Modify: `scripts/run_ml_eval_685.py` (thêm block chạy & lưu kết quả JSON đầy đủ cho các nhánh ablation vào `eval_summary_685.json`, giống hệt `walk_forward_merton_ablation`, chấm dứt tình trạng "comment nói fail nhưng không có số liệu"!)
- Test: `tests/unit/test_layer4_ml.py`, `tests/unit/test_layer4_ml_supervised.py`

- [ ] **Step 1 (RED): Viết failing tests**
  - `test_calculate_ratios_computes_ocf_to_total_debt_and_flags_zero_debt`: kiểm tra `cfo_ttm / total_debt` với `total_debt > 0`, và flag `"ZERO_OR_NEGATIVE_DENOMINATOR"` (hoặc `"NO_FINANCIAL_DEBT"`) khi `total_debt == 0`.
  - `test_ablation_feature_sets_all_have_monotone_definitions`: kiểm tra mọi feature trong 4 bộ ablation đều có ánh xạ monotone rõ ràng trong `NEGATIVE | POSITIVE | UNCONSTRAINED | ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py tests/unit/test_layer4_ml_supervised.py -k "ocf_to_total_debt or ablation_feature_sets" -v`
- [ ] **Step 3 (GREEN):** Cài đặt `ocf_to_total_debt` trong `ratios.py`, định nghĩa 4 bộ feature ablation trong `train.py`, và nối ghi JSON trong `run_ml_eval_685.py`.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py tests/unit/test_layer4_ml_supervised.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): add Beaver ocf_to_total_debt ratio and reproducible logged ablation feature sets"`

---

### Task T2.6: Vá PIT `B-06` (per-fold `test_end` feature materialization — KHÔNG dùng `test_start`!) & `B-07` (loại self-inclusion cùng ngày ở CẢ 2 vị trí)

**Files:**
- Modify: `src/finintel/ml/supervised/temporal_split.py:82-233, 431-573`
- Modify: `src/finintel/analytics/intermediates.py:961-1007`
- Test: `tests/unit/test_layer4_ml_supervised.py`, `tests/unit/test_ml_phase3_contracts.py`

**Interfaces:**
- Produces:
  - **B-06 (`temporal_split.py:446-573`):** Trong `build_pit_two_way_split(..., test_end: date | None = None, as_of: date)`, tính `test_feature_cutoff = min(as_of, test_end + timedelta(days=120))` khi `test_end is not None` (đủ cửa sổ công bố BCTC Q4 + kiểm toán theo TT96 cho toàn bộ các quý `< test_end`, nhưng chặn tuyệt đối ICB và bản ghi ghi đè từ các năm sau như 2025–2026!). Materialize **features** của `test_raw` tại `test_feature_cutoff`, còn **labels** (`build_distress_targets`) vẫn dùng `as_of` để đủ chân trời 365 ngày. Khi `test_end is None` (live split) giữ `test_feature_cutoff = as_of`.
  - **B-07 (`temporal_split.py:150-225` & `intermediates.py:961-1007`):** Khi tính `sector_z_*` và `cross_sectional_asset_size_pct` cho một dòng `(issuer_id, cur_d)`, chỉ dùng pool các đồng nghiệp có `_period_available_at < cur_d` HOẶC `_period_available_at == cur_d` nhưng **`issuer_id != row.issuer_id`** (leave-one-issuer-out!). Khi pool đồng nghiệp rỗng (`len(other_peers) == 0`): `sector_z_* = None`, `cross_sectional_asset_size_pct = 50.0`.

- [ ] **Step 1 (RED): Viết 3 failing tests**
  1. `test_b06_historical_test_fold_features_isolated_from_future_years_while_keeping_test_rows`: Tạo facts cho FY2021 và 1 bản ghi ICB/cross-provider cập nhật năm 2025 (`as_of = 2026-11-26`, `test_start = 2021-01-01`, `test_end = 2022-01-01`). Assert: (a) `test` **không rỗng** (giữ đủ các quý FY2021!), (b) `industry_level2` của FY2021 không bị leak ICB năm 2025, và (c) nhãn 12 tháng tương lai vẫn được chấm bằng `as_of`.
  2. `test_b07_sector_z_excludes_self_on_same_availability_date`: Tạo 2 issuer công bố cùng ngày `cur_d` (1 issuer có giá trị `10.0`, 1 issuer có `100.0`) + 1 issuer đơn lẻ nộp sớm nhất quý. Assert issuer đơn lẻ có `sector_z = None` (không còn `0.0` tự so với chính mình!), và với nhóm cùng ngày, thay đổi giá trị của issuer A **không làm đổi** `sector_z` của issuer B (vì A tự loại mình khi tính cho A, còn B loại B khi tính cho B!).
  3. `test_b07_asset_size_pct_excludes_self_on_same_availability_date`: Kiểm tra tương tự tại `_compute_pit_cross_sectional_asset_size_pct` (`intermediates.py`).

- [ ] **Step 2 (Verify RED)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml_phase3_contracts.py -k "test_b06_ or test_b07_" -v`  
Expected: **FAIL** cả 3 test.

- [ ] **Step 3 (GREEN):** Cài đặt sạch, tách helper `_compute_leave_one_out_z` (giữ độ phức tạp thời gian $O(N \log N)$ hoặc dùng mảng sắp xếp của pool cùng ngày — không để $O(N^2)$ chậm trên 38k dòng!).
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml_phase3_contracts.py tests/unit/test_layer4_ml.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "fix(ml): isolate historical test features at fold test_end cutoff (B-06) and remove same-day peer self-inclusion (B-07)"`

---

## PART B — Module M4: Evaluation & Serving Governance (`ml-eval-governance`)

### Task T3.1: Bổ sung Paired Issuer-Clustered Bootstrap 95% CI cho $\Delta\text{PR-AUC}$ & $\Delta\text{ROC-AUC}$ (Chuẩn Pawala 2026)

**Files:**
- Modify: `src/finintel/ml/supervised/train.py:1625-1885`
- Test: `tests/unit/test_layer4_ml_supervised.py`

**Interfaces:**
- Produces:
  - `paired_cluster_bootstrap_delta(y: NDArray[np.int8], score_a: NDArray[np.float64], score_b: NDArray[np.float64], issuer_ids: NDArray[Any], *, n_bootstrap: int = 1000, seed: int = 42) -> dict[str, Any]` trả về `{"delta_point": {"pr_auc": ..., "roc_auc": ..., "brier_score": ...}, "delta_ci95": {...}, "p_value_two_sided": {...}, "n_bootstrap_valid": int, "n_clusters": int}` với $\Delta = \text{metric}(A) - \text{metric}(B)$ tính trên **cùng `drawn_clusters`** trong từng draw $b$.
  - Gắn `paired_oos_comparisons` (`XGBoost_vs_Logit`, `XGBoost_vs_AltmanZ`, `Logit_vs_AltmanZ`) vào kết quả `evaluate_walk_forward(...)`.

- [ ] **Step 1 (RED): Viết failing test `test_paired_cluster_bootstrap_delta_uses_shared_draws_and_detects_gain`**
  - Chứng minh trên 2 model có hiệp phương sai cao (`score_a = score_b + signal_boost`), `delta_ci95["pr_auc"]` hẹp hơn nhiều so với 2 marginal CI rời nhau và loại trừ `0` (`lo > 0`).
  - Chứng minh khi `score_a == score_b`, `delta_point == 0.0` và `delta_ci95 == [0.0, 0.0]`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -k "paired_cluster_bootstrap_delta" -v`
- [ ] **Step 3 (GREEN):** Cài đặt `paired_cluster_bootstrap_delta` và gọi trong `evaluate_walk_forward`.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): add paired issuer-clustered bootstrap CI for model delta comparisons"`

---

### Task T3.2: Bổ sung Binned ECE (`ece_10_uniform`, `ece_10_quantile`) + Reliability Curve & Test 2025 CI + `unique_issuers` (`B-10`)

**Files:**
- Modify: `src/finintel/ml/supervised/train.py:1300-1535, 1870-1885`
- Test: `tests/unit/test_layer4_ml_supervised.py`

**Interfaces:**
- Produces:
  - `compute_calibration_ece(y: NDArray[np.int8], prob: NDArray[np.float64], *, n_bins: int = 10) -> dict[str, Any]` trả về `ece_uniform`, `ece_quantile`, `mean_predicted_prob`, `empirical_rate`, `pred_to_emp_ratio`, `bins_quantile: list[dict[str, float | int]]`.
  - Trong `evaluate_distress_models` (`evaluation_report.json` & `per_year[yr]["test"]`): thêm `unique_issuers: int` (tổng số issuer trong fold test, giải quyết `B-10`), `calibration_ece: dict[model_name, ...]`, và `cluster_bootstrap_ci95` (cho từng năm test `2025`, giải quyết `B-10`).

- [ ] **Step 1 (RED): Viết failing test** kiểm tra `compute_calibration_ece` trên xác suất hoàn hảo (`ece == 0.0`) và xác suất over-predict cố định `2×` (`pred_to_emp_ratio == 2.0`, `ece > 0`), và kiểm tra `evaluate_distress_models` xuất `unique_issuers` + `cluster_bootstrap_ci95`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -k "calibration_ece or test_fold_emits_unique_issuers_and_ci" -v`
- [ ] **Step 3 (GREEN):** Triển khai `compute_calibration_ece` và nối vào `evaluate_distress_models`.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml_phase3_contracts.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): add binned ECE, reliability bins, unique_issuers, and per-fold cluster CI"`

---

### Task T3.3: Lưu Global Feature Importance (Booster Gain + Exact TreeSHAP) vào `model_card_meta` (`B-11`)

**Files:**
- Modify: `src/finintel/ml/supervised/explain.py:350-369`
- Modify: `src/finintel/ml/tables.py:670-760`
- Test: `tests/unit/test_ml08_model_card.py`, `tests/unit/test_layer4_ml_supervised.py`

**Interfaces:**
- Produces:
  - `export_global_feature_importance(training: TrainingResult, reference_frame: pl.DataFrame) -> dict[str, Any]` kết hợp (a) booster `total_gain` share %, `weight` (split count) share %, `tree_coverage`, và (b) `explain_global_importance(...)` exact TreeSHAP folded theo 23 features gốc (nhất quán với `explain.py:128-133`).
  - Gắn key `"global_feature_importance"` vào payload của `build_model_card_payload` (`tables.py`).

- [ ] **Step 1 (RED): Viết failing test `test_model_card_persists_global_booster_gain_and_treeshap`** assert `model_card["global_feature_importance"]` có đầy đủ danh sách 23 features với `gain_share`, `split_share`, `mean_abs_shap`, và tổng `gain_share` xấp xỉ `1.0` (khi có ≥1 split).
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_ml08_model_card.py -k "global_booster_gain_and_treeshap" -v`
- [ ] **Step 3 (GREEN):** Triển khai `export_global_feature_importance` và gắn vào `build_model_card_payload`.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_ml08_model_card.py tests/unit/test_layer4_ml_supervised.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): persist global booster gain and TreeSHAP importance in model_card_meta"`

---

### Task T3.4: Luật Chọn Model bằng văn bản (`B-09`) & Gắn cờ `already_distressed_at_t` khi Serve Live (giải quyết Covariate Shift `26,9%` R1/R2)

**Files:**
- Modify: `src/finintel/ml/supervised/train.py` (thêm hàm thuần `select_champion_model(walk_forward_report: dict[str, Any], *, min_practical_delta: float = 0.01) -> dict[str, Any]`)
- Modify: `src/finintel/ml/tables.py` (gắn `model_selection_decision` vào model card + xuất cột/cờ trạng thái `active_regulatory_distress` từ `regulatory_events` vào `ML_SCORES_SCHEMA` hoặc `serving` response để không bao giờ chấm `R1/R2` im lặng cho DN đang bị kiểm soát/hạn chế giao dịch!)
- Modify: `src/finintel/storage/schemas.py` (thêm `"active_regulatory_distress": pl.Boolean` nullable nếu được duyệt gắn vào `ML_SCORES_SCHEMA`)
- Test: `tests/unit/test_layer4_ml_supervised.py`, `tests/unit/test_ml08_model_card.py`

**Interfaces:**
- Produces:
  - `select_champion_model(...)` áp dụng quy tắc rõ ràng:
    1. So sánh `XGBoost` vs `Baseline_2_Logit` bằng `paired_oos_comparisons["XGBoost_vs_Logit"]["delta_ci95"]["pr_auc"]`.
    2. Nếu `lo > 0` và `delta_point >= min_practical_delta` → chọn `"XGBoost"`.
    3. Nếu `hi < 0` và `delta_point <= -min_practical_delta` → chọn `"Baseline_2_Logit"`.
    4. Nếu CI chứa `0` (khác biệt không có ý nghĩa thống kê) → ghi nhận `"STATISTICAL_TIE"`, tie-break theo `ROC-AUC` + `F2` + explainability, và ghi rõ lý do vào `model_card["model_selection_decision"]` (không còn chọn ngầm không giải thích!).
  - Khi scoring live, gắn cờ `active_regulatory_distress: bool` PIT-causal theo `regulatory_events` để UI/API phân biệt rõ DN *chưa* distressed (on-distribution cho model onset) vs DN *đang* distressed (out-of-distribution cho model onset).

- [ ] **Step 1 (RED): Viết failing tests** cho 3 nhánh của `select_champion_model` (`XGB_WINS`, `LOGIT_WINS`, `STATISTICAL_TIE`) và test `active_regulatory_distress == True` khi issuer có event đang mở tại `a_t`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml08_model_card.py -k "select_champion_model or active_regulatory_distress" -v`
- [ ] **Step 3 (GREEN):** Cài đặt sạch, giữ backward-compatible cho trường hợp `regulatory_events is None`.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml08_model_card.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): add statistical model selection decision rule and live active_regulatory_distress flag"`

---

### Task T3.5: Lưu Labeled Frames / Feature Deciles + Replicate Protocol-Matched Benchmark (Pawala Leakage Diagnostic)

**Files:**
- Modify: `scripts/run_ml_eval_685.py` (lưu `train_feature_deciles.json` + `test_feature_deciles.json` + `train_vs_test_23feat_psi.json` vào thư mục run artifact để theo dõi drift đủ 23 features tự động mỗi lần chạy — giải quyết triệt để O2!)
- Test: `tests/unit/test_ml03b_universe_expansion.py`

- [ ] **Step 1 (RED): Viết unit test** xác nhận `compute_train_test_feature_drift_summary(train_df, test_df, features=SECTOR_ADJUSTED_FEATURES)` xuất đủ `23` feature PSI, `mean_psi`, `max_psi`, và `features_above_0_10`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_ml03b_universe_expansion.py -k "train_test_feature_drift_summary" -v`
- [ ] **Step 3 (GREEN):** Cài đặt helper dùng lại `_population_stability_index` của `mrm_tt99.py` (DRY!), gọi trong `run_ml_eval_685.py`.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_ml03b_universe_expansion.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): persist 23-feature train-vs-test PSI diagnostics in every ML run artifact"`

---

### Task T3.6: End-to-End Real-Data Verification Gate & Báo cáo Quyết định Publish `v3` (Ask-First Gate trước khi đụng Golden Snapshot)

**Files:**
- Run (read-only / sandbox output dir): `scripts/run_ml_eval_685.py` với ledger sạch từ `M2` và code từ `M1–M4`.
- Output artifact: `.superpowers/sdd/ml-v3/v3_e2e_verification_report.md` (trình Human Partner duyệt trước khi publish vào `data/lakehouse/`).

- [ ] **Step 1:** Chạy toàn bộ `tests/unit`: `.venv\Scripts\python.exe -m pytest tests/unit -v` (yêu cầu **100% PASS**, 0 skipped mới, 0 warning mới).
- [ ] **Step 2:** Chạy `scripts/run_ml_eval_685.py` vào thư mục output sandbox (KHÔNG ghi đè `data/lakehouse/` khi chưa được duyệt), xuất đầy đủ:
  1. Bảng Walk-Forward 2021–2025 (cả `exact` và `expanded`), 5/5 năm chạy thành công dưới `PURGED_TEMPORAL_OOF`, kèm `positive_rows`, `unique_positive_issuers`, `pooled_point.f2_score > 0`, `ci95["f2_score"]`.
  2. Bảng **Paired Cluster Bootstrap $\Delta\text{PR-AUC}$** cho 4 tổ hợp ablation (`T2.5`) và so sánh 3 model (`AltmanZ`, `Logit`, `XGBoost`) + kết quả `select_champion_model`.
  3. Bảng ECE, reliability bins, kiểm tra tính đơn điệu `R1 → R5`, PSI đủ 23 features, và `global_feature_importance` (booster gain + exact TreeSHAP).
  4. Xác nhận `ml_scores_and_explanations` có đủ `OUT_OF_SAMPLE_WALK_FORWARD > 0` cho 2021–2024 và mọi dòng đều có `run_id` + `model_version == "xgboost-layer4b-v3"`.
  5. Chạy lặp lại 1 lần nữa trên cùng seed/data để chứng minh **100% tái lập được từ `HEAD`**.
- [ ] **Step 3 (ASK FIRST GATE):** Trình toàn bộ bảng bằng chứng tươi + danh sách `Ruling:` cho Human Partner duyệt:
  - Quyết định bộ feature cuối cùng (dựa trên paired CI).
  - Quyết định champion model (`XGBoost` vs `Baseline_2_Logit`).
  - Cho phép rebuild & publish golden snapshot `v3` vào `data/lakehouse/` và merge branch.
