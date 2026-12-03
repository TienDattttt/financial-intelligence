# FinIntel ML Improvement — Documentation Index & Capability Map

> **Target Repo:** `financial-intelligence` (Baseline `HEAD`: `2fde592`, Branch: `main`)  
> **Workflow Standard:** Superpowers (`spec-driven-development` + `writing-plans` + `test-driven-development` + `subagent-driven-development` + `doubt-driven-development` + `verification-before-completion`) + `finintel-quant-ml-auditor` (`GATE-ML-1..6`)  
> **Core Engineering Law:** **NO production code without a failing real-behavior test first. Zero fake mocks, zero synthetic/SMOTE shortcuts, zero hallucinations, zero unverified claims.**

---

## 1. Cấu trúc thư mục `improve_ML_docs/`

Mọi Coding Agent, Reviewer Agent và Coordinator Agent làm việc trong đợt nâng cấp tầng ML **BẮT BUỘC** đọc đúng phạm vi tài liệu theo vai trò của mình — không đọc lan man, không tự suy đoán hợp đồng.

| File | Vai trò | Ai đọc? |
|---|---|---|
| [`00_README_AND_CAPABILITY_MAP.md`](00_README_AND_CAPABILITY_MAP.md) | Bản đồ module, thứ tự phụ thuộc (DAG), luật chống ảo giác & chỉ mục tài liệu | Mọi agent (bắt buộc) |
| [`01_SPEC_ML_IMPROVEMENT_V1.md`](01_SPEC_ML_IMPROVEMENT_V1.md) | **Nguồn chân lý tối cao (Binding Spec V1)**: mục tiêu, baseline đã kiểm chứng, lệnh thực thi, tiêu chí nghiệm thu, ranh giới Always/Ask/Never, Out-of-Scope | Coordinator, Reviewer A, Reviewer B |
| [`02_ORCHESTRATION_LOOP_PROTOCOL.md`](02_ORCHESTRATION_LOOP_PROTOCOL.md) | Quy trình vòng lặp đa agent: **Coordinator → Coding Agent (TDD) → Review Debate (2 Reviewers) → Fix Loop → Coordinator Deep Re-Review → Final Gate** | Coordinator (bắt buộc) |
| [`03_KNOWLEDGE_BASE_AND_REFERENCES.md`](03_KNOWLEDGE_BASE_AND_REFERENCES.md) | Kiến thức nền đã kiểm chứng: sửa sai bản audit gốc, `GATE-ML-1..6`, bẫy DuckLake 7-snapshot, tài liệu học thuật kèm DOI/URL, chuẩn Clean Code FinIntel | Coding Agent (mục liên quan), Reviewers, Coordinator |
| [`04_MASTER_TASK_LIST_AND_LEDGER.md`](04_MASTER_TASK_LIST_AND_LEDGER.md) | Danh mục toàn bộ 34 Tasks (`T0.1`–`T5.6`), bảng phụ thuộc, lệnh kiểm chứng, và sổ cái tiến độ bền vững chống mất ngữ cảnh | Coordinator (cập nhật sau mỗi task) |
| [`plans/PLAN_01_P0_RETRAIN_AND_INTEGRITY.md`](plans/PLAN_01_P0_RETRAIN_AND_INTEGRITY.md) | Plan TDD chi tiết **Module M1 (`P0`)**: Vá crash `stopping_folds` ở `HEAD`, sửa B-08 khôi phục walk-forward + `run_id`, sửa B-03 `pooled F2` vector ngưỡng, sửa mutation TT99 incremental, bump `MODEL_VERSION`, sửa label UI | Coordinator trích Task Brief cho Coding Agent |
| [`plans/PLAN_02_LABEL_CLASSIFIER_AND_LEDGER.md`](plans/PLAN_02_LABEL_CLASSIFIER_AND_LEDGER.md) | Plan TDD chi tiết **Module M2 (`Phase 1` — ROI #1)**: Sửa trọn gói regex classifier (cả 7 nhóm lỗi + `155` UPCoM + `129` `diện bị kiểm soát`), tách `duy trì` khỏi `FIRST_ENTRY`, quét kiểm chứng `786.587` raw headlines, benchmark hand-labeled, rebuild ledger & đo $\Delta\text{PR-AUC}$ | Coordinator trích Task Brief cho Coding Agent |
| [`plans/PLAN_03_FEATURES_PREPROCESSING_AND_EVAL.md`](plans/PLAN_03_FEATURES_PREPROCESSING_AND_EVAL.md) | Plan TDD chi tiết **Module M3 & M4 (`Phase 2–3`)**: Vá `TINY_DENOMINATOR` skew, tách cờ mẫu số âm phá sản vs thiếu khấu hao, sửa monotone `accruals_to_assets`, sửa Piotroski partial sum, thêm `ocf_to_total_debt` + ablation có log, vá B-06/B-07 đúng cách, paired cluster bootstrap CI, ECE, global SHAP, luật chọn model | Coordinator trích Task Brief cho Coding Agent |
| [`plans/PLAN_04_CLOSING_ALL_CODE_GAPS.md`](plans/PLAN_04_CLOSING_ALL_CODE_GAPS.md) | Plan TDD chi tiết **Module M5 (`V1.5 Hardening`)**: Vá nốt 4 lỗi code nhỏ (`tiny_floor` cho CCC/FCF/rev-growth, 2 biên PIT restatement `t-8` & loss-streak, `strict_years` & docstring chết), thêm **Saerens 2002 Prior-Shift Calibration**, và tự động hóa **Dual-Agent `T1.4` + Cohen's κ** | Coordinator trích Task Brief cho Coding Agent |
| [`plans/PLAN_05_NEW_SIGNAL_AND_COVERAGE_V2.md`](plans/PLAN_05_NEW_SIGNAL_AND_COVERAGE_V2.md) | Plan TDD chi tiết **Module M6 (`V2 Signals & Coverage`)**: Khai thác 3 mỏ dữ liệu sẵn có (**biến thị trường + thanh khoản `market_prices.parquet`**, **leading `WARNING` / `EXCEPT_FOR` / `GOING_CONCERN` / quản trị từ `raw_regulatory/`**, **Q4 Audit-Adjustment + Dechow F-Score**), **PIT Cluster-Peer Z-score (Hoberg-Phillips)**, track **`ANNUAL-685`** + **Docling PDF recovery**, và **Firecrawl Survivorship Audit** | Coordinator trích Task Brief cho Coding Agent |
| [`prompts/`](prompts/) | 6 khuôn mẫu prompt chuẩn hóa cho Coordinator, Implementer (TDD), Reviewer A, Reviewer B, Debate/Fix Loop, và Dual-Agent Headline Annotator Rubric | Coordinator dùng khi dispatch subagent |

---

## 2. Capability Map & Dependency DAG (Module Boundaries)

Đợt cải thiện ML được tách thành **6 module độc lập theo hướng phụ thuộc một chiều (không chu trình)** (`M1`–`M4` = V1 Core, `M5` = V1.5 Code Closure & Prior-Shift, `M6` = V2 New Signals & Full Universe Coverage). Mỗi module có kế hoạch TDD riêng, deliverable kiểm chứng riêng, và có thể merge/verify tuần tự.

| Module ID | Plan File | Trách nhiệm chính | Phụ thuộc | Tasks |
|---|---|---|---|---|
| `ml-p0-integrity` | [`PLAN_01_P0_RETRAIN_AND_INTEGRITY.md`](plans/PLAN_01_P0_RETRAIN_AND_INTEGRITY.md) | Mở khóa retrain tại `HEAD` (vá crash `stopping_folds`), vá ghi đè B-08 & thêm `run_id`, sửa `pooled F2` dùng vector ngưỡng $\tau_i$, vá bug mutate TT99 incremental, đồng bộ `MODEL_VERSION = "xgboost-layer4b-v3"` + `code_commit_sha`, sửa label UI sai | — | `T0.1` – `T0.6` |
| `ml-label-engine` | [`PLAN_02_LABEL_CLASSIFIER_AND_LEDGER.md`](plans/PLAN_02_LABEL_CLASSIFIER_AND_LEDGER.md) | Sửa toàn diện bộ phân loại tiêu đề pháp lý tiếng Việt (xóa false removal, bắt `155` UPCoM + `129` `diện bị kiểm soát` + `35` `điện kiểm soát` + `26` `dỡ bỏ` + `25` `ra khỏi diện bị kiểm soát`, chặn án cá nhân CEO, tách `CONTINUATION` `duy trì`/`giữ nguyên` khỏi `FIRST_ENTRY`), kiểm định trên kho `786.587` raw headlines & đo $\Delta\text{PR-AUC}$ thực | `ml-p0-integrity` | `T1.1` – `T1.5` |
| `ml-features-pit` | [`PLAN_03_FEATURES_PREPROCESSING_AND_EVAL.md`](plans/PLAN_03_FEATURES_PREPROCESSING_AND_EVAL.md) | Vá train-serve skew `TINY_DENOMINATOR`, tách cờ nguyên nhân NULL phá sản (`NEGATIVE_OR_ZERO_EQUITY` / `NON_POSITIVE_EBITDA`) khỏi artefact kế toán (`MISSING_DEPRECIATION_DIRECT_CF`), sửa dấu monotone `accruals_to_assets`, sửa Piotroski partial sum, bổ sung `ocf_to_total_debt` & khung ablation 4Q delta / Shumway, vá PIT B-06 (theo `test_end`/PIT, **KHÔNG** theo `test_start`) & B-07 (cả 2 vị trí) | `ml-p0-integrity`, `ml-label-engine` | `T2.1` – `T2.6` |
| `ml-eval-governance` | [`PLAN_03_FEATURES_PREPROCESSING_AND_EVAL.md`](plans/PLAN_03_FEATURES_PREPROCESSING_AND_EVAL.md) | Paired issuer-clustered bootstrap 95% CI cho $\Delta\text{PR-AUC}$, tính ECE & binned reliability curve, bổ sung CI & `unique_issuers` cho Test 2025, lưu global booster gain + TreeSHAP vào `model_card_meta`, áp dụng luật chọn model bằng văn bản, gắn cờ `already_distressed_at_t` khi serve live, và chạy kiểm chứng End-to-End 2021–2025 để publish `v3` | `ml-label-engine`, `ml-features-pit` | `T3.1` – `T3.6` |
| `ml-code-hardening` | [`PLAN_04_CLOSING_ALL_CODE_GAPS.md`](plans/PLAN_04_CLOSING_ALL_CODE_GAPS.md) | Đóng kín 100% 4 lỗi code nhỏ còn lại (`tiny_floor` CCC/FCF/rev-growth, 2 biên PIT restatement `t-8`/loss-streak, `strict_years` & 12 stale docstrings), **Saerens (2002) Prior-Shift Calibration**, và tự động hóa **Dual-Agent `T1.4` + Cohen's κ** | `ml-p0-integrity`, `ml-label-engine`, `ml-features-pit` | `T4.1` – `T4.5` |
| `ml-v2-signals-coverage` | [`PLAN_05_NEW_SIGNAL_AND_COVERAGE_V2.md`](plans/PLAN_05_NEW_SIGNAL_AND_COVERAGE_V2.md) | Vượt trần BCTC thuần: biến thị trường + thanh khoản VN (`market_prices.parquet`), leading `WARNING`/`EXCEPT_FOR`/`GOING_CONCERN`/quản trị (`raw_regulatory/`), Q4 Audit-Adjustment & Dechow F-Score, **PIT Cluster-Peer Z-score (Hoberg-Phillips)**, track **`ANNUAL-685`** + **Docling CafeF PDF**, và **Firecrawl Survivorship Audit** | `ml-eval-governance`, `ml-code-hardening` | `T5.1` – `T5.6` |

```mermaid
flowchart LR
    M1["M1: ml-p0-integrity\n(T0.1–T0.6)"]
    M2["M2: ml-label-engine\n(T1.1–T1.5)"]
    M3["M3: ml-features-pit\n(T2.1–T2.6)"]
    M4["M4: ml-eval-governance\n(T3.1–T3.6)"]
    M5["M5: ml-code-hardening\n(T4.1–T4.5)\n100% Code Closure + SLD"]
    M6["M6: ml-v2-signals-coverage\n(T5.1–T5.6)\nNew Signals + ANNUAL-685"]

    M1 --> M2
    M2 --> M3
    M2 --> M4
    M3 --> M4
    M3 --> M5
    M4 --> M6
    M5 --> M6
```

**Thứ tự build bắt buộc:** `M1 (ml-p0-integrity)` → `M2 (ml-label-engine)` → `M3 (ml-features-pit)` → `M4 (ml-eval-governance)` + `M5 (ml-code-hardening)` → `M6 (ml-v2-signals-coverage)`. *(Riêng `T4.5` Dual-Agent Cohen's κ có thể chạy ngay sau `T1.3` để hỗ trợ `T1.4`.)*

> **Tại sao thứ tự này bất di bất dịch?**  
> 1. Tại `HEAD` (`2fde592`), `train_distress_model()` đang **crash trên cả 5 năm `2021–2025`** vì `stopping_folds[:1]` chọn Fold 0 FY2018 có 14/23 feature 100% null. Chưa vá M1 thì **không thể chạy bất kỳ thí nghiệm ablation hay walk-forward nào**.  
> 2. Trong nhãn hiện tại, `32,8%` positive train (`178/543`) và `43,5%` positive WF 2021 bị hỏng, còn Test 2025 bị rò rỉ `9/46` ca already-distressed (`KSQ`, `DDG`, `AAV`, `ECI`). Chưa vá M2 mà đã tune feature/model ở M3–M4 là **tối ưu hóa trên mục tiêu bị méo**.

---

## 3. Quy tắc tối thượng chống ảo giác & chống "Pass Ảo" (Áp dụng cho MỌI Agent)

1. **Bằng chứng trước tuyên bố (`verification-before-completion`):** Không agent nào được ghi `"PASS"`, `"đã sửa"`, `"không ảnh hưởng"`, hay trích một con số/tên hàm nếu chưa tự chạy lệnh kiểm chứng ngay trong phiên hiện tại và dán nguyên văn exit code + output thực tế vào báo cáo.
2. **TDD bất khả xâm phạm (`test-driven-development`):** Mọi thay đổi code sản xuất bắt buộc đi theo chuỗi **RED (viết test thật) → Verify RED (chạy pytest thấy FAIL đúng lý do kỳ vọng) → GREEN (viết code tối giản sạch nhất) → Verify GREEN (chạy test đích + toàn bộ test suite liên quan xanh sạch, không warning bẩn) → REFACTOR → Commit**. Code viết trước test phải bị xóa và làm lại.
3. **Cấm tuyệt đối Mock Ảo / Test Ảo:**
   - Cấm mock chính hàm đang test hoặc assert `mock.assert_called_once()` thay cho assert đầu ra thực.
   - Cấm viết test bịa dữ liệu quá đơn giản vượt qua điều kiện lỗi (ví dụ: không được tạo fake dataset luôn đầy đủ 23 feature không null để "né" lỗi `stopping_folds` trên Fold 0 toàn null).
   - Cấm dùng SMOTE, oversampling, random `KFold`/`StratifiedGroupKFold`, hay `train_test_split` trong bất kỳ mã nguồn ML nào (`GATE-ML-1`, `GATE-ML-2`, `GATE-ML-4`).
4. **Cấm đếm phồng DuckLake (Bẫy 7-Snapshot):** Khi đọc dữ liệu từ `data/universe_600_800/lakehouse/` hoặc `data/lakehouse/`, **LUÔN** truy vấn qua active snapshot trong `ducklake_catalog.sqlite` (`end_snapshot IS NULL`) hoặc dùng DuckDB `ducklake` / `ParquetRepository.snapshot_session(...)`. **TUYỆT ĐỐI KHÔNG** dùng `glob("*.parquet")` hoặc `unique(keep="first")` trên thư mục `lakehouse/data/main/*/` (xem [`03_KNOWLEDGE_BASE_AND_REFERENCES.md`](03_KNOWLEDGE_BASE_AND_REFERENCES.md#3-bẫy-kỹ-thuật-ducklake-7-snapshot)).
5. **Cấm suy đoán ngoài nguồn:** Nếu thiếu ngữ cảnh, gặp mâu thuẫn giữa plan và code hiện tại, hoặc một đường dẫn/signature khác với brief → **DỪNG NGAY**, báo `NEEDS_CONTEXT` hoặc `BLOCKED` về Coordinator thay vì tự bịa giải pháp.
6. **Code sạch & dễ bảo trì (Clean Code):** Mỗi hàm một trách nhiệm rõ ràng, độ dài gọn (<40–50 dòng cho helper mới), type annotations đầy đủ (`from __future__ import annotations`, `pl.DataFrame`, `NDArray`), tên hàm/biến mô tả đúng bản chất nghiệp vụ, không để dead code (như nhánh regex không dấu `giao\s+dich`), không lặp lại logic (DRY), không thêm tính năng thừa ngoài spec (YAGNI).
