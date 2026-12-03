# Spec: FinIntel Layer 4B ML Remediation & Scientific Hardening — V1

**Status:** Approved Baseline Spec (Ready for Orchestrated TDD Execution)  
**Baseline Commit:** `2fde592` (`main`)  
**Binding Authority:** Mọi quyết định khi thực thi [`plans/`](plans/) phải đối chiếu ngược về tài liệu này. Khi có xung đột giữa một Task Brief và Spec này, **Spec V1 thắng** và Coordinator phải ghi nhận `Ruling:` vào sổ cái.

---

## 1. Objective (Mục tiêu & Lý do)

Khắc phục triệt để các lỗi kỹ thuật, lỗi phân loại nhãn, lỗi lệch train-serve và lỗ hổng đánh giá khoa học đã được kiểm chứng thực nghiệm trên tầng Machine Learning (`Layer 4B` — dự báo rủi ro kiệt quệ tài chính 12 tháng cho 685 doanh nghiệp phi tài chính niêm yết Việt Nam) để:

1. **Khôi phục khả năng retrain & tái lập hoàn toàn tại `HEAD`**: Sửa lỗi P0 làm `train_distress_model()` crash trên cả 5 năm `2021–2025`, sửa lỗi B-08 đã xóa mất `9.152` dòng `OUT_OF_SAMPLE_WALK_FORWARD` trong golden snapshot, và khôi phục tính toàn vẹn báo cáo (`pooled F2`, `MODEL_VERSION`, `run_id`, nhãn UI).
2. **Làm sạch nhãn gốc (`Mode B: REGULATORY_DISTRESS`)**: Sửa trọn bộ 7 nhóm lỗi regex trong `regulatory_events_collector.py` đang làm hỏng `32,8%` positive tập train (`178/543`), `43,5%` positive WF 2021, và làm rò rỉ `9/46` (`19,6%`) ca already-distressed vào Test 2025.
3. **Loại bỏ train-serve skew, lỗi PIT và che khuất tín hiệu phá sản trong tầng feature/preprocessing**: Sửa lệch `TINY_DENOMINATOR` trên `interest_coverage`, tách cờ phá sản (`NEGATIVE_OR_ZERO_EQUITY` / `NON_POSITIVE_EBITDA`) khỏi artefact báo cáo (`MISSING_DEPRECIATION_DIRECT_CF`), sửa dấu monotone `accruals_to_assets`, sửa Piotroski partial sum, sửa PIT B-06/B-07, và kiểm định khoa học các feature bổ sung (`ocf_to_total_debt`, 4Q deltas, biến thị trường Shumway).
4. **Chuẩn hóa quản trị đánh giá & phục vụ (Evaluation & Serving Governance)**: Chuyển sang kiểm định **paired issuer-clustered bootstrap 95% CI cho $\Delta\text{PR-AUC}$**, đo ECE/reliability curve, lưu global booster gain & TreeSHAP vào `model_card_meta`, áp dụng luật chọn model bằng văn bản, và công khai trạng thái `already_distressed_at_t` khi serve live.

> **Cảnh báo kỳ vọng khoa học (Anti-Illusion Expectation):**  
> Do lỗi `_CONTROL_RE` hiện tại đang làm rò rỉ `9/46` dòng already-distressed (gồm `KSQ` hạng #12/#14/#22 và `DDG` hạng #11 PD cao nhất) vào tập "first-onset" Test 2025, **PR-AUC Test 2025 sau khi làm sạch nhãn có thể tạm thời giảm nhẹ trước khi tăng trở lại** nhờ giảm nhiễu train (`32,8% → <5%`). Mục tiêu của V1 là **độ chính xác trung thực, tái lập được, có kiểm định thống kê hợp lệ**, tuyệt đối KHÔNG chạy theo con số ảo.

---

## 2. Verified Ground Truth Baseline (Mốc đối chiếu trước khi sửa)

Mọi thay đổi trong V1 được so sánh với mốc thực nghiệm đã xác minh ngày `2026-12-03` trên run đang serve `ml03b_685_eval_20261126T121157Z` (`as_of = 2026-11-26`, trained **trước** commit `113cca7`):

| Hạng mục | Giá trị Baseline (`121157Z` / `HEAD 2fde592`) | Ghi chú kiểm chứng |
|---|---|---|
| Train (`exact`, `<= 2024`, purged `2025-01-01`) | `9.748` rows / `543` pos (`5,57%`) / `160` pos issuers | Trong đó **`178/543` (`32,8%`)** bị nhiễm nhãn lỗi |
| Test 2025 (`exact`, Q1–Q3 TT200) | `1.234` common (`1.236` total) / `46` pos (`3,73%`) / `28` pos issuers | Có **`9/46` (`19,6%`)** repeat-escalation rò rỉ (`KSQ, DDG, AAV, ECI`), `1` FP (`PBC`), `4` FN (`MED, SDC`) |
| Test 2025 XGBoost / Logit / Altman | XGB `ROC 0,8068 / PR 0,3153 / F2 0,3856`; Logit `PR 0,3550`; Altman `PR 0,0640` | `121157Z` được calibrate bằng `StratifiedGroupKFold(5)` cũ |
| Pooled WF 2021–2025 PR-AUC (`95% CI`) | XGB `0,2523 [0,2004–0,3213]` vs Logit `0,2625 [0,2044–0,3265]` | `pooled_point.f2_score == 0.0` (Bug B-03) |
| Trạng thái retrain tại `HEAD` (`2fde592`) | **CRASH 5/5 năm (`2021–2025`)** (`InsufficientModelData`) | `stopping_folds[:1]` chọn Fold 0 FY2018 có `14/23` feature 100% null |
| Golden snapshot `data/lakehouse` (`38.301` rows) | **`OUT_OF_SAMPLE_WALK_FORWARD = 0`**, `IN_SAMPLE_TRAIN = 14.113` | B-08 đã ghi đè sạch `9.152` dòng WF từ `u685_v22` |
| Active Snapshot 22 (`universe_600_800`) | `38.306` rows (`18.039` ML-scored), `27.701` quý deduped | **Không bao giờ** đọc bằng `glob("*.parquet")` (`243.622` rows là số sai) |
| Regulatory Ledger (`regulatory_events.parquet`) | `1.406` rows / `318` issuers / `338` `FIRST_ENTRY` | `66` pure removal FE (`65` TR + `1` SUSP `HNM`), `48–54` pure `duy trì`, `155` UPCoM & `129` `diện bị kiểm soát` bị drop im lặng |
| Test 2025 Calibration (ECE & Mean PD) | XGB mean PD `0,0618` vs empirical `0,0373` (`1,66×`); `ECE_10unif = 0,0275` | R1–R3 over-prediction `1,82×–2,37×` do OOF calibration prev `6,94%` |

---

## 3. Tech Stack & Exact Commands

- **Runtime:** Windows PowerShell + Python 3.11 virtualenv tại `.venv\Scripts\python.exe`
- **Core Libraries:** `polars`, `duckdb`, `numpy`, `scipy`, `scikit-learn`, `xgboost`, `pytest`, `fastapi`, `pydantic`; Frontend: `Next.js 16`, `TypeScript`, `React`, `vitest`/`eslint`

### Lệnh thực thi chuẩn (Bắt buộc dùng đúng đường dẫn `.venv`)

```powershell
# 1. Chạy unit test đích trong chu kỳ TDD (RED / GREEN)
.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -k "<test_name>" -v

# 2. Chạy toàn bộ cụm test ML + Regulatory + Incremental (Gate bắt buộc trước mỗi commit)
.venv\Scripts\python.exe -m pytest `
  tests/unit/test_layer4_ml.py `
  tests/unit/test_layer4_ml_supervised.py `
  tests/unit/test_ml03b_universe_expansion.py `
  tests/unit/test_ml08_model_card.py `
  tests/unit/test_ml_phase3_contracts.py `
  tests/unit/test_regulatory_events_collector.py `
  tests/unit/test_option_b_incremental_transform.py -v

# 3. Chạy toàn bộ unit test backend (Gate trước Final Review)
.venv\Scripts\python.exe -m pytest tests/unit -v

# 4. Kiểm tra lint/type Python (nếu ruff/mypy cài trong .venv)
.venv\Scripts\python.exe -m ruff check src/finintel/ml src/finintel/ingestion/regulatory_events_collector.py src/finintel/analytics/ratios.py src/finintel/transform/incremental.py

# 5. Kiểm tra Frontend (chỉ bắt buộc ở các task chạm frontend/)
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run test:unit

# 6. Kiểm tra trạng thái sạch git & diff package cho reviewer
git status --short
git diff --stat <BASE_SHA>..HEAD
```

---

## 4. Project Structure (Các tệp thuộc phạm vi V1)

```text
src/finintel/
├── ingestion/
│   └── regulatory_events_collector.py   # M2: Classifier regex + ledger builder (CONTINUATION vs FIRST_ENTRY)
├── analytics/
│   ├── ratios.py                        # M3: Thêm ocf_to_total_debt (Beaver #1) + cờ phân biệt NULL
│   └── intermediates.py                 # M3: Vá B-07 same-day self-inclusion ở cross_sectional_asset_size_pct
├── ml/
│   ├── classical_scores.py              # M3: Vá Piotroski partial sum (B-05)
│   ├── unsupervised.py                  # M3: Vá TINY_DENOMINATOR skew + tách insolvency flags
│   ├── tables.py                        # M1/M4: Hợp nhất đường scoring WF, run_id, global SHAP/gain trong model card
│   ├── mrm_tt99.py                      # M1: Chống mutation state khi incremental subset
│   └── supervised/
│       ├── target.py                    # M2: Hỗ trợ CONTINUATION (active distress không phải onset FIRST_ENTRY)
│       ├── temporal_split.py            # M3: Vá B-06 (per-fold test_end PIT, KHÔNG test_start) & B-07 same-day peer
│       ├── train.py                     # M1/M3/M4: Vá stopping_folds crash, B-03 vector F2, MODEL_VERSION v3, paired bootstrap CI, ECE, model selection
│       └── explain.py                   # M4: Tích hợp global booster gain + TreeSHAP export
├── private_credit/
│   └── scorer.py                        # M1: Import MODEL_VERSION thay vì hardcode "xgboost-layer4b-v2"
├── storage/
│   └── schemas.py                       # M1: Thêm run_id vào ML_SCORES_SCHEMA + guard tương thích
├── transform/
│   └── incremental.py                   # M1: Vá B-08 (dùng score_and_explain_with_pit_roles + guard WF) & TT99 mutation
└── serving/
    └── queries/                         # M1/M4: Giữ projection tương thích với ML_SCORES_SCHEMA mới (run_id, active_distress)

frontend/src/
├── components/charts/ModelCardCharts.tsx            # M1: Sửa label PR-AUC ("Độ chính xác nhóm hiếm" -> Precision-Recall)
├── components/methodology/MethodologyModelsTab.tsx  # M1: Sửa tiêu đề stale "Chuẩn hóa đặc trưng ngành"
└── app/private-scoring/page.tsx                     # M1: Sửa 4 nhãn "Z-score ngành" -> "Z-score toàn thị trường"

scripts/
├── run_ml_eval_685.py                   # M1/M2/M3/M4: Ghi code_commit_sha, lưu labeled frames/deciles, chạy ablation chuẩn hóa
└── audit_regulatory_classifier.py       # M2 (mới): Script audit 100% deterministic trên 786.587 raw headlines + mẫu hand-labeled

tests/unit/
├── test_layer4_ml.py
├── test_layer4_ml_supervised.py
├── test_ml08_model_card.py
├── test_ml_phase3_contracts.py
├── test_regulatory_events_collector.py
└── test_option_b_incremental_transform.py
```

---

## 5. Code Style & Clean Code Standards

Mọi đoạn mã mới hoặc chỉnh sửa phải tuân theo phong cách nhất quán của FinIntel:

```python
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import numpy as np
from numpy.typing import NDArray
import polars as pl


def _select_valid_stopping_folds(
    train: pl.DataFrame,
    y_train: NDArray[np.int8],
    inner_folds: list[tuple[NDArray[np.intp], NDArray[np.intp]]],
    *,
    features: tuple[str, ...],
    max_stopping_folds: int = 1,
) -> list[tuple[NDArray[np.intp], NDArray[np.intp]]]:
    """Select the earliest purged inner folds that have both classes AND non-empty feature medians."""
    selected: list[tuple[NDArray[np.intp], NDArray[np.intp]]] = []
    for tr_idx, va_idx in inner_folds:
        if np.unique(y_train[va_idx]).size < 2:
            continue
        if not _has_observed_medians(train[tr_idx.tolist()], features):
            continue
        selected.append((tr_idx, va_idx))
        if len(selected) >= max_stopping_folds:
            break
    return selected
```

- **Pure, small, composable functions:** Tách rõ helper kiểm tra điều kiện (`_has_observed_medians`, `_classify_continuation_vs_onset`, `_paired_cluster_bootstrap_delta`), mỗi helper làm 1 việc, dễ unit-test độc lập không cần mock.
- **No magic numbers without named constants:** Mọi ngưỡng (`PIOTROSKI_MIN_VALID_COMPONENTS = 6`, `MODEL_VERSION = "xgboost-layer4b-v3"`, `PAIRED_DELTA_PRACTICAL_MIN = 0.01`) đều khai báo hằng số có docstring rõ ràng.
- **Fail-closed on contract violations:** Dùng `ContractViolationError` / `InsufficientModelData` rõ ràng; tuyệt đối không `except Exception: pass` hay fallback im lặng về random CV / heuristic không ghi nhận.
- **Backward-safe schema evolution:** Khi thêm cột mới (`run_id`, `already_distressed_at_t`), cung cấp default an toàn khi đọc snapshot cũ hoặc cập nhật đồng bộ toàn bộ projection + test schema (`test_ml08_model_card.py`).

---

## 6. Testing Strategy (Chuẩn TDD Chống Test Ảo)

| Cấp độ test | Phạm vi | Quy tắc bắt buộc |
|---|---|---|
| **Unit TDD (Per-Task)** | Hàm thuần, regex, preprocessor, bootstrap, schema, UI label | Phải chạy **RED trước**, **GREEN sau**. Dùng Polars DataFrame thật và headline thật trích từ kho `raw_regulatory/` (không bịa chuỗi quá dễ). Zero mocking cho logic miền. |
| **Regression Integration (Per-Module)** | Toàn bộ 7 file test ML/Regulatory/Incremental + `tests/unit` | Bắt buộc xanh 100%, 0 warning mới, 0 test bị skip/xóa (`constraint-driven-development`). |
| **Real-Data Verification Gate (Module M1, M2, M4)** | Chạy script chỉ-đọc / rebuild sandbox trực tiếp trên `data/universe_600_800/` (685 issuers, `786.587` raw headlines) | Bắt buộc in ra số liệu thật: `train_distress_model()` chạy qua cả 5 năm `2021–2025` (0 crash); audit classifier trên `786.587` headlines (`0` removal trong `FIRST_ENTRY`, `0` silent drop ở 5 nhóm chính); bảng so sánh trước/sau 3 model trên cùng protocol. |

---

## 7. Boundaries (Three-Tier Governance)

### ALWAYS (Luôn làm)
- Làm việc trên git worktree / branch riêng (`feat/ml-v3-remediation`), tuyệt đối không commit trực tiếp lên `main`.
- Tuân thủ tuyệt đối RED → Verify RED → GREEN → Verify GREEN → Refactor → Commit cho từng Task.
- Ghi đầy đủ lệnh đã chạy + exit code + output thực tế vào Report File của Task.
- Tuân thủ 6 cổng `GATE-ML-1..6` (`finintel-quant-ml-auditor`).
- Đọc DuckLake qua active snapshot (`end_snapshot IS NULL`), không bao giờ `glob("*.parquet")`.

### ASK FIRST (Phải hỏi Human Partner trước khi thực hiện)
- Thay đổi quyết định về **nhãn chính** nếu kết quả thực nghiệm M2 cho thấy cần tách event type (ví dụ tách `TRADING_RESTRICTION` khỏi `CONTROL`/`FORCED_DELISTING`).
- Thay đổi **model được serve production** từ XGBoost sang Logit (hoặc thuật toán khác) sau khi có bảng paired bootstrap CI ở M4.
- Ghi đè/publish chính thức vào `data/lakehouse/` golden snapshot hoặc push lên remote repository.
- Cài thêm thư viện Python mới chưa có trong `pyproject.toml` / `.venv`.

### NEVER (Cấm tuyệt đối)
- **KHÔNG** dùng random split, `KFold`, `StratifiedGroupKFold`, SMOTE, oversampling, hay tune threshold/hyperparameter trên Test 2025.
- **KHÔNG** sửa B-06 bằng cách materialize test features tại `test_start` (sẽ xóa sạch test set về `0` dòng!).
- **KHÔNG** dùng Isotonic calibration trên OOF nhỏ để cố sửa base-rate shift `6,94% → 3,73%`.
- **KHÔNG** xóa/skip test đang fail, không thêm `# type: ignore` / `# noqa` để qua cổng, không bịa số liệu hay kết luận chưa chạy thực tế.
- **KHÔNG** dùng `force-push`, `git reset --hard`, hay sửa `data/universe_600_800/raw*/` (dữ liệu gốc bất biến).

---

## 8. Success Criteria (Tiêu chí nghiệm thu V1)

V1 chỉ được coi là hoàn tất khi **TẤT CẢ** tiêu chí đo được dưới đây đều đạt bằng chứng tươi:

1. **M1 (`ml-p0-integrity`):**
   - `train_distress_model()` trên dữ liệu thật 685 issuers chạy thành công **5/5 năm (`2021–2025`)** dưới `PURGED_TEMPORAL_OOF` thuần (0 crash, 0 fallback shuffled/grouped).
   - `incremental.py` retrain mode bảo toàn 100% `OUT_OF_SAMPLE_WALK_FORWARD` cho 2021–2024 và ghi `run_id` vào mọi dòng `ML_SCORES_SCHEMA`.
   - `cluster_bootstrap_metrics` dùng vector ngưỡng per-observation $\tau_i$ (không lookahead), `pooled_point.f2_score > 0` và `ci95["f2_score"]` có mặt trong output.
   - `MODEL_VERSION == "xgboost-layer4b-v3"` đồng bộ ở `train.py` và `private_credit/scorer.py`; mọi JSON manifest mới ghi `code_commit_sha`.
   - UI `ModelCardCharts.tsx:40` không còn gán `"Độ chính xác"` cho PR-AUC; 3 vị trí stale `"ngành"` đã sửa.
2. **M2 (`ml-label-engine`):**
   - Chạy bộ phân loại mới trên toàn bộ `786.587` raw headlines trong `data/universe_600_800/raw_regulatory/`:
     - **0** pure removal notices (TR / CONTROL / SUSPENSION) lọt vào `FIRST_ENTRY` (giảm từ `66` về `0`).
     - **0** thông báo `duy trì` / `giữ nguyên` / `tiếp tục` thuần bị gán `FIRST_ENTRY` (được ghi nhận là `CONTINUATION` để kích hoạt trạng thái active distress left-censored mà không tạo onset giả).
     - Khôi phục ≥95% trong số `155` thông báo UPCoM `Thông báo [về việc] hạn chế giao dịch`, `129` `diện bị kiểm soát`, `35` `sang điện kiểm soát`, `26` `dỡ bỏ`, `25` `ra khỏi diện bị kiểm soát`.
     - **0** án phạt giao dịch cá nhân lãnh đạo (`PBC`) và **0** tin kế hoạch khắc phục / cảnh báo lọt vào `FIRST_ENTRY`.
   - Đánh giá trên tập kiểm chứng phân tầng có gán nhãn thủ công (`n >= 200` headlines): **Precision `FIRST_ENTRY` ≥ 0,92**, **Recall `FIRST_ENTRY` ≥ 0,90**.
   - Xuất báo cáo ablation trước/sau hoàn chỉnh (per-year 2021–2025 + pooled + breakdown per event type).
3. **M3 (`ml-features-pit`):**
   - `TINY_DENOMINATOR` với `ebit_ttm > 0` được xử lý nhất quán với `NO_INTEREST_EXPENSE` (loại bỏ vách đá `153,71 → 4,85`).
   - Tách rõ cờ `is_negative_equity` / `is_non_positive_ebitda` trước khi impute median, không trộn với `MISSING_DEPRECIATION_DIRECT_CF`.
   - Piotroski null rate trên ML-scored rows giảm từ `18,14%` xuống `< 6%` (dùng ngưỡng `>= 6/9` valid components + giữ `piotroski_valid_components_count`).
   - `B-06` sử dụng PIT cutoff theo `test_end` (giữ nguyên 100% số dòng test hợp lệ, xóa bỏ leak ICB tương lai và đột biến availability sau `test_end`); `B-07` loại trừ self-inclusion ở cả `temporal_split.py` và `intermediates.py`.
   - Mỗi thay đổi feature (`accruals_to_assets`, `ocf_to_total_debt`, 4Q deltas, Shumway market vars) đều có bảng số liệu **paired cluster bootstrap $\Delta\text{PR-AUC}$** lưu trong artifact JSON — chỉ giữ feature đạt chuẩn cổng.
4. **M4 (`ml-eval-governance`):**
   - `evaluate_walk_forward` xuất `paired_delta_pr_auc_ci95` cho mọi cặp model, `ece_10_uniform`, `ece_10_quantile`, `reliability_bins`, và Test 2025 `unique_issuers` + `ci95`.
   - `model_card_meta` lưu `global_feature_importance` (booster gain + exact TreeSHAP), `model_selection_rule`, và bảng per-event-type recall.
   - Toàn bộ `pytest tests/unit` xanh 100%, không regression.

---

## 9. Scope Boundary: V1 Core vs. Planned Extensions (`PLAN_04` & `PLAN_05`) vs. Deferred

Để giữ các đợt merge gọn, sạch và kiểm chứng được độc lập:
- **V1 Core (`PLAN_01`–`PLAN_03`, `T0.1`–`T3.6`):** Vá toàn bộ lỗi P0/P1, làm sạch nhãn, sửa feature/PIT cốt lõi, hoàn thiện đánh giá & governance.
- **V1.5 Hardening (`PLAN_04`, `T4.1`–`T4.5` — tùy chọn nối tiếp ngay sau V1):** Khép kín 100% 4 lỗi code nhỏ (`tiny_floor` CCC/FCF/rev-growth, 2 biên PIT restatement `t-8`/loss-streak, `strict_years` & 12 stale docstrings), thêm **Saerens (2002) Prior-Shift Calibration**, và tự động hóa **Dual-Agent `T1.4` + Cohen's κ**.
- **V2 Signals & Coverage (`PLAN_05`, `T5.1`–`T5.6` — chạy sau khi V1/V1.5 đã khóa baseline `v3`):** Khai thác biến thị trường + thanh khoản VN (`market_prices.parquet`), tín hiệu dẫn trước `WARNING` / `EXCEPT_FOR` / `GOING_CONCERN` / quản trị (`raw_regulatory/`), Q4 Audit-Adjustment & Dechow F-Score, PIT Cluster-Peer Z-score (**Hoberg & Phillips 2016**), track **`ANNUAL-685`** + **Docling CafeF PDF** (`Ask First` trước khi cài `docling`), và **Firecrawl Survivorship Audit**.
- **Vẫn nằm ngoài phạm vi (Deferred beyond V2):**
  1. Thử nghiệm đổi họ thuật toán (LightGBM / CatBoost / HistGradientBoosting / Deep Learning + full-text MD&A) — chỉ mở sau khi V2 hoàn tất đo $\Delta\text{PR-AUC}$ của các nguồn thông tin mới.
  2. Hiệu chỉnh lại hệ số Altman Z″ riêng cho Việt Nam & mua dữ liệu lịch sử ICB trả phí (FiinPro/Bloomberg).
  3. Thay đổi Calibration sang Isotonic Regression trên OOF nhỏ (nguy cơ overfit bậc thang).
