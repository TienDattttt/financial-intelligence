# Knowledge Base, Verified Audit Errata & Authoritative References

Tài liệu này là **kho kiến thức đã kiểm chứng** dành cho Coding Agent, Reviewer A/B và Coordinator để đảm bảo mọi dòng code và quyết định kỹ thuật đều bám sát sự thật của repo, chuẩn mực khoa học và tài liệu học thuật gốc — **tuyệt đối không ảo giác, không trích dẫn sai, không lặp lại bẫy phân tích cũ**.

---

## 1. FinIntel 6 Non-Negotiable Anti-Illusion Scientific Gates (`GATE-ML-1..6`)

Mọi PR/Task chạm tầng ML bắt buộc vượt qua toàn bộ 6 cổng này (trích từ `.agents/skills/finintel-quant-ml-auditor/SKILL.md`):

| Gate | Tên cổng | Yêu cầu bất khả xâm phạm |
|---|---|---|
| **GATE-ML-1** | Real Data Provenance & Anti-Survivorship | Ground truth chính là `Mode B (REGULATORY_DISTRESS)` từ nguồn thật có `source_provider`, `source_url`, `event_date`, `effective_from`, `resolution_date`, `event_stage`, `raw_headline`, `payload_sha256`. Ghi nhận `mandatory_delisting_date` và `exchange_delisted_from` ngay cả khi chuyển xuống UPCoM (`H-02`). Không dùng mock/SMOTE/synthetic rows. |
| **GATE-ML-2** | Zero Leakage, Symmetric Censoring & Zero TTM Overlap | Mode B bắt buộc `label_available_at = a_t + 365d` cho **cả `y=1` và `y=0`** (`B-01`). Theo dõi trạng thái distress liên tục PIT-causal `(event_date <= a_t) & (resolution_date is None | a_t < resolution_date)` (`H-05`). Mode A không chia sẻ quý TTM với $X_t$. Khi chạy `PIT_REGIME_SYMMETRIC`, hiển thị đúng `"chuẩn hóa toàn thị trường (Z-Score)"`, không nói sai là chuẩn hóa ngành. |
| **GATE-ML-3** | Fair 3-Model Comparison & Unpenalized Platt Calibration | Đánh giá công bằng 3 model (`Baseline_1_AltmanZ`, `Baseline_2_Logit` clip `[-5, 5]`, `XGBoost`) trên đúng cùng `common_sample_mask`. Platt 1D unpenalized (`penalty=None`, slope clamp `[0.15, 5.0]`) áp dụng đồng nhất cho cả 3 model qua inner Purged Temporal OOF. BSS climatology dùng **duy nhất** `train_prevalence` lịch sử (tuyệt đối không dùng `y_test.mean()`). |
| **GATE-ML-4** | 2-Way Purged Expanding Walk-Forward (`2021–2025`) & Unseen Issuers | Không có fallback về random/shuffled/grouped CV (`113cca7`). Luôn báo cáo cả `positive_rows` lẫn `unique_positive_issuers`, yearly mean ± std, issuer-clustered bootstrap 95% CI, và lát cắt `true_unseen_issuers`. |
| **GATE-ML-5** | Anti-Overfitting, Feature Hygiene & TT200 → TT99 Stability | `min_child_weight` scale theo `scale_pos_weight` (tránh lá 1 positive), `early_stopping_rounds` trên inner purged OOF. Theo dõi PSI và tỷ lệ `*_missing` giữa TT200 và TT99 (`M-05`). |
| **GATE-ML-6** | Credit Output Separation, UI Parity & DuckLake Model Card | Tách tuyệt đối `risk_tier` (`R1..R5`, through-the-cycle) khỏi `risk_market_percentile` (PIT trong quý). Lưu `model_card_meta.parquet` trong DuckLake (`H-04`). Giữ schema và projection giữa backend (`schemas.py`, `tables.py`, `incremental.py`, `serving/queries/`) và frontend đồng nhất (`H-09`). |

---

## 2. Bản Đính Chính Sự Thật Kỹ Thuật (Audit Errata — Đã Kiểm Chứng Ngày 2026-12-03)

Coding Agent và Reviewer **PHẢI** nắm rõ các sự thật dưới đây (nhiều mục đã đính chính bản audit cũ `ML-AUDIT-FINAL-REPORT.md` và bổ sung lỗi P0/P1 mới phát hiện):

1. **Retrain tại `HEAD` (`2fde592`) đang CRASH 5/5 năm (`2021–2025`):**
   - Tại `src/finintel/ml/supervised/train.py:1014-1023`, `stopping_folds = [(tr, va) for tr, va in inner_folds if np.unique(y_train[va]).size == 2][:1]` chọn cứng **Fold 0** (`FY2018`, `35` dòng, `2` positive) **trước khi** kiểm tra `CrossSectionalPreprocessor.fit(tr_df)`. Vì Fold 0 (và cả Fold 1, 2) có **14/23 features là 100% NULL**, `_run_pass1` bắt `InsufficientModelData` rồi bỏ qua, khiến `best_iterations` rỗng và crash ở mọi năm `2021..2025`.
   - Toàn bộ artifact `121157Z` đang serve được train ngày `2026-11-26` (trước `113cca7` `2026-12-01`) bằng `StratifiedGroupKFold(5)` cũ. Code `HEAD` chưa từng được chạy thành công trên dữ liệu 685 DN.
2. **B-08 đã xảy ra thật trong `data/lakehouse` golden snapshot:**
   - File walk-forward đúng là `src/finintel/ml/tables.py:795-925` (`score_and_explain_with_pit_roles`), **không** phải `src/finintel/transform/tables.py`.
   - `data/universe_600_800/lakehouse` (v22, `38.306` dòng, `30` cột) có `9.152` `OUT_OF_SAMPLE_WALK_FORWARD`, nhưng `data/lakehouse` (`38.301` dòng, `31` cột, rebuild `2026-12-01` qua `incremental.py`) đã ghi đè sạch `OUT_OF_SAMPLE_WALK_FORWARD = 0` và `IN_SAMPLE_TRAIN = 14.113`!
3. **7 nhóm lỗi đầy đủ của Regulatory Headline Classifier (`src/finintel/ingestion/regulatory_events_collector.py`):**
   - Quét trực tiếp `786.587` raw candidates (`1.645` Vietcap JSON + `2.107` CafeF HTML; provenance `1.406/1.406 = 100%`):
     1. **TR removal → `EVENT` (`65` FE + `24` ESC):** `_RESOLUTION_PATTERNS["TRADING_RESTRICTION"]` thiếu `(?:bị\s+)?` sau `(?:diện\s+)?` và thiếu slot ticker/tên DN, rơi xuống alt trần `|bị` ở `_TRADING_RESTRICTION_RE` (dòng 224). Alt 1 `giao\s+dich` không dấu ở dòng 168 là dead code (`0` match).
     2. **SUSPENSION removal → `EVENT` (`1` FE `HNM` + `10` ESC):** `_RESOLUTION_PATTERNS["SUSPENSION"]` thiếu `tạm ngừng` / `ra khỏi diện tạm ngừng`.
     3. **`155` thông báo UPCoM `Thông báo [về việc] hạn chế giao dịch` (2018–2022, `114` issuers) bị DROP im lặng** vì thiếu `đưa vào`/`bị`/`từ` — đây là nguyên nhân gốc khiến `65` removal và `48` `duy trì` không có entry mở trước đó nên bị gán `FIRST_ENTRY`!
     4. **`129` entry `diện bị kiểm soát` (`91` issuers) bị DROP im lặng** vì `_CONTROL_RE` thiếu `(?:bị\s+)?` sau `diện` — **trực tiếp làm rò rỉ `9/46` (`19,6%`) ca already-distressed (`KSQ`×3 hạng PD #12/#14/#22, `DDG`×1 hạng #11, `AAV`×3, `ECI`×2) vào Test 2025** và `4` false negatives (`MED`×3, `SDC`×1).
     5. **`35` `sang điện kiểm soát`** (`21` issuers — lỗi chính tả `điện` đã xử ở resolution nhưng quên ở `_CONTROL_RE`), **`26` `dỡ bỏ`** (`24` issuers — giọng Bắc), **`25` `ra khỏi diện bị kiểm soát`** (`24` issuers), và **ticker gap** (cả entry lẫn resolution khi chèn mã cổ phiếu/cụm nhiều từ).
     6. **`48–54` thông báo `duy trì` / `giữ nguyên` / `tiếp tục` thuần bị gán sai ngày `FIRST_ENTRY`** (tập trung `2022: 27`, `2023: 18`), phải tách thành `CONTINUATION` (kích hoạt `already_distressed_at_t = True`, **không** tạo onset `FIRST_ENTRY`!).
     7. **Noise lọt vào `FIRST_ENTRY`:** `6` thông báo khôi phục giao dịch toàn thời gian dưới diện kiểm soát (`DLG, HAG, JVC, PXT, VOS, YEG`), `3` thông báo cảnh báo / kế hoạch khắc phục (`ITA 2022`, `SDT 2022`, `SDG 2026`), và `1` án phạt đình chỉ giao dịch cá nhân CEO (`PBC 2026`).
   - **Tác động thật đã đo:** Train `121157Z` bị nhiễm **`178/543` (`32,8%`)**; WF 2021 bị nhiễm **`43,5%`**; WF 2022 bị nhiễm **`34,2%`**; Test 2025 bị rò rỉ **`9/46` (`19,6%`)** repeat-escalation + `1` FP + `4` FN + `57` dòng bị loại oan (`RCC` hạng `R4`).
4. **Train-Serve Skew `TINY_DENOMINATOR`, Dead Sector Imputation & Negative-Denominator Censoring:**
   - Commit `b4e14127` (`27/11`) thêm `MIN_INTEREST_DENOMINATOR_VND = 100M` (`ratios.py:88-89`), nhưng `unsupervised.py:233-237` chỉ xử lý `NO_INTEREST_EXPENSE → p95 (153,71)` mà bỏ sót `TINY_DENOMINATOR`, đẩy DN lãi có lãi vay `<100M` xuống median `4,85`!
   - Vì toàn bộ 685 issuers có `industry_snapshot_date = 2026-11-19`, PIT ICB coverage tại `2025-01-01` là `0,0%` → `prep._industry.shape == (0, 24)` (sector-median imputation không chạy lần nào).
   - Các trạng thái phá sản có tỷ lệ distress `6×–7×` base rate (`NEGATIVE_OR_ZERO_EQUITY`: `32,8–35,6%`; `NON_POSITIVE_EBITDA`: `38,7%`) đang bị NULL hóa và impute về median khỏe mạnh, trộn lẫn với `MISSING_DEPRECIATION_DIRECT_CF` (`8,9%` distress, chiếm `65,4%` tổng số null `net_debt_to_ebitda`, còn riêng 2023–2025 `NON_POSITIVE_EBITDA` chiếm tới **`37,8%`**!).
5. **B-06 (`temporal_split.py:447-513`) — CẢNH BÁO CÁCH SỬA ĐÚNG:**
   - **KHÔNG BAO GIỜ** materialize test features tại `test_start` (vì mọi BCTC năm test đều công bố sau `test_start` → sẽ lọc sạch `0` dòng test!).
   - Cách sửa đúng cho `build_expanding_walk_forward_splits` / `build_pit_two_way_split`: materialize **features** của fold test tại `feature_as_of = min(as_of, test_end + buffer_filing_window)` hoặc riêng từng mốc `test_end` lịch sử cho các năm quá khứ (ngăn future ICB & late cross-provider overrides từ năm 2025–2026 làm biến đổi `26,6%` dòng FY2021 và `23,9%` dòng FY2023), còn **labels** (`build_distress_targets`) vẫn chấm tại `as_of` ($\ge a_t + 365\text{d}$) để đủ chân trời 12 tháng.
6. **B-03 (`pooled F2 = 0.0`) — CẢNH BÁO CÁCH SỬA ĐÚNG:**
   - **KHÔNG** truyền 1 scalar `f2_threshold` của năm 2025 vào `cluster_bootstrap_metrics` (gây lookahead bias cho 2021–2024). Phải hỗ trợ `f2_threshold: float | NDArray[np.floating[Any]]` (giống hệt `reference_prevalence` tại `train.py:1542`) để mỗi dòng $i$ ở năm $y$ dùng đúng ngưỡng đóng băng $\tau_y$ của năm $y$.
7. **PSI Mode-B thực tế & Serving Covariate Shift:**
   - PSI đủ 23 features trên Mode-B (`9.748` vs `1.236`): `mean = 0,0533`, `max = 0,2088` (`overdue_or_late_count_4q = 0,2088`, `revenue_growth_yoy = 0,1083`, `sector_z_ebit_margin = 0,1002`).
   - `already_distressed_at_t` bị lọc khi train nhưng không được gắn cờ khi serve live → `26,9%` DN đang distressed live bị xếp hạng rủi ro thấp `R1/R2`.
   - `accruals_to_assets` mang monotone `+1` ngược tương quan thực (`Spearman = -0,091` train / `-0,050` test) → `0` splits.

---

## 3. Bẫy kỹ thuật DuckLake 7-Snapshot (Bắt buộc tuân thủ khi viết script phân tích)

Trong `data/universe_600_800/lakehouse/data/main/<table_name>/`, DuckLake giữ cả các file Parquet của snapshot lịch sử (ví dụ 4 snapshot Nov 22–23 + 3 snapshot Nov 26 = 7 file). Nếu dùng `pl.read_parquet(".../*.parquet")` hoặc `unique(..., keep="first")`, kết quả sẽ bị **đếm phồng 3×–7×** hoặc **giữ dữ liệu cũ trước backfill**.

**Cách đọc DUY NHẤT hợp lệ khi kiểm chứng trên dữ liệu thực:**

```python
import sqlite3
from pathlib import Path
import polars as pl


def read_active_ducklake_table(lakehouse_root: Path, catalog_sqlite: Path, table_name: str) -> pl.DataFrame:
    """Read ONLY active Parquet files (end_snapshot IS NULL) for a DuckLake table."""
    conn = sqlite3.connect(f"file:{catalog_sqlite}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT df.path
            FROM ducklake_data_file df
            JOIN ducklake_table t ON df.table_id = t.table_id
            WHERE t.table_name = ? AND df.end_snapshot IS NULL
            ORDER BY df.data_file_id
            """,
            (table_name,),
        ).fetchall()
    finally:
        conn.close()
    paths = [lakehouse_root / "data" / "main" / table_name / Path(r[0]).name for r in rows]
    if not paths:
        raise FileNotFoundError(f"No active DuckLake files for table {table_name!r}")
    return pl.concat([pl.read_parquet(p) for p in paths], how="vertical")
```

*(Hoặc sử dụng trực tiếp API nội bộ của dự án: `ParquetRepository.snapshot_session(...)` / DuckDB DuckLake attachment.)*

---

## 4. Nguồn Tham Khảo Học Thuật Đã Kiểm Chứng (Primary Sources)

Coding Agent và Reviewer chỉ được viện dẫn các quy luật/chứng cứ từ các nguồn đã xác minh gốc dưới đây:

| # | Trích dẫn chuẩn | Link / DOI | Ứng dụng trực tiếp vào thiết kế FinIntel V1 |
|---|---|---|---|
| 1 | **Beaver (1966)**, *"Financial Ratios as Predictors of Failure"*, *Journal of Accounting Research* | `10.2307/2490171` | Tỷ số **Cash Flow / Total Debt** (`ocf_to_total_debt`) là predictor đơn biến mạnh nhất — bổ sung ở `T2.5` (hiện repo mới chỉ có `ocf_to_current_liabilities`). |
| 2 | **Altman (1968)**, *"Financial Ratios, Discriminant Analysis and the Prediction of Corporate Bankruptcy"*, *JF* 23(4) | [Wiley](https://onlinelibrary.wiley.com/doi/10.1111/j.1540-6261.1968.tb00843.x) | 95% (63/66) 1-năm trước là in-sample trên mẫu 50/50 cân bằng; 2-năm là 72% bankrupt-only / 83% total. Không dùng làm mục tiêu so với PR-AUC panel hiếm. |
| 3 | **Altman et al. (2017)**, *"Financial Distress Prediction in an International Context"*, *JIFMA* 28(2) | [DOI 10.1111/jifm.12053](https://doi.org/10.1111/jifm.12053) | Z″ gốc chỉ đạt ~0,75 quốc tế (31 nước châu Âu + Mỹ, Trung Quốc, Colombia; không có VN); cần re-estimation riêng từng nước để >0,90. |
| 4 | **Zmijewski (1984)**, *"Methodological Issues Related to the Estimation of Financial Distress Prediction Models"*, *JAR* | `10.2307/2490859` | Choice-based sampling / oversampling và lọc complete-case làm lệch xác suất ước lượng — lý do cấm SMOTE và bắt buộc kiểm soát selection bias (`GATE-ML-1`). |
| 5 | **Shumway (2001)**, *"Forecasting Bankruptcy More Accurately: A Simple Hazard Model"*, *Journal of Business* 74(1) | [PDF](https://www.tylergshumway.org/Shumway-ForecastingBankruptcyAccurately-2001.pdf) | Mô hình discrete-time hazard panel (`300/39.745 = 0,755%`): ~nửa ratio kế toán không có ý nghĩa; biến thị trường (`relative size`, `excess return`, `idiosyncratic volatility`) mạnh nhất — kiểm định ở `T2.6`. |
| 6 | **Campbell, Hilscher & Szilagyi (2008)**, *"In Search of Distress Risk"*, *JF* 63(6) | [NBER WP 12362](https://www.nber.org/system/files/working_papers/w12362/w12362.pdf) | Định nghĩa failure rộng (phá sản + delisting + D rating), annual rate `0,00%–3,67%` (1963–2003) — tương đồng gần nhất với Mode B; cảnh báo base-rate biến động theo chu kỳ vĩ mô. |
| 7 | **Lipton, Elkan & Naryanaswamy (2014)**, *"Optimal Thresholding of Classifiers to Maximize F1 Measure"*, *ECML-PKDD* | `10.1007/978-3-662-44851-9_15` | Cơ sở toán học cho `_optimal_f2_threshold` (`train.py:647`) chọn ngưỡng tối ưu F-beta trên OOF trong $O(N \log N)$. |
| 8 | **Saito & Rehmsmeier (2015)**, *"The Precision-Recall Plot Is More Informative than the ROC Plot When Evaluating Binary Classifiers on Imbalanced Datasets"*, *PLOS ONE* 10(3) | [PLOS ONE](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0118432) | Baseline của PR-AUC = prevalence $P/(P+N)$, còn ROC-AUC cố định `0,5`. Cơ sở bắt buộc sửa nhãn UI `ModelCardCharts.tsx` và luôn báo cáo PR-AUC kèm prevalence. |
| 9 | **Barboza, Kimura & Altman (2017)**, *"Machine learning models and bankruptcy prediction"*, *ESWA* 83 | [DOI 10.1016/j.eswa.2017.04.006](https://doi.org/10.1016/j.eswa.2017.04.006) | ML vượt truyền thống ~10 điểm % (RF 87% accuracy vs Logit 69% vs LDA 50% trên test cân bằng) — ưu tiên dữ liệu/nhãn trước đổi thuật toán. |
| 10 | **López de Prado (2018)**, *Advances in Financial Machine Learning*, Ch. 7 (*Cross-Validation in Finance*) | Wiley ISBN 978-1119482086 | Cơ sở của Purged Temporal CV + Embargo trên nhãn có horizon chồng lấn 365 ngày (`train.py:595-645`). |
| 11 | **Mai, Tian, Lee & Ma (2019)**, *"Deep learning models for bankruptcy prediction using textual disclosures"*, *EJOR* 274(2) | [PDF](https://fengmai.net/wp-content/uploads/2019/05/Mai2019-Deep-learning-models-for-bankruptcy-prediction-using-textual-EJOR.pdf) | Panel A (Random split, kế toán + thị trường): DL+Text `0,856` vs DL-only `0,817` (`+3,9` pts; LR `0,808`). Panel B (**Out-of-Time**): LR `0,771`, DL `0,807`, RF `0,814`, Mixed `0,842`. |
| 12 | **Tran et al. (2022)**, *"Financial Distress Prediction for Vietnamese Listed Companies"*, *Data* 7(11):160 | [MDPI](https://www.mdpi.com/2306-5729/7/11/160) | VN `3.277` obs (`13,3%` distressed), RF `0,9788` / XGB `0,9702` nhưng dùng **SMOTE trước khi chia 70/30** + nhãn tĩnh — là ví dụ điển hình của **anti-pattern rò rỉ**, không được lấy làm mục tiêu. |
| 13 | **Tran et al. (2023)**, *"Revisiting Altman's Z''-score model in Vietnam"*, *PLOS ONE* | [PLOS ONE](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0284451) | Chỉ 4 tỷ số kế toán cốt lõi (`EBIT/TA`, `NI/TA`, `TL/TA`, `TE/TL`) có sức dự báo ổn định ở VN → cảnh báo đa cộng tuyến và cần kiểm soát redundancy. |
| 14 | **Pawala, Narkbunnum & Wisaeng (2026)**, *"From Static Labels to Event-Based Prediction: A Temporal Machine-Learning Framework for SME Business Dissolution in an Emerging Market"*, *JRFM* 19(9):652 | [MDPI](https://www.mdpi.com/1911-8074/19/9/652) | **Tham chiếu định lượng then chốt:** Entity leakage (ungrouped CV) thổi phồng `+0,085` ROC (`0,721→0,806`) và `+0,099` PR (`0,152→0,251`); chuyển nhãn static → event-based hạ PR-AUC `0,152→0,090`; Out-of-Time XGB `0,752–0,759`; sử dụng **paired block/cluster bootstrap** (Table 18) để so sánh model trên cùng panel — áp dụng trực tiếp vào `T3.1`. |
| 15 | **Le & Tam (2026)** (*Cogent Bus. & Mgmt.* 13(1):2670659) & **Nguyen et al. (2026)** (*JMMF*, DOI `10.22054/jmmf.2026.93270.1292`) | [Taylor & Francis](https://www.tandfonline.com/doi/full/10.1080/23311975.2026.2670659) / [JMMF PDF](https://jmmf.atu.ac.ir/article_21963_46c85a6dfe472b343313ad79d138342c.pdf) | Các nghiên cứu out-of-time tại VN gần đây (lưu ý: tác giả chính bài *JMMF* là **Nguyen**, không phải "Vu"). Khoảng trống khoa học thực sự của FinIntel là kết hợp **purged + embargoed walk-forward với firm-clustered inference** trên sự kiện pháp lý thực. |
| 16 | **Quy định pháp lý Việt Nam:** Nghị định `155/2020/NĐ-CP` (Điều 120), Thông tư `96/2020/TT-BTC` (thời hạn công bố BCTC), Quyết định `22/QĐ-HĐTV` VNX, Thông tư `200/2014/TT-BTC` & `99/2025/TT-BTC` | [`docs/compliance/VN_REGULATORY_COMPLIANCE.md`](../docs/compliance/VN_REGULATORY_COMPLIANCE.md) | Cơ sở phân biệt biện pháp sàn (`CONTROL`, `TRADING_RESTRICTION`, `SUSPENSION`, `FORCED_DELISTING`) với `WARNING` (cảnh báo) và phân biệt án phạt cá nhân với quyết định lên mã chứng khoán. |
| 17 | **Saerens, Latinne & Decaestecker (2002)**, *"Adjusting the Outputs of a Classifier to New a Priori Probabilities: A Simple Procedure"*, *Neural Computation* 14(1):21–41 | `10.1162/089976602753284446` | Cơ sở thuật toán **SLD prior-probability shift adjustment** & EM unlabeled prior estimation (`T4.4`) để khắc phục over-prediction `6,94% → 3,73%` mà không phá ranking PR-AUC/ROC-AUC. |
| 18 | **Dechow, Ge, Larson & Sloan (2011)**, *"Predicting Material Accounting Misstatements"*, *Contemporary Accounting Research* 28(1):17–82 | `10.1111/j.1911-3846.2010.01041.x` | Cơ sở xây **Dechow F-Score** & **Q4 Audit-Adjustment downward gap** (`ANNUAL − sum(Q1..Q4)`) tại `T5.3` nhằm bù đắp việc FHSC thiếu chuỗi `CORRECTION` restatement lịch sử. |
| 19 | **Hoberg & Phillips (2016)**, *"Text-Based Network Industries and Endogenous Product Differentiation"*, *Journal of Political Economy* 124(5):1423–1465 | `10.1086/688176` | Cơ sở thay thế mã ngành tĩnh bằng **nhóm đối thủ động PIT** (`PIT_ACCOUNTING_CLUSTER` từ PCA+K-Means tại `T5.4`) khi thiếu lịch sử phân ngành ICB 2018–2026. |
| 20 | **Gilardi, Alizadeh & Kubli (2023)**, *"ChatGPT Outperforms Crowd Workers for Text-Annotation Tasks"*, *PNAS* 120(30):e2305016120 | `10.1073/pnas.2305016120` | Cơ sở quy trình **Dual-Agent Annotation + Cohen's κ + Human Adjudication chỉ trên ca bất đồng** (`T4.5` hỗ trợ `T1.4`), giảm 85–90% công sức thủ công mà vẫn giữ chuẩn khoa học. |
| 21 | **Shumway (1997)**, *"The Delisting Bias in CRSP Data"*, *Journal of Finance* 52(1):327–340 | `10.1111/j.1540-6261.1997.tb03818.x` | Chuẩn học thuật định lượng delisting/survivorship bias (`T5.6`). |
| 22 | **Docling (IBM Research, MIT)** & **MinerU (OpenDataLab)** | [docling-project/docling](https://github.com/docling-project/docling) / [opendatalab/MinerU](https://github.com/opendatalab/MinerU) | Thư viện mã nguồn mở hàng đầu trích bảng BCTC từ PDF (`TableFormer` chạy CPU ở Docling; layout/VLM cho PDF scan phức tạp ở MinerU), kết hợp `AccountingIdentityGate` tại `T5.5b`. |
