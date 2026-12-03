# Plan 05: New Signal Modalities, PIT Peer Clustering & Full Universe Coverage (`ml-v2-signals-coverage`)

> **For agentic workers:** REQUIRED SUB-SKILL: Execute task-by-task via [`02_ORCHESTRATION_LOOP_PROTOCOL.md`](../02_ORCHESTRATION_LOOP_PROTOCOL.md) (Superpowers `subagent-driven-development` + strict `test-driven-development` + Review Debate + Coordinator Deep Re-Review). **Phụ thuộc:** Hoàn tất toàn bộ `V1` (`PLAN_01`–`PLAN_03`) và `PLAN_04` (`T4.1`–`T4.5`) để có nền nhãn sạch & cổng paired cluster bootstrap CI đáng tin cậy.

**Goal:** Vượt qua trần thông tin của mô hình BCTC kế toán thuần bằng cách khai thác **3 nguồn dữ liệu đã có sẵn ngay trên đĩa** (`2.009.035` dòng `market_prices.parquet`, `786.587` tin tức `raw_regulatory/` + `112` `AuditOpinionRecord`, và `638.940` dòng `ANNUAL` phủ `685/685` DN), khôi phục chuẩn hóa đồng nghiệp PIT-safe không cần lịch sử ICB (Hoberg & Phillips 2016), xây dựng track `ANNUAL-685` + tùy chọn khôi phục BCTC quý CafeF PDF bằng **Docling** có cổng kế toán tự động, và định lượng Survivorship Bias lịch sử 2018–2025 qua Firecrawl/công bố sàn.

**Architecture:** Mỗi nguồn tín hiệu mới sống trong một module độc lập, thuần hàm, PIT-strict (`event_date / trade_date <= a_t`, `0%` leakage vào nhãn tương lai), được kiểm định nghiêm ngặt qua **paired issuer-clustered bootstrap 95% CI trên $\Delta\text{PR-AUC}$** trước khi được phép thăng cấp vào feature set chính thức. Track `ANNUAL-685` tách biệt hoàn toàn khỏi pipeline `QUARTER` (không bao giờ trộn tần suất báo cáo).

**Tech Stack:** Python 3.11 (`.venv\Scripts\python.exe`), Polars, NumPy, SciPy, XGBoost, Scikit-learn, Pytest; Optional Ask-First dependency ở `T5.5b`: `docling` (`github.com/docling-project/docling`); Optional MCP ở `T5.6`: `firecrawl`.

**Spec:** [`improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md`](../01_SPEC_ML_IMPROVEMENT_V1.md)  
**Knowledge Base:** [`improve_ML_docs/03_KNOWLEDGE_BASE_AND_REFERENCES.md`](../03_KNOWLEDGE_BASE_AND_REFERENCES.md)

## Global Constraints
- **Strict PIT Causality (`GATE-ML-2`):**
  - Biến thị trường (`T5.1`) chỉ được dùng giá có `trade_date <= _period_available_at` ($a_t$).
  - Biến tin tức/kiểm toán (`T5.2`) chỉ được dùng tin có `event_date <= _period_available_at` ($a_t$), và **TUYỆT ĐỐI KHÔNG** dùng bất kỳ sự kiện nào thuộc 5 loại nhãn Mode B (`CONTROL`, `TRADING_RESTRICTION`, `SUSPENSION`, `FORCED_DELISTING`, `ADVERSE_OR_DISCLAIMER_AUDIT`) làm feature cho bài toán dự báo onset (chỉ dùng `WARNING`, `EXCEPT_FOR`, `GOING_CONCERN`, xin gia hạn nộp, đổi kiểm toán viên, biến động nhân sự cấp cao!).
  - Q4 Audit-Adjustment (`T5.3`) chỉ dùng BCTC `ANNUAL` có `effective_available_at <= _period_available_at` ($a_t$).
  - PIT Peer Clustering (`T5.4`) fit `PCA + K-Means` **chỉ trên tập train** (`<= test_start`) và transform sang test (0% leakage!).
- **Strict Separation of `ANNUAL-685` (`T5.5a`):** Tuyệt đối không trộn dòng `ANNUAL` vào tập huấn luyện `QUARTER`; mọi đánh giá `ANNUAL-685` phải báo cáo tách biệt cho (a) toàn bộ `685` DN và (b) lát cắt `87` DN UPCOM annual-only.
- **Zero-Hallucination PDF Extraction (`T5.5b`):** Mọi bảng trích từ PDF CafeF qua Docling PHẢI qua cổng cân đối kế toán tự động (`|Assets - (Liabilities + Equity)| / Assets <= 0.005`) — bản nào không cân đối bị quarantine, tuyệt đối không nạp vào curated facts.
- **Ask-First Gate trước khi cài thêm package mới** (`docling`) vào `.venv`.

## Review Focus
1. **Label-to-Feature Contamination (`T5.2`):** Đảm bảo `audit_qualified_or_gc_count_8q` chỉ đếm `EXCEPT_FOR` và `GOING_CONCERN` (cấm gộp `DISCLAIMER` hay `ADVERSE` vốn nằm trong nhãn Mode B!); đảm bảo `prior_warning_active_at_t` chỉ bắt diện **`CẢNH BÁO` (`WARNING`)** và loại trừ các câu có `kiểm soát`/`hạn chế giao dịch` (tránh lặp lại `already_distressed_at_t`).
2. **Thin Trading & Zero-Volume Distortion (`T5.1`):** Cổ phiếu UPCOM/HNX có nhiều ngày `volume == 0` hoặc khoảng trống giao dịch dài; phải xử lý an toàn chia cho 0, yêu cầu tối thiểu `>= 60` ngày giao dịch có giá trong cửa sổ 252 ngày lịch mới tính `idiosyncratic_volatility_1y`, và báo cáo rõ tỷ lệ coverage theo từng sàn (`HOSE / HNX / UPCOM`).
3. **Q4 Annual Availability Lag (`T5.3`):** BCTC `ANNUAL` năm $Y$ thường công bố vào tháng 3–4 năm $Y+1$; do đó ở các quý Q1–Q4 năm $Y$, `q4_audit_net_income_gap_to_assets` chỉ được nhìn thấy BCTC năm $Y-1$ (hoặc năm mới nhất có `effective_available_at <= a_t`), tuyệt đối không dùng `ANNUAL` năm $Y$ cho các quý của năm $Y$!
4. **Peer Cluster Degeneracy (`T5.4`):** Nếu một cluster K-Means có `< 10` quan sát (hoặc `IQR == 0`), peer Z-score và peer median phải fallback an toàn về global median/IQR (không sinh `NaN`/`inf` hay chia cho 0).
5. **ANNUAL-685 Purging Horizon (`T5.5a`):** Với tần suất năm, quy tắc `label_available_at = a_t + 365d <= test_start` vẫn phải được thực thi nghiêm ngặt giống Mode B quý (tự động tạo embargo 1 năm, 0% overlap nhãn).

---

### Task T5.1: Biến thị trường & thanh khoản VN (Shumway 2001 / Campbell 2008) từ `market_prices.parquet`

**Files:**
- Create: `src/finintel/analytics/market_signals.py`
- Modify: `src/finintel/ml/supervised/train.py` (khai báo monotone constraints cho 5 biến mới trong `ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS` và nối vào `SHUMWAY_MARKET_ABLATION_FEATURES`)
- Modify: `scripts/run_ml_eval_685.py` (chạy & lưu kết quả paired bootstrap ablation cho `SHUMWAY_MARKET_ABLATION_FEATURES` + báo cáo coverage theo sàn)
- Test: `tests/unit/test_market_signals.py` (mới)

**Interfaces:**
- Consumes: `data/universe_600_800/market_prices/market_prices.parquet` (schema verified: `issuer_id, ticker, trade_date, close_raw, close_adj, volume, shares_outstanding_market, source_provider`) + `src/finintel/analytics/merton_dtd.py` (tái sử dụng helper chuẩn hóa ngày/giá nếu có, DRY!).
- Produces:
  - `attach_pit_market_signals(periods: pl.DataFrame, market_prices: pl.DataFrame) -> pl.DataFrame` gắn 5 cột PIT-strict (`trade_date <= _period_available_at`):
    1. `excess_return_12m` (`monotone = -1`): lợi suất 12 tháng của cổ phiếu trừ lợi suất trung vị/bình quân thị trường (tính từ cùng `market_prices` tại đúng cửa sổ ngày, không cần tải ngoài).
    2. `idiosyncratic_volatility_1y` (`monotone = +1`): độ lệch chuẩn hiệu suất hàng ngày vượt trội (residual std vs market return) trên cửa sổ 1 năm gần nhất (`>= 60` phiên).
    3. `drawdown_from_52w_high` (`monotone = +1`, định nghĩa dương `(max_52w - close) / max_52w ∈ [0, 1]`): mức sụt giảm từ đỉnh 52 tuần.
    4. `zero_volume_day_ratio_6m` (`monotone = +1`): tỷ lệ phiên có `volume == 0` trong 180 ngày lịch gần nhất (tín hiệu mất thanh khoản đặc thù UPCOM/HNX).
    5. `relative_market_cap_pct` (`monotone = 0`): phân vị quy mô vốn hóa (`close_raw * shares_outstanding_market`) trong cross-section ngày giao dịch gần nhất `<= a_t`.

- [ ] **Step 1 (RED): Viết failing tests tại `tests/unit/test_market_signals.py`**
  - `test_market_signals_strictly_exclude_post_availability_prices`: Thêm cú sập giá `-50%` vào ngày `a_t + 1` → assert `excess_return_12m`, `drawdown_from_52w_high`, `idiosyncratic_volatility_1y` tại `a_t` **bất biến 100%** (0% lookahead).
  - `test_market_signals_handles_zero_volume_and_sparse_history`: Kiểm tra `zero_volume_day_ratio_6m == 0.5` khi 50% phiên `volume == 0`, và trả `None` cho volatility khi `< 60` phiên.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_market_signals.py -v`
- [ ] **Step 3 (GREEN):** Triển khai `src/finintel/analytics/market_signals.py` dùng Polars `join_asof` / vectorized window (tốc độ nhanh trên `2,01M` dòng, không vòng lặp Python chậm!) và nối vào `train.py` / `run_ml_eval_685.py`.
- [ ] **Step 4 (Verify GREEN + Real-Data Coverage & Ablation Check):** Chạy pytest + kiểm tra coverage trên `market_prices.parquet` cho cả 3 sàn (`HOSE / HNX / UPCOM`) và chạy paired cluster bootstrap ablation 2021–2025.
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): add PIT Shumway/Campbell market and VN liquidity signals from market_prices"`

---

### Task T5.2: Biến Quản trị & Kiểm toán Dẫn trước (`WARNING`, `EXCEPT_FOR`, `GOING_CONCERN`, Đổi kiểm toán, Biến động lãnh đạo) từ `786.587` tin `raw_regulatory/`

**Files:**
- Create: `src/finintel/analytics/disclosure_signals.py`
- Modify: `src/finintel/ml/supervised/train.py` (thêm 5 biến vào `ABLATION_CANDIDATE_MONOTONE_CONSTRAINTS` và định nghĩa `DISCLOSURE_LEADING_ABLATION_FEATURES`)
- Modify: `scripts/run_ml_eval_685.py` (nối ablation có log)
- Test: `tests/unit/test_disclosure_signals.py` (mới)

**Interfaces:**
- Consumes: `RawHeadlineCandidate` & `extract_audit_opinion_records(...)` từ `src/finintel/ingestion/regulatory_events_collector.py:908-947`.
- Produces:
  - `extract_leading_disclosure_events(candidates: Sequence[RawHeadlineCandidate]) -> pl.DataFrame` phân loại deterministic 5 nhóm tín hiệu dẫn trước (tách biệt hoàn toàn với 5 loại sự kiện nhãn Mode B!):
    1. `EXCHANGE_WARNING_ENTRY` / `EXCHANGE_WARNING_RESOLUTION` (diện **cảnh báo** — `đưa ... vào diện cảnh báo` vs `ra khỏi diện cảnh báo`, bỏ qua dòng đã thuộc `CONTROL`/`TRADING_RESTRICTION`) → tạo feature `prior_warning_active_at_t` (`monotone = +1`).
    2. `AUDIT_EXCEPT_FOR_OR_GC` (CHỈ dùng `opinion_category ∈ {"EXCEPT_FOR", "GOING_CONCERN"}` từ `extract_audit_opinion_records`, **cấm** `DISCLAIMER`/`ADVERSE`!) → tạo feature `audit_qualified_or_gc_count_8q` (`monotone = +1`).
    3. `FILING_EXTENSION_OR_REMINDER` (tin xin gia hạn BCTC / nhắc nhở chậm nộp BCTC) → tạo feature `filing_extension_notice_count_4q` (`monotone = +1`).
    4. `AUDITOR_CHANGE` (thay đổi đơn vị kiểm toán) → tạo feature `auditor_change_count_8q` (`monotone = +1`).
    5. `KEY_EXEC_TURNOVER` (miễn nhiệm / từ nhiệm Tổng giám đốc, Kế toán trưởng, Chủ tịch HĐQT) → tạo feature `key_exec_turnover_count_4q` (`monotone = +1`).
  - `attach_pit_disclosure_signals(periods: pl.DataFrame, leading_events: pl.DataFrame) -> pl.DataFrame` strictly causal (`event_date <= _period_available_at`).

- [ ] **Step 1 (RED): Viết failing tests tại `tests/unit/test_disclosure_signals.py`**
  - Kiểm tra đúng 5 loại tin thật tiếng Việt, kiểm tra `DISCLAIMER`/`ADVERSE` **KHÔNG** lọt vào `audit_qualified_or_gc_count_8q` (anti-leakage!), kiểm tra tin ngày `a_t + 1` **KHÔNG** ảnh hưởng feature tại `a_t`, và kiểm tra `EXCHANGE_WARNING_RESOLUTION` đóng đúng `prior_warning_active_at_t = 0.0`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_disclosure_signals.py -v`
- [ ] **Step 3 (GREEN):** Cài đặt `src/finintel/analytics/disclosure_signals.py` sạch, tách rõ từng pattern có comment ví dụ thực tế.
- [ ] **Step 4 (Verify GREEN + Real-Archive Count & Ablation Check):** Chạy pytest + quét trên `786.587` headlines in ra số sự kiện trích được theo từng loại và chạy paired cluster bootstrap ablation 2021–2025.
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): extract PIT leading warning, audit opinion, and governance signals from archived disclosures"`

---

### Task T5.3: Q4 Audit-Adjustment Proxy & Dechow F-Score (Dechow et al. 2011 *CAR*) từ `QUARTER` + `ANNUAL` sẵn có

**Files:**
- Create: `src/finintel/analytics/forensic_proxies.py`
- Modify: `src/finintel/ml/supervised/train.py` (khai báo monotone constraints & `FORENSIC_PROXY_ABLATION_FEATURES`)
- Test: `tests/unit/test_forensic_proxies.py` (mới)

**Interfaces:**
- Consumes: `financial_facts` (`QUARTER` + `ANNUAL` đã có sẵn) và bảng `periods`.
- Produces:
  - `attach_pit_q4_audit_adjustment_and_fscore(periods: pl.DataFrame, facts: pl.DataFrame) -> pl.DataFrame`:
    1. `q4_audit_ni_gap_to_assets` (`monotone = 0` hoặc `abs` `monotone = +1` -> đặt 2 feature rõ ràng: `q4_audit_ni_downward_gap_to_assets = max(0, (sum_Q1_Q4_NI - ANNUAL_NI) / avg_assets)` với `monotone = +1` — chỉ bắt trường hợp kiểm toán **điều chỉnh giảm lợi nhuận** so với tự lập!, dùng BCTC `ANNUAL` gần nhất có `effective_available_at <= _period_available_at`!).
    2. `dechow_f_score_proxy` (`monotone = +1`): tính theo hệ số gốc Model 1 của **Dechow, Ge, Larson & Sloan (2011, *CAR*)** (RSST accruals, $\Delta$receivables, $\Delta$inventory, %soft assets, $\Delta$cash sales, $\Delta$ROA, equity issuance) trên dữ liệu PIT.

- [ ] **Step 1 (RED): Viết failing tests tại `tests/unit/test_forensic_proxies.py`**
  - Kiểm tra công ty tự lập tổng 4 quý lãi `+50B` nhưng kiểm toán năm chỉ còn `+10B` (`assets = 500B`, `annual_avail = 2023-03-30`): tại `a_t = 2023-04-20` → `q4_audit_ni_downward_gap_to_assets == 0.08`; tại `a_t = 2023-01-25` (TRƯỚC khi BCTC năm công bố) → **KHÔNG được nhìn thấy** năm 2022 (`None` hoặc dùng năm 2021).
  - Kiểm tra `dechow_f_score_proxy > 0` hữu hạn và nhất quán khi thay đổi accruals.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_forensic_proxies.py -v`
- [ ] **Step 3 (GREEN):** Cài đặt `src/finintel/analytics/forensic_proxies.py` gọn sạch.
- [ ] **Step 4 (Verify GREEN + Real-Data Audit):** Chạy pytest + đo phân phối `q4_audit_ni_downward_gap_to_assets` trên dữ liệu thật 685 DN và chạy paired cluster bootstrap ablation.
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): add PIT Q4 audit-adjustment downward gap and Dechow F-score forensic proxies"`

---

### Task T5.4: PIT Accounting-Peer Cluster Standardization (Hoberg & Phillips 2016 *JPE*) khôi phục Peer-Median Imputation & Peer-Z

**Files:**
- Modify: `src/finintel/ml/unsupervised.py` (bổ sung `peer_group_col: str = INDUSTRY` cho `CrossSectionalPreprocessor`, giữ mặc định `INDUSTRY` tương thích ngược 100%)
- Modify: `src/finintel/ml/supervised/temporal_split.py` (thêm chế độ `PIT_ACCOUNTING_CLUSTER` dùng `FinancialArchetypeModel` fit **strictly trên `pre_train`** để gán `pit_peer_cluster_id` cho cả `train` và `test`, tính `sector_z_*` trong từng cluster với fallback global khi cluster `< 10` mẫu; đồng thời thêm tùy chọn đánh dấu rõ ràng `STATIC_ICB_ABLATION_ONLY` chỉ dùng trong script ablation để đo giá trị thật của ICB!)
- Test: `tests/unit/test_layer4_ml_supervised.py`

**Interfaces:**
- Produces:
  - `attach_pit_cluster_peer_features(train_df: pl.DataFrame, test_df: pl.DataFrame, *, min_cluster_peers: int = 10) -> tuple[pl.DataFrame, pl.DataFrame]` — đảm bảo `PCA + K-Means` chỉ `.fit(train_df)`, không chạm `test_df`; khi đưa vào `CrossSectionalPreprocessor(..., peer_group_col="pit_peer_cluster_id")`, `prep._industry.height >= 3` (chấm dứt tình trạng dead code `0` dòng!).

- [ ] **Step 1 (RED): Viết failing test `test_pit_cluster_peer_standardization_fits_train_only_and_populates_peer_medians`**
  - Assert fit trên `train_df`, transform lên `test_df` tạo `pit_peer_cluster_id` khác null cho 100% dòng.
  - Thay đổi mạnh dữ liệu `test_df` → assert `train_df`'s `pit_peer_cluster_id` và `prep._industry` **bất biến 100%** (0% leakage).
  - Assert `prep._industry.height >= 3` (không còn 0 dòng như ICB hiện tại!).
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -k "pit_cluster_peer_standardization" -v`
- [ ] **Step 3 (GREEN):** Triển khai sạch, tái sử dụng `FinancialArchetypeModel` đã có trong `unsupervised.py`.
- [ ] **Step 4 (Verify GREEN + Paired Ablation):** Chạy pytest + so sánh 3 chế độ trên Walk-Forward 2021–2025: `PIT_REGIME_SYMMETRIC` (market-wide) vs `PIT_ACCOUNTING_CLUSTER` (Hoberg-Phillips) vs `STATIC_ICB_ABLATION_ONLY`.
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): add PIT accounting-cluster peer standardization and non-empty peer imputation"`

---

### Task T5.5: Phủ 100% Universe (87 DN UPCOM Annual-Only) — Sub-track A: Model `ANNUAL-685` & Sub-track B: Docling CafeF PDF Recovery

**Files:**
- Create (Sub-track A — zero external deps): `src/finintel/ml/supervised/annual_model.py`
- Create (Sub-track B — **ASK FIRST** trước khi `pip install docling`): `src/finintel/ingestion/cafef_pdf_extractor.py`
- Test: `tests/unit/test_annual_685_model.py`, `tests/unit/test_cafef_pdf_extractor.py`

**Interfaces:**
- **Sub-track A (`ANNUAL-685`):**
  - `build_annual_pit_splits(facts: pl.DataFrame, issuers: pl.DataFrame, regulatory_events: pl.DataFrame, *, test_years=(2021, 2022, 2023, 2024, 2025), as_of: date)` lọc `period_type == "ANNUAL"`, `statement_scope == "CONSOLIDATED"`, áp dụng đúng Mode B `FIRST_ENTRY` trong `(a_t, a_t + 365d]`, `label_available_at = a_t + 365d <= test_start`, và loại `already_distressed_at_t`.
  - `evaluate_annual_walk_forward(...)` dùng đúng 3 model (`AltmanZ`, `Logit`, `XGBoost`) + paired cluster bootstrap CI, xuất báo cáo riêng cho **All 685 Issuers** VÀ lát cắt **87 UPCOM Annual-Only Issuers**.
- **Sub-track B (`cafef_pdf_extractor.py` — chỉ chạy sau khi Human Partner duyệt cài `docling`):**
  - `AccountingIdentityGate.validate(extracted_period: dict[str, float]) -> tuple[bool, list[str]]`: bắt buộc `|BS_TOTAL_ASSETS - (BS_TOTAL_LIABILITIES + BS_TOTAL_EQUITY)| / BS_TOTAL_ASSETS <= 0.005` và kiểm tra tổng tài sản ngắn hạn + dài hạn; mọi kỳ không đạt bị ghi vào `quarantine_pdf_extractions.jsonl` (tuyệt đối không lọt vào curated facts).

- [ ] **Step 1 (RED — Sub-track A):** Viết failing tests tại `tests/unit/test_annual_685_model.py` kiểm tra `build_annual_pit_splits` giữ được các issuer chỉ có `ANNUAL` (0 `QUARTER`), tuân thủ symmetric 365-day purging, và báo cáo riêng metric trên lát cắt `annual_only_issuers`.
- [ ] **Step 2 (Verify RED — Sub-track A)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_annual_685_model.py -v`
- [ ] **Step 3 (GREEN — Sub-track A):** Triển khai `src/finintel/ml/supervised/annual_model.py` (tái sử dụng `train_distress_model`, `evaluate_distress_models`, `paired_cluster_bootstrap_delta` từ `train.py`, DRY!).
- [ ] **Step 4 (Verify GREEN + Real-Data Run — Sub-track A):** Chạy pytest + chạy `evaluate_annual_walk_forward` trên `638.940` dòng `ANNUAL` (`685/685` DN), ghi nhận PR-AUC/ROC-AUC trên cả `685` DN và riêng `87` DN UPCOM.
- [ ] **Step 5 (ASK FIRST GATE -> Sub-track B):** Hỏi Human Partner xác nhận cài `docling` (`pip install docling`) vào `.venv`. Nếu được duyệt: viết TDD cho `AccountingIdentityGate` trước, rồi chạy trích thử nghiệm `21` DN CafeF có BCTC quý hợp nhất (bắt đầu từ `MEC`, `CMT`, `LTC`), báo cáo tỷ lệ pass cổng cân đối kế toán trước khi nạp.
- [ ] **Step 6 (Commit):** `git commit -m "feat(ml): add ANNUAL-685 walk-forward model covering 87 UPCOM annual-only issuers"`

---

### Task T5.6: Định lượng Survivorship Bias lịch sử 2018–2025 (Shumway 1997 *JF*)

**Files:**
- Create: `scripts/audit_survivorship_delistings.py`
- Test: `tests/unit/test_ml03b_universe_expansion.py`

**Interfaces:**
- Consumes: `data/universe_600_800/curated/issuers.parquet` (`685` tickers) + danh sách hủy niêm yết công khai thu thập từ HOSE/HNX/CafeF (có thể thu thập bằng `firecrawl` MCP hoặc polite HTTPS client, lưu raw receipt kèm `sha256`).
- Produces:
  - `reconcile_delisted_universe(historical_delistings: pl.DataFrame, catalog_issuers: pl.DataFrame) -> dict[str, Any]` tính chính xác: tổng số DN bị hủy niêm yết bắt buộc 2018–2025 ngoài sàn, số đã có trong `685` issuers (`>= 101`), số **thực sự bị thiếu khỏi catalog** (`missing_delisted_tickers`), phân bổ theo năm và sàn, và lưu `data/universe_600_800/metadata/survivorship_audit_report.json` để gắn vào phần Limitations của Model Card (đóng vĩnh viễn Câu hỏi mở `O4`!).

- [ ] **Step 1 (RED): Viết failing test `test_reconcile_delisted_universe_identifies_missing_forced_delistings`** kiểm tra phân tách chính xác `forced_delisting` vs `voluntary/merger/board_transfer` và đếm đúng `missing_delisted_tickers`.
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_ml03b_universe_expansion.py -k "reconcile_delisted_universe" -v`
- [ ] **Step 3 (GREEN):** Cài đặt `scripts/audit_survivorship_delistings.py`.
- [ ] **Step 4 (Verify GREEN + Live Reconciliation Run):** Chạy pytest + chạy thu thập công bố hủy niêm yết 2018–2025 (lưu raw archive có `sha256`), in báo cáo survivorship bias thực tế.
- [ ] **Step 5 (Commit):** `git commit -m "feat(ml): add historical forced-delisting survivorship bias audit script"`
