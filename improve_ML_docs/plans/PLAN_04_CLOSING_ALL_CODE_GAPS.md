# Plan 04: Closing All Remaining ML Code Gaps, Prior-Shift Calibration & Dual-Agent Annotation (`ml-code-hardening`)

> **For agentic workers:** REQUIRED SUB-SKILL: Execute task-by-task via [`02_ORCHESTRATION_LOOP_PROTOCOL.md`](../02_ORCHESTRATION_LOOP_PROTOCOL.md) (Superpowers `subagent-driven-development` + strict `test-driven-development` + Review Debate + Coordinator Deep Re-Review). **Phụ thuộc:** Hoàn tất `PLAN_01` (`T0.1`–`T0.6`), `PLAN_02` (`T1.1`–`T1.3`), và `PLAN_03` (`T2.1`–`T3.2`).

**Goal:** Đóng kín **100% 4 lỗi code còn sót lại** ở tầng ML (ngoại lai thiên văn ở turnover/CCC/FCF/rev-growth, 2 biên PIT restatement `t-8` & loss-streak, thống nhất `strict_years` & dọn docstring chết ở 10 module), triển khai lớp hiệu chỉnh **Prior-Shift Calibration (Saerens, Latinne & Decaestecker 2002)** giải quyết tận gốc over-prediction `1,82×–2,37×` ở R1–R3, và tự động hóa **85–90% công đoạn `T1.4`** bằng Dual-Agent Annotation + Cohen's κ (Gilardi et al. 2023).

**Architecture:** Giữ nguyên mọi hợp đồng V1, chỉ thêm các hàm thuần nhỏ, cô lập, dễ kiểm chứng: (1) mở rộng `tiny_floor` cho 5 tỷ số bị ngoại lai thiên văn trong `ratios.py`, (2) siết PIT timestamp trong `classical_scores.py` và `intermediates.py`, (3) thêm `adjust_prior_shift_probabilities` strictly causal (dùng rolling historical prior `< test_start`, **0% test-set prior peeking**!), và (4) bổ sung module chấm đồng thuận Cohen's κ vào `scripts/audit_regulatory_classifier.py`.

**Tech Stack:** Python 3.11 (`.venv\Scripts\python.exe`), Polars, NumPy, SciPy, Pytest.

**Spec:** [`improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md`](../01_SPEC_ML_IMPROVEMENT_V1.md)  
**Knowledge Base:** [`improve_ML_docs/03_KNOWLEDGE_BASE_AND_REFERENCES.md`](../03_KNOWLEDGE_BASE_AND_REFERENCES.md)

## Global Constraints
- **ZERO test-set prior peeking trong SLD prior-shift (`T4.4`):** `target_prior` khi đánh giá Out-of-Sample PHẢI ước lượng strictly từ quá khứ gần (ví dụ rolling 8 quý cuối có nhãn đáo hạn `<= test_start`) hoặc thuật toán SLD EM **chỉ dùng xác suất dự báo unlabeled** của tập mới (không bao giờ dùng `y_test.mean()`!).
- **Ranking invariance (`T4.4`):** Phép dịch log-odds Bayes đơn điệu dương **KHÔNG ĐƯỢC** làm thay đổi `ROC-AUC` hoặc `PR-AUC` (chênh lệch phải `< 1e-12`).
- **Không làm hỏng doanh nghiệp bình thường (`T4.1`):** `tiny_floor` chỉ chặn các mẫu số vi mô gây ngoại lai `> 10^5` (ví dụ doanh thu `600 VND` của `LCM` tạo `CCC = 1,04×10¹⁰`), tuyệt đối không lọc nhầm doanh nghiệp nhỏ hợp lệ.
- **TDD bất khả xâm phạm:** RED → Verify RED → GREEN → Verify GREEN + regression suite → Commit.

## Review Focus
1. **SLD prior-shift boundary (`T4.4`):** Khi `source_prior` hoặc `target_prior` tiến gần `0` hay `1` (hoặc `prob ∈ {0.0, 1.0}`), phép biến đổi logit phải clip an toàn `[1e-6, 1 - 1e-6]` chống `inf`/`NaN`, và khi `target_prior == source_prior` phải là hàm đồng nhất (`max|p_adj - p| < 1e-12`).
2. **Historical restatement loss-streak (`T4.2`):** Nếu quý `q-1` có `revision_no=1` lỗ `-10B` (avail `2021-04-20`) và `revision_no=2` sửa thành `-8B` (avail `2022-04-01`), thì tại quý `q` (avail `2021-07-25`), hàm phải chọn đúng `revision_no=1` (`<= 2021-07-25`) chứ không được cắt đứt chuỗi lỗ do nhìn thấy `revision_no=2` của năm 2022!
3. **Piotroski `t-8` PIT (`T4.2`):** Nếu bản ghi `t-8` có `_period_available_at > row._period_available_at`, tín hiệu phụ thuộc `t-8` (hoặc `_lt_leverage_prior`) phải là `None` chứ không được rò rỉ tương lai.
4. **Turnover floor cascade (`T4.1`):** Khi `inventory_turnover`/`receivables_turnover`/`payables_turnover` bị gắn cờ `TINY_DENOMINATOR`, `_days_and_cycle` phải truyền đúng cờ lỗi sang `dio`/`dso`/`dpo` và `cash_conversion_cycle` thay vì chia cho số `1e-9` gây tràn số.
5. **Dual-Agent blinding (`T4.5`):** Bản xuất cho Agent Annotator A và Agent Annotator B trong `T1.4` TUYỆT ĐỐI KHÔNG chứa cột dự đoán của regex classifier cũ/mới để tránh confirmation bias.

---

### Task T4.1: Vá nửa sau `B-14` — Thêm `tiny_floor` khử ngoại lai thiên văn trong `financial_ratios` (`dio`, `dpo`, `ccc`, `fcf_to_revenue`, `revenue_growth_yoy`)

**Files:**
- Modify: `src/finintel/analytics/ratios.py:85-95, 175-241, 420-470`
- Test: `tests/unit/test_layer4_ml.py`

**Interfaces:**
- Produces:
  - Dùng `MIN_REVENUE_DENOMINATOR_VND` (đã có tại `ratios.py:89` = `1e9` VND) cho `fcf_to_revenue` (`:445`), `receivables_turnover` (`:429`, kiểm trên `average(TRADE_RECEIVABLES)` hoặc `revenue` nhỏ — cẩn thận: ở `dso = 365 / (revenue / avg_receivables) = 365 * avg_receivables / revenue`, ngoại lai `1,04×10¹⁰` của `LCM` sinh ra do `revenue = 600 VND` làm `receivables_turnover = 3,5e-8`!).
  - Do đó định nghĩa hằng số rõ ràng `MIN_TURNOVER_FOR_DAYS = 1e-3` (tương ứng trần kinh tế `365.000` ngày — hoặc `MIN_REVENUE_DENOMINATOR_VND` trên `revenue` cho `dso`, `MIN_COGS_DENOMINATOR_VND = 1e8` cho `dio`/`dpo`, và `MIN_REVENUE_DENOMINATOR_VND` cho `fcf_to_revenue` & `revenue_growth_yoy` trên `prior_revenue`).
  - Trong `_days_and_cycle` (`ratios.py:197-241`): khi `value < MIN_TURNOVER_FOR_DAYS` (hoặc `value <= 0`), gắn cờ `Flag.TINY_DENOMINATOR` (khi `0 < value < MIN_TURNOVER_FOR_DAYS`) và trả `None` cho `dio`/`dso`/`dpo` → `cash_conversion_cycle` tự động nhận `None` + cờ `TINY_DENOMINATOR`.

- [ ] **Step 1 (RED): Viết failing test `test_ratios_guard_blocks_astronomical_ccc_fcf_and_rev_growth_outliers`**
  - Tái hiện đúng trường hợp thật của `LCM` Q3/2026 (`net_revenue_ttm = 600.0 VND`, `avg_receivables = 1.7e10 VND` → hiện cho `dso = 1.0376e10`, `ccc = 1.0376e10`).
  - Thêm case `prior_revenue = 500.0 VND`, `current_revenue = 1.3e12 VND` (`revenue_growth_yoy = 2.6e9`) và `fcf_ttm = -1.3e13, revenue = 600.0` (`fcf_to_revenue = -2.2e10`).
  - Assert tất cả 3 trường hợp trả về `None` kèm `*_flag == "TINY_DENOMINATOR"`, trong khi DN bình thường (`revenue = 50e9`, `turnover = 4.0`) giữ nguyên kết quả chính xác đến `1e-9`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py -k "astronomical_ccc_fcf" -v`
- [ ] **Step 3 (GREEN):** Cập nhật `ratios.py:175-241, 445, 465`.
- [ ] **Step 4 (Verify GREEN + Real-Data Check):** Chạy pytest + xác nhận trên active Snapshot 22 số dòng `|CCC| > 100.000` giảm về `0` và `max(|fcf_to_revenue|)`, `max(|revenue_growth_yoy|)` không còn vượt `10^6`.
- [ ] **Step 5 (Commit):** `git commit -m "fix(analytics): apply tiny denominator floors to CCC days, fcf_to_revenue, and revenue_growth_yoy"`

---

### Task T4.2: Vá 2 lỗi PIT restatement tiềm ẩn (`classical_scores.py` `t-8` & `intermediates.py` loss-streak)

**Files:**
- Modify: `src/finintel/ml/classical_scores.py:100-155`
- Modify: `src/finintel/analytics/intermediates.py:880-958`
- Test: `tests/unit/test_layer4_ml.py`, `tests/unit/test_ml_phase3_contracts.py`

**Interfaces:**
- Produces:
  - Trong `intermediates.py:_compute_consecutive_loss_quarters` (`:880-958`): thay vì `ni_map[(iss, scope, q_idx)] = (val, avail)` ghi đè bằng `.unique(..., keep="last")`, lưu danh sách các revision theo thứ tự `REVISION_ORDER` cho mỗi `(iss, scope, q_idx)`, và khi tính chuỗi lỗ cho quý `q` tại mốc `a_t`, viết helper `_latest_visible_ni(revisions, a_t) -> float | None` chọn revision mới nhất có `effective_available_at <= a_t`.
  - Trong `classical_scores.py`: khi dùng `with_prior_year` cho các tín hiệu Piotroski (`roa_prior`, `_lt_leverage_prior`, `current_ratio_prior`, `gross_margin_prior`, `asset_turnover_prior`), mang theo `_period_available_at_prior` và đặt điều kiện `_period_available_at_prior <= _period_available_at` (nếu `prior` công bố/restate muộn hơn `row._period_available_at` → tín hiệu thành phần đó là `None`!).

- [ ] **Step 1 (RED): Viết 2 failing tests**
  1. `test_consecutive_loss_quarters_survives_later_restatement_of_prior_quarter`: Quý `2021Q1` có `revision_no=1` lỗ `-10B` (`avail=2021-04-20`) và `revision_no=2` sửa thành `-8B` (`avail=2022-04-15`). Quý `2021Q2` lỗ `-12B` (`avail=2021-07-25`). Assert `2021Q2` có `consecutive_loss_quarters == 2.0` (hiện bị cắt nhầm về `1.0`!).
  2. `test_piotroski_prior_signal_nulls_if_prior_period_available_after_current`: Tạo row `t` (`avail=2022-04-20`) có `t-4` bị restate muộn (`avail=2022-08-01`) → assert tín hiệu delta tương ứng không dùng giá trị tương lai đó.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py tests/unit/test_ml_phase3_contracts.py -k "later_restatement_of_prior_quarter or prior_period_available_after_current" -v`
- [ ] **Step 3 (GREEN):** Triển khai `_latest_visible_ni` trong `intermediates.py` và PIT prior guard trong `classical_scores.py`.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py tests/unit/test_ml_phase3_contracts.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "fix(pit): preserve historical revisions in loss-streak and guard Piotroski prior-period availability"`

---

### Task T4.3: Thống nhất hành vi `strict_years` (`O9`) & Dọn docstring chết ở 10 module `src/` (`B-11`)

**Files:**
- Modify: `src/finintel/ml/tables.py:645-665` (ghi log cảnh báo rõ ràng + lưu `skipped_years_reasons: dict[str, str]` vào `model_card["walk_forward"]` khi `strict_years=False` bỏ qua một năm, thay vì nuốt exception im lặng)
- Modify: `src/finintel/ml/supervised/train.py:1697-1725` (trả thêm `skipped_year_reasons: dict[str, str]` trong `evaluate_walk_forward`)
- Modify docstrings (chỉ docstring, không đổi logic): 10 module `src/` (`analytics/vas_defaults.py`, `ml/__init__.py`, `ml/supervised/__init__.py`, `ml/supervised/target.py`, `ml/supervised/temporal_split.py`, `ml/supervised/train.py`, `ml/tables.py`, `ml/unsupervised.py`, `pipeline/analytics.py`, `transform/_ml_context.py`) + `tests/unit/test_layer4_ml.py`, `tests/unit/test_layer4_ml_supervised.py` thay tham chiếu doc đã xóa (`LAYER_4_ANALYTICS_AND_ML.md`, `02_ML_DATASET_AND_LABELING_PLAN.md`) bằng `improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md`.
- Test: `tests/unit/test_layer4_ml_supervised.py`

- [ ] **Step 1 (RED): Viết failing tests**
  1. `test_walk_forward_records_skipped_year_reasons_when_not_strict`: Khi `strict_years=False` và 1 năm thiếu dữ liệu, `report["skipped_year_reasons"][str(year)]` phải chứa lý do lỗi cụ thể (không rỗng).
  2. `test_no_src_module_cites_deleted_ml_design_docs`: Quét `src/finintel/**/*.py` xác nhận `0` tham chiếu tới `LAYER_4_ANALYTICS_AND_ML.md` và `02_ML_DATASET_AND_LABELING_PLAN.md`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -k "skipped_year_reasons or deleted_ml_design_docs" -v`
- [ ] **Step 3 (GREEN):** Cập nhật `train.py`, `tables.py`, và 12 file docstrings.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml.py tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml08_model_card.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "chore(ml): record skipped walk-forward year reasons and fix stale design doc references"`

---

### Task T4.4: Hiệu chỉnh Prior-Shift Calibration theo Saerens, Latinne & Decaestecker (2002)

**Files:**
- Modify: `src/finintel/ml/supervised/train.py:120-280, 1140-1245`
- Test: `tests/unit/test_layer4_ml_supervised.py`

**Interfaces:**
- Consumes: `MarginPlattCalibrator`, `train_prevalence`, rolling recent 8-quarter empirical prevalence strictly `< test_start` (`recent_train_prevalence`).
- Produces:
  - `adjust_prior_shift_probabilities(prob: NDArray[np.float64], *, source_prior: float, target_prior: float) -> NDArray[np.float64]`:
    $$\text{logit}(p_{\text{adj}}) = \text{logit}(p) + \ln\frac{\pi_{\text{target}}(1 - \pi_{\text{source}})}{\pi_{\text{source}}(1 - \pi_{\text{target}})}$$
  - `estimate_sld_em_prior(prob: NDArray[np.float64], *, source_prior: float, max_iter: int = 100, tol: float = 1e-6) -> tuple[float, NDArray[np.float64]]`: thuật toán EM không giám sát (unlabeled) của **Saerens, Latinne & Decaestecker (2002, *Neural Computation* 14(1):21–41)** để so sánh ablation với rolling recent-8Q prior!
  - Ghi nhận trong `evaluate_walk_forward`: báo cáo song song `ece_raw_platt` vs `ece_prior_adjusted_recent8q` vs `ece_sld_em` (cùng Brier & BSS), **chỉ bật prior adjustment vào production nếu giảm ECE có ý nghĩa và không làm giảm BSS trên Walk-Forward 2021–2025**.

- [ ] **Step 1 (RED): Viết 3 failing tests trong `tests/unit/test_layer4_ml_supervised.py`**
  1. `test_adjust_prior_shift_preserves_ranking_and_reanchors_mean_prob`: Cho xác suất calibrated ở `source_prior = 0.0694`, dịch về `target_prior = 0.0373` → assert `roc_auc` và `pr_auc` không đổi (`< 1e-12`), `mean(p_adj) < mean(p)` và gần `0.0373`, không có `NaN`/`inf` kể cả ở biên `0.0`/`1.0`.
  2. `test_adjust_prior_shift_identity_when_priors_equal`: `max|p_adj - p| < 1e-12`.
  3. `test_estimate_sld_em_prior_recovers_shifted_unlabeled_prevalence`: Tạo mẫu xác suất calibrated ở `source_prior = 0.10`, lấy mẫu lại với true prior `0.03` (KHÔNG đưa nhãn vào hàm!) → assert `abs(est_prior - 0.03) < 0.015` và `ece(y, p_sld) < ece(y, p_raw)`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -k "prior_shift or sld_em_prior" -v`
- [ ] **Step 3 (GREEN):** Cài đặt 2 hàm thuần gọn sạch trong `train.py`, nối vào báo cáo diagnostic của `evaluate_walk_forward`.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml_phase3_contracts.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): add Saerens-2002 prior-shift probability adjustment and unlabeled SLD EM diagnostics"`

---

### Task T4.5: Tự động hóa Dual-Agent Annotation + Cohen's κ cho `T1.4` (Gilardi et al. 2023 *PNAS*)

**Files:**
- Modify: `scripts/audit_regulatory_classifier.py` (tạo ở `T1.3`)
- Create: `improve_ML_docs/prompts/06_HEADLINE_ANNOTATOR_RUBRIC_PROMPT.md` (rubric pháp lý chuẩn hóa theo Nghị định 155/2020 & QĐ 22/VNX cho 2 Agent Annotator độc lập)
- Test: `tests/unit/test_regulatory_events_collector.py`

**Interfaces:**
- Produces:
  - `compute_inter_annotator_agreement(df_a: pl.DataFrame, df_b: pl.DataFrame) -> dict[str, Any]` trả về `cohen_kappa_kind`, `cohen_kappa_event_type`, `exact_agreement_rate`, `disagreement_count`, và xuất `disagreements_for_human_review.csv` (chỉ các dòng A ≠ B hoặc `confidence == "LOW"`, rút gọn từ `240` dòng xuống ~`15–30` dòng cần Human Partner chốt).
  - Xác nhận file export cho Annotator A & B **không chứa** cột dự đoán của classifier (`predicted_kind`, `predicted_event_type`).

- [ ] **Step 1 (RED): Viết failing test `test_dual_annotator_cohen_kappa_and_disagreement_filter`** kiểm tra công thức Cohen's κ khớp `sklearn.metrics.cohen_kappa_score` (đến `1e-9`) và kiểm tra file disagreement lọc đúng các dòng A ≠ B + không leak cột predicted.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_regulatory_events_collector.py -k "dual_annotator_cohen_kappa" -v`
- [ ] **Step 3 (GREEN):** Cài đặt trong `scripts/audit_regulatory_classifier.py` và viết rubric ngắn gọn, không mơ hồ tại `improve_ML_docs/prompts/06_HEADLINE_ANNOTATOR_RUBRIC_PROMPT.md`.
- [ ] **Step 4 (Verify GREEN)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_regulatory_events_collector.py -v`
- [ ] **Step 5 (Commit):** `git commit -m "feat(labels): add dual-annotator Cohen kappa evaluation and disagreement triage for T1.4"`
