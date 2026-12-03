# BÁO CÁO AUDIT ML — financial-intelligence: Vì sao độ chính xác không cao?

**Repo:** `~/workspace/financial-intelligence`, branch `main`, HEAD `2fde592` ("merge(frontend): integrate UI performance, Lightweight Charts v5, and motion polish", pull ngày 2026-12-03).
**Phạm vi:** chỉ phần machine learning — dữ liệu, nhãn, đặc trưng, chia tập, thuật toán, metrics, serving. Audit only: không sửa code repo, không commit, không push.
**Phương pháp:** 5 chuyên gia Round 1 (dữ liệu & nhãn; features; splits/eval; thuật toán/code; literature) + 3 challenger Debate Round 1 + 3 verifier Debate Round 2 = 11 agent, mọi claim đều đối chiếu primary source (code `file:line` hoặc artifact JSON/parquet). Mọi con số trong báo cáo này đều ghi kèm **run id** — vì repo có 2 run "hiện tại" với số khác nhau (xem §2).
**Ngày:** 2026-12-03. **Workspace:** `~/workspace/ml-audit-20261203/` (toàn bộ báo cáo chuyên gia, debate, log điều phối).

> **Quy ước đọc số:** run **served** (model đang chạy trên production) là `ml03b_685_eval_20261126T121157Z` (gọi tắt **121157Z**, `as_of` 2026-11-26) — đã xác minh từ nội dung golden snapshot `snap_20261201T073753Z_golden_u685_pub_20261201` (xem §2.3). Run **pub** `ml03b_685_eval_20261126T091019Z` (gọi tắt **091019Z**, `as_of` 2026-11-25) là run publish trung gian; số của nó được ghi trong ngoặc khi khác biệt. Mọi số không ghi run id đều là của **121157Z**.

---

## 1. Tóm tắt điều hành — câu trả lời ngắn gọn

### 1.1 Nguyên nhân số 1: nhãn (label) bị nhiễu nặng — không phải do thuật toán

**Phát hiện lớn nhất của audit:** bộ phân loại headline (regex) xây dựng nhãn regulatory **phân loại sai có hệ thống các thông báo GỠ BỎ hạn chế giao dịch thành onset distress** — 65/338 first entries (19,2%) là thông báo gỡ bỏ, cộng 49–53 first entries "duy trì" bị ghi sai ngày onset; tổng cộng **114–118/338 (33,7–34,9%) first entries có vấn đề về onset**. Các công ty bị ghi "distress bắt đầu" đúng vào ngày họ **thoát** khỏi diện hạn chế, và interval distress mở vô thời hạn sau đó (xem §4.1). Không model nào học tốt được từ target mà 1/3 số positive bị gán sai ngày — đây là trần (ceiling) của độ chính xác, không phải do XGBoost yếu.

### 1.2 Xếp hạng nguyên nhân (theo sức mạnh bằng chứng × tác động)

| Hạng | Nguyên nhân | Mức bằng chứng | Tác động ước tính | Chi tiết |
|---|---|---|---|---|
| **#1** | **Nhiễu nhãn: bug regex classifier + nhãn là quy trình hành chính, không phải distress tài chính** | **Đã chứng minh** (chạy lại classifier, đếm lại từ ledger, đọc code) | Lớn nhất — ~19% first entries là gỡ bỏ; 34% onset có vấn đề; chỉ 7 sự kiện audit-opinion trong 8 năm | §4.1 |
| **#2** | **Hiếm (rare events) + prevalence thấp — precision bị giới hạn bởi số học** | **Đã chứng minh** (số học + literature) | Cấu trúc — PR-AUC 0,315 ở prevalence 3,7% đã gấp ~8,5 lần baseline; ROC cao + precision thấp là kết quả *bình thường*, không phải lỗi model | §3.2, §5 |
| **#3** | **Đánh giá trung thực (purged walk-forward) so với số rò rỉ trong literature** | **Đã chứng minh** (Pawala +0,085/+0,099; Tran 2022 là static classification + SMOTE-trước-split) | Đo lường — số của repo *phải* thấp hơn các paper VN 0,97–0,98; khoảng cách đó là bằng chứng trung thực, không phải khoảng cách chất lượng | §5 |
| **#4** | **Thiên lệch chọn mẫu: phân khúc distressed nhất bị loại khỏi training** | **Đã chứng minh** (đếm trực tiếp từ parquet) | Lớn — 87 công ty UPCOM annual-only (79 distressed = 24,8% tổng số distressed) vĩnh viễn vô hình; exact-filing guard loại ~nửa mẫu labeled | §4.2 |
| **#5** | **Thiếu thông tin: không biến thị trường, không lag/delta, thiếu cash-flow/total-debt; model dồn vào khối profitability** | **Đã chứng minh** (đếm từ code; ablation Merton có số liệu) | Trung bình–lớn, và là hướng sửa có tác động nhất sau nhãn | §4.3, §5 |
| **#6** | **Mẫu positive quá nhỏ → mọi metric đều nhiễu** | **Đã chứng minh** (46 positives ở test 2025; CI pooled PR-AUC rộng [0,200–0,321]) | Trung bình — chênh lệch PR-AUC 0,05–0,08 giữa 2 run chỉ do thêm 1 ngày dữ liệu | §3, §4.4 |
| **#7** | **Không có bước chọn model; Logit ≈ XGBoost — thuật toán KHÔNG phải nút thắt** | **Đã chứng minh** (Logit thắng XGBoost về PR-AUC pooled cả 2 run; CI chồng lấn) | Nhỏ — đổi thuật toán không sửa được vấn đề; đừng dẫn đầu bằng hướng này | §4.5 |
| **#8** | **Lỗi code đã chứng minh (pooled F2 = 0.0; Piotroski null; test features tại `as_of`; 2021 fold không tái lập được; metrics không tái lập từ HEAD)** | **Đã chứng minh** (đọc code + artifacts) | Trung bình (uy tín/báo cáo) — làm sai lệch những gì được publish và hiển thị, nhưng không phải nguyên nhân chính của PR-AUC thấp | §4.6 |

### 1.3 Phán quyết về suy đoán ban đầu của Clark

Clark đoán "khả năng cao là do dữ liệu hoặc lúc chia các tập". **Một nửa đúng, một nửa sai:**
- **Đúng — dữ liệu:** nguyên nhân #1 (nhiễu nhãn), #4 (thiên lệch chọn mẫu), #5 (thiếu thông tin) đều thuộc về dữ liệu/nhãn/features. Đây mới là câu chuyện chính.
- **Sai — chia tập:** protocol chia tập của repo **đúng chuẩn và trung thực** (purged walk-forward theo thời gian, threshold chọn trên OOF, không leakage có ý nghĩa — xem §4.4). Nó không gây ra độ chính xác thấp; ngược lại, chính vì nó đúng nên số đo được mới thấp hơn các paper dùng random split. **Không được "sửa" protocol bằng cách nới lỏng nó để số đẹp hơn** — đó sẽ là tự lừa mình (xem "What NOT to do", §7.7).

### 1.4 Con số headline đã chốt (run served 121157Z; 091019Z trong ngoặc)

Test 2025 (Q1–Q3, TT200-only): **n = 1.234** (1.236 tổng), **46 positives / 28 issuers**, prevalence **3,73%**.

| Model | ROC-AUC | PR-AUC | F2 (threshold đã freeze) | Brier / BSS |
|---|---|---|---|---|
| **XGBoost (served)** | **0,807** (0,814) | **0,315** (0,325) | **0,386** (0,392) @ 0,0871 | 0,0319 / 0,119 |
| Logit (Shumway-style) | 0,795 (0,795) | **0,355** (0,349) | 0,349 (0,350) | 0,0319 / 0,119 |
| Altman Z″ (baseline) | 0,508 (0,508) | 0,064 (0,064) | 0,150 (0,154) | 0,0370 / −0,020 |

Walk-forward pooled 2021–2025 (121157Z): XGB PR-AUC **0,252 [95% CI 0,200–0,321]**, ROC **0,762**; Logit PR-AUC **0,262 [0,204–0,327]**, ROC 0,729. Yearly-mean PR-AUC: XGB 0,313, Logit 0,329.
**Không có metric "accuracy" nào trong repo** — xem §3.3: con số "XGBoost 0.88" trong luận văn gần như chắc chắn là ROC-AUC (in-sample train 0,887) bị gán nhãn sai thành accuracy.

---

## 2. Bối cảnh: repo, run nào là "hiện tại", và pull mới nhất

### 2.1 Pull 2026-12-03 — không đổi code ML
HEAD `2fde592`; 8 commit từ `36025e0` toàn frontend perf / serving caches / VPS deploy. Không file ML nào thay đổi trong đợt pull này (grep `ml|model|train|feature|label|distress` chỉ match 2 file deploy do chứa chuỗi "model" trong tên). Toàn bộ audit này áp dụng cho code ML tại HEAD.

### 2.2 Hai run "hiện tại" — và cách audit xử lý
- `latest_model_manifest.json` → run `121157Z` (bundle served).
- Chuỗi publish/snapshot trung gian → run `091019Z` (snapshot `snap_20261126T092937Z…`, DuckLake v16).
- Mỗi file `eval_summary_685.json` tự trỏ về chính nó qua `publish_info.served_model_card_run_id` — field này **không phải** pointer toàn cục (hiệu chỉnh từ claim của chuyên gia (c)).
- Số headline khác nhau thật giữa 2 run: ROC 0,814 vs 0,807; PR 0,325 vs 0,315; R5 cutoff 0,349 vs 0,368 — chỉ do thêm 1 ngày filings (`as_of` 11-25 → 11-26; `facts_raw_rows` 2.328.510 → 2.379.058). PR-AUC từng năm 2023/2024 của XGB đổi 0,289→0,341 và 0,203→0,279 giữa 2 run.

### 2.3 Snapshot đang serve là 121157Z (đã xác minh từ nội dung)
Golden snapshot live `snap_20261201T073753Z_golden_u685_pub_20261201` (build 01/12) chứa model card `run_id = 121157Z`, per-year PR-AUC 0,2349/0,3953/0,3414/0,2791/0,3153, Platt 1,4160/0,3359, R5 0,3676, và chỉ ship thư mục run `121157Z`. **Hiệu chỉnh MEMORY:** ghi chú cũ nói snapshot KiWorks "derives from 091019Z" là nhầm — 091019Z chỉ là snapshot publish trung gian của chính nó; snapshot live là golden 01/12 với nội dung 121157Z. Hai pointer thực chất **đồng ý** nhau ở 121157Z đối với snapshot live. (Chênh 5 rows scores 38.301 vs 38.306 local là drift sau 01/12, đã xác minh qua `tasks/go-live-status-2026-12-01.md:28`.)

### 2.4 Lịch sử run — vì sao số nhảy vọt 22/11 → 26/11
| Run | as_of | facts_raw_rows | Train rows/pos | Test XGB PR-AUC |
|---|---|---|---|---|
| Nov 22 (`180217Z`/`234743Z`) | 2026-11-22 | 1.934.382 | 8.115 / 207 (2,55%) | 0,145 |
| Nov 23 (`055713Z`) | 2026-11-23 | 1.934.382 | 8.115 / 207 (2,55%) | 0,156 |
| Nov 26 (`091019Z` = pub) | 2026-11-25 | 2.328.510 | 9.749 / 544 (5,58%) | 0,325 |
| Nov 26 (`121157Z` = served) | 2026-11-26 | 2.379.058 | 9.748 / 543 (5,57%) | 0,315 |

Test PR-AUC tăng 2,24× (0,145→0,325) giữa 2 kỷ nguyên. Nguyên nhân đã chốt sau debate: **data reload +20% facts và backfill ngày công bố chính xác** (các row mới-exact có tỷ lệ positive cao bất thường: 2021 +358 rows/+108 pos = 30%; 2022 +264 rows/+111 pos = 42,0% (run 121157Z; run pub 091019Z: +265/+112)), **không phải** commit `dcefb89` viết lại Mode B — vì `dcefb89` (22/11 04:03) có trước cả 2 đợt run, và nhóm đối chứng expanded-branch gần như không đổi (775→776 positives). Có một thay đổi code xen giữa (`0aeec37`, 23/11: đổi giá trị 6/23 features) nhưng thí nghiệm same-data Nov22→Nov23 cô lập tác động của nó chỉ ~+0,01 PR-AUC — cú nhảy chủ yếu là dữ liệu, nhưng so sánh bị confound ở mức ~+0,01 cộng interaction chưa đo được. **Kết luận: không được so sánh metrics qua ranh giới 22/11 → 26/11.**

---

## 3. Metrics — con số nào là thật, con số nào là ảo

### 3.1 Bảng metrics đã đối chiếu (run 121157Z; 091019Z trong ngoặc)
Per-year walk-forward test PR-AUC (XGB / Logit / Altman):

| Năm test | XGB PR | Logit PR | Altman PR | Test rows / pos / prevalence |
|---|---|---|---|---|
| 2021 | 0,235 (0,233) | 0,284 (0,281) | 0,246 (0,246) | 1.970 / 146 / 7,6% |
| 2022 | 0,395 (0,381) | 0,363 (0,365) | 0,458 (0,463) | 1.876 / 159 / 8,5% |
| 2023 | 0,341 (0,289) | 0,307 (0,307) | 0,208 (0,208) | 1.781 / 99 / 5,6% |
| 2024 | 0,279 (0,203) | 0,335 (0,335) | 0,172 (0,172) | 1.724 / 81 / 4,7% |
| 2025 | 0,315 (0,325) | 0,355 (0,349) | 0,064 (0,064) | 1.236 / 46 / 3,7% |

Nguồn: `data/universe_600_800/metadata/ml_runs/<run>/eval_summary_685.json`, `walk_forward_exact.per_year`. Mọi số đã được 2 agent độc lập đọc lại từ artifact; (b) từng claim "XGB thắng Logit 4/5 năm" đã bị **bác bỏ** ở cả 2 run (XGB thắng 1/5 ở 091019Z, 2/5 ở 121157Z).
Lưu ý: **Altman thắng cả 2 model ML về PR-AUC ở năm 2022** (0,458–0,463) nhưng sụp đổ ở 2025 (0,064) — baseline kế toán có năm tốt, năm tệ; không ổn định.

### 3.2 Vì sao PR-AUC "thấp" mà ROC-AUC "cao" — đó là số học, không phải lỗi
- Baseline của PR-AUC = prevalence. Ở test 2025 prevalence 3,7%, PR-AUC 0,315 đã gấp ~8,5 lần random (0,037). ROC-AUC baseline luôn 0,5 bất kể prevalence (Saito & Rehmsmeier 2015 — đã xác minh full text PMC).
- Prevalence test dao động mạnh theo năm: 7,6% → 8,6% → 5,6% → 4,7% → 3,7%. PR-AUC theo dõi prevalence gần như đơn điệu — năm 2025 là năm prevalence thấp nhất nên PR-AUC bị đè xuống dù model không tệ hơn (PR 0,325 là tốt thứ 2 trong 5 năm ở run 091019Z).
- Ở base rate ~1–5%, ngay cả model có recall 90% + specificity 90% cũng chỉ đạt precision ~8% — đó là số học (Shumway 2001: 0,75%/năm; Campbell et al. 2008: 0,0–3,7%/năm — đã hiệu chỉnh từ claim 0,4–3,7%). **"Accuracy thấp" nếu hiểu là precision/F1 thấp thì phần lớn là hệ quả của bài toán, không phải của model.**

### 3.3 "XGBoost accuracy 0.88" — không tồn tại trong repo
- `_metrics()` (`src/finintel/ml/supervised/train.py:671-730`) chỉ trả PR-AUC, ROC-AUC, Brier, BSS, F2, recall@top-5/10% — **không có accuracy, precision/recall, confusion matrix**. Grep độc lập: `accuracy_score` = 0 hit trong `src/`; `accuracy` = 0 hit trong `src/`; `0.88` = 0 hit trong mọi `*.md` và `docs/`; không có file `*.ipynb` nào trong repo.
- Các ứng viên duy nhất cho "0.88", tất cả đều là ROC-AUC, không phải accuracy: in-sample train XGB ROC-AUC **0,887** (run Nov 22) / 0,873 (121157Z; 0,874 ở 091019Z); walk-forward 2023 XGB ROC-AUC 0,886–0,894. Ứng viên khả dĩ nhất là **in-sample train ROC-AUC 0,887 bị gán nhãn sai thành accuracy** — tệ nhất trong các ứng viên vì nó không phải out-of-sample.
- Frontend còn góp phần gây hiểu lầm: `ModelCardCharts.tsx:40` gán nhãn PR-AUC là **"PR-AUC (Độ chính xác nhóm hiếm)"** — PR-AUC không phải accuracy. Đây là label duy nhất chứa "chính xác" trong `frontend/src`; không có F2 hay "accuracy 0.88" nào hiển thị (đã quét toàn bộ frontend). Methodology tab thậm chí nói rõ bản hiện tại **chưa kèm báo cáo Walk-Forward**.
- **Hệ quả cho luận văn:** mọi claim "accuracy 0.88" phải được rút lại hoặc ghi lại đúng là ROC-AUC kèm run id và tính chất in-sample/out-of-sample. Trích dẫn "the" headline ROC/PR mà không kèm run id là mơ hồ ~0,01 PR-AUC và 0,018 R5 cutoff.

### 3.4 Baseline — cái gì đã được tính thật
- **Altman Z″ là baseline thật** (tính trong code, Platt-calibrated công bằng như XGB): test 2025 ROC 0,508 / PR 0,064 / BSS −0,020 (tệ hơn dự báo prevalence). **Không được gán bất kỳ số mạnh nào cho Altman.** Altman đồng thời là 1 trong 23 features của XGBoost nên so sánh "XGB vs Altman" là nested, không độc lập.
- **Logit Shumway-style (L2, C=0.1, class_weight balanced)** là baseline thứ hai, và nó **thắng XGBoost về PR-AUC** pooled cả 2 run (0,262 vs 0,252 ở 121157Z; 0,264 vs 0,229 ở 091019Z) và yearly-mean (0,329 vs 0,313) — nhưng CI chồng lấn mạnh (XGB [0,200–0,321] vs Logit [0,204–0,327]) nên khác biệt **không có ý nghĩa thống kê**.
- **Không có baseline naive EBIT<interest trong repo này** (đừng nhập từ RiskDesk — ở đó baseline là accounting rule với AP 0,625 / F2 0,893, không phải Altman).

---

## 4. Phát hiện theo từng mảng

### 4.1 Nhãn — nguyên nhân #1 (đã chứng minh, tác động lớn nhất)

**Định nghĩa nhãn chính xác (Mode B, production):** `src/finintel/ml/supervised/target.py:201-226, 313-367`. Positive = first entry (`event_stage == "FIRST_ENTRY"`) vào CONTROL / TRADING_RESTRICTION / SUSPENSION / FORCED_DELISTING / ADVERSE_OR_DISCLAIMER_AUDIT với `event_date` trong `(a_t, a_t+365d]`, trong đó `a_t` = ngày BCTC quý trở nên khả dụng. Cả y=1 và y=0 đều yêu cầu `a_t+365d <= as_of` (symmetric horizon completeness, B-01). Hàng đã distressed tại t (`already_distressed_at_t`) bị **loại trước training/eval** — model chỉ dự báo *onset*, không dự báo continuation.

**Nhãn là gì — và không phải là gì:** đây là nhãn **quy trình hành chính của sàn**, không phải phá sản, vỡ nợ, hay EBIT<interest. Nó trả lời "sàn có áp biện pháp với công ty này trong 12 tháng tới không?" — một quyết định hành chính chịu ảnh hưởng của nộp trễ, quản trị, kiểm toán, quy định — các ratio tài chính chỉ là nguyên nhân gián tiếp. Mode A (`FUNDAMENTAL_DISTRESS`: vốn chủ âm ở t+1..t+4, hoặc thanh khoản/lỗ nặng đúng tại t+4 — "0% TTM overlap") có ý nghĩa tài chính hơn nhưng còn yếu hơn (XGB PR-AUC 0,105–0,224 các năm 2021–2024; 0 labeled rows cho 2025 vì t+4 chưa tồn tại) và chỉ là ablation arm, không phải production target. **Cả 2 mode đều không phải bankruptcy/default/EBIT<interest.**

**Bug regex classifier — đã chứng minh bằng thực thi độc lập (2 agent):**
- Pattern resolution TRADING_RESTRICTION (`regulatory_events_collector.py:167-171`) đòi `hạn` ngay sau `(?:diện\s+)?`, nhưng headline thật của HOSE viết `diện **bị** hạn chế giao dịch` — chữ "bị" làm pattern trượt, headline rơi xuống entry regex, trong đó alternative trần `bị` (`_TRADING_RESTRICTION_RE`, lines 223-226) match `bị hạn chế giao dịch` → phân loại thành **EVENT (onset)**. Test tách biệt chứng minh chỉ riêng "bị" đã đủ gây sai (không cần ticker). *Round 3 bổ sung:* alternative đầu của pattern kết thúc bằng `giao\s+dich` **không dấu** nên là dead code với headline có dấu — chỉ alternative thứ hai (giống hệt, có dấu) mới hoạt động; vô hại về kết quả nhưng là lỗi vệ sinh regex cần dọn cùng lúc.
- **Lỗi thứ hai — ticker gap (phát hiện mới ở Debate Round 2):** pattern đòi "ra" ngay sau "cổ phiếu" (tùy chọn) nhưng headline thật chèn ticker (`đưa cổ phiếu ACS ra khỏi…`) → trả `None` (bị drop). Cả removal không-"bị" có ticker và **entry thật có ticker** đều bị drop — kênh mất dữ liệu song song với kênh phân loại sai. Pattern "ideal case" của tác giả gần như không bao giờ xuất hiện trong headline thật (60/65 removal first entries dùng đúng dạng `đưa cổ phiếu {TICKER} ra khỏi diện bị hạn chế giao dịch`).
- **Định lượng (đã hiệu chỉnh qua 2 vòng debate):** 65/338 first entries (19,2%) là thông báo gỡ bỏ thuần túy (37,1% số TR first entries); 49 (strict) – 53 (loose) first entries "duy trì" bị ghi sai ngày onset (tập trung 2022: 27, 2023: 18 — không phải left-censoring 2018); **hợp 114–118/338 (33,7–34,9%) first entries có vấn đề về onset**. Tỷ lệ TR trong first entries sau hiệu chỉnh: **40,3%** (110/273), CONTROL 39,2% — TR chỉ dẫn trước 1,1 điểm, không phải 12,9 điểm như số thô (51,8%).
- **Hậu quả kép:** (i) nhãn y=1 sai trong 4 quý trước onset giả; (ii) `train.py:750-751` loại **toàn bộ các quý sau onset** của công ty đó (`already_distressed_at_t`) — ACS, G20, SAC mất toàn bộ lịch sử sau onset; DTC mất 2018–2025. Interval bogus mở vô thời hạn (`resolution_date = NULL`) cho tới khi bị hủy niêm yết hoặc có resolution thật nhiều năm sau. 64 issuers có first entry duy nhất là một removal.
- **Không có validation nào:** grep toàn repo không có precision/recall/F1/hand-labeled validation cho classifier; test duy nhất là unit test 7 case tự chọn (`test_regulatory_events_collector.py:116-190`). Provenance thì tốt (18/20 headline mẫu tìm thấy verbatim trong raw Vietcap receipts) — dữ liệu không bị bịa, nhưng **phân loại thì sai có hệ thống**.
- **"TR chủ yếu là hành chính" — đã bị hạ cấp:** chỉ 22/1.406 headline nhắc nộp trễ; repo không tabulate trigger nào (chỉ trích Decree 155/2020 art. 120, VNX Decision 22). Nộp trễ bản thân nó đã là correlate của distress (chính repo cũng có feature `overdue_or_late_count_4q`) — hình thức hành chính ≠ nguyên nhân phi-distress. Claim đúng phải là: "nhãn là regulatory-process proxy, modally TR (40,3% first entries thật), gần như không có audit-opinion ground truth (7 sự kiện, 1 first entry trong 8 năm)".

### 4.2 Dữ liệu & phủ sóng — nguyên nhân #4 (đã chứng minh)

**Nguồn (không phải HuggingFace — HF dataset thuộc về RiskDesk):** BCTC từ FHSC Open API (`open-api.fhsc.com.vn`, 100% facts); bổ sung Vietcap IQ (73.132 rows); regulatory events từ Vietcap IQ news + CafeF (headline keyword classification); universe từ FHSC catalog; giá thị trường chỉ dùng cho Merton ablation.
**Universe:** 685 issuers (HOSE 280, UPCOM 295, HNX 110), snapshot catalog 2026-11-19; 10 ICB L2, **không có financials** (loại theo thiết kế, `issuer_bootstrap.py:164,247`); `delisted_date` null cho cả 685 dù có 147 sự kiện FORCED_DELISTING — **survivorship bias không lượng hóa được** (số công ty delisted/dropped trước 2026-11-19 là UNVERIFIABLE từ repo; bound từng phần: cả 101 issuers có FORCED_DELISTING 2018+ vẫn còn trong catalog — 0 missing).

**87 công ty UPCOM annual-only — phân khúc distressed nhất bị loại:**
- 87/685 issuers (12,7%), toàn UPCOM, có 0 QUARTER facts (72.960 rows toàn ANNUAL); **79/87 (90,8%) đã từng distressed = 24,8% tổng số 318 ever-distressed issuers** — vĩnh viễn vô hình với pipeline chỉ chạy QUARTER (`scored_period_types: ["QUARTER"]`). Model chỉ học distress từ các công ty đủ khỏe để nộp quý.
- **Không phải filter trong repo:** ingestion request cả QUARTER+ANNUAL cho mọi ticker (`src/finintel/pipeline/ingest.py:1619` — `periods = (PeriodType.QUARTER, PeriodType.ANNUAL)`); FHSC trả về 0 quý. Kiểm chứng nguồn độc lập (CafeF archive): 58/87 có ≥1 tài liệu quý, **21/87 có ≥1 BCTC quý hợp nhất** (median 17 quý; MEC 43, CMT 33, LTC 31) — khôi phục được bằng scraper + PDF extraction (chưa có code trong repo); 29/87 không có tài liệu quý nào ngay cả ở CafeF (có thể thực sự chỉ nộp năm).
- **Exact-filing guard loại ~nửa mẫu:** production `require_exact_filing=True` — train 9.748 rows vs 19.295 expanded (run 121157Z; 091019Z: 9.749 vs 19.298); **2018 chỉ giữ 596/2.009 (29,7%)**; fold 2021 chỉ train 2.059 rows / 64 positives. 35,2% facts (810.680/2.305.926) không có ngày công bố chính xác (`STATUTORY_LAG` — ước lượng theo deadline luật định, lạc quan với bên nộp trễ); arm +37d tồn tại chính vì lý do này nhưng hiệu ứng của nó **không ổn định giữa các run** — XGB PR-AUC năm test 2025 (delay37 − expanded): 091019Z −0,081; 121157Z **+0,074**; Nov 23 −0,019; và theo pooled XGB PR-AUC: 091019Z −0,024; 121157Z +0,015 — dấu đổi chiều trong cả hai cách đọc, nên không rút được kết luận ổn định nào từ arm này.
- **Restatement gần như vô hình:** chỉ 20/2.305.926 facts có `revision_reason = CORRECTION`. Pipeline "latest revision visible by `as_of` wins" là PIT-safe theo thiết kế (đã chứng minh — claim "rò rỉ restatement" trong code đã bị **giết** ở debate), nhưng nếu FHSC ghi đè im lặng (cùng filing_id, cùng revision_no=1) thì không code nào phát hiện được — rủi ro provenance, không phải bug code.
- **Thiếu dữ liệu TTM:** flow ratios cần 4 quý liên tục; missingness của `roa` là 31% (2016), 56% (2017), 8,8% (2018), <1% chỉ từ 2023. `net_debt_to_ebitda` thiếu có cấu trúc ~23% các năm gần đây (EBITDA ≤ 0 → null → impute median ngành, tức công ty distressed nhất nhận giá trị đòn bẩy "điển hình").
- **TT99:** filter training `taxonomy_version == "VAS_TT200_2014"` loại toàn bộ 1.662 quý TT99 2026 — **không có bằng chứng OOS nào cho taxonomy đang dùng khi serve**. PSI taxonomy (TT200→TT99) mean 0,024 / max 0,081 — không drift; và PSI train-era vs 2025Q1–Q3 (tính xấp xỉ trên 14 raw features) mean 0,024 / max 0,059 — cũng không drift (xem §4.4 về việc drift claim bị giết).
- **Unmapped metrics:** 4.842.057 rows unmapped vs 2.305.926 mapped — phần lớn là detail lines hợp lệ; không có coverage audit của mapper đối với ML inputs.
- **Bẫy analyst:** thư mục lakehouse chứa 3–7× file DuckLake snapshot cũ (178.631 rows raw vs 27.701 quý deduped) — ai scan thư mục sẽ đếm phồng; rates thì không đổi vì duplicates gần như giống hệt.

### 4.3 Features — nguyên nhân #5 (đã chứng minh)

**Đếm lại từ source: 23 features, không phải 24 hay 26.** `BASE_FEATURES` = `SECTOR_ADJUSTED_FEATURES` = 23 (`train.py:77-85`); manifest xác nhận `feature_count: 23`. "26" là tập **Merton ablation** (23 + `merton_dtd` + `equity_volatility_1y` + `naive_edf`), không phải production. Model thực nhận **46 cột** (23 features + 23 chỉ báo `_missing`). Không có file feature-contract độc lập; các design doc được trích trong docstring **không tồn tại** ở HEAD (`LAYER_4_ANALYTICS_AND_ML.md` từng tồn tại 540 dòng, bị xóa 20/11 bởi `b516904`; `02_ML_DATASET_AND_LABELING_PLAN.md` chưa từng tồn tại trong bất kỳ commit nào; 9 module vẫn trích dẫn chúng).

**Bảng features đầy đủ** (định nghĩa, lag, file:line) nằm trong `specialist-b-features.md` §2. Tóm tắt cấu trúc: profitability (ROA/ROE/ROIC/EBIT margin), liquidity (current/quick/cash, interest coverage, OCF/CL), leverage (liabilities/assets, financial debt/assets, debt/equity, net debt/EBITDA), accruals, Altman Z″, Piotroski, asset turnover, CCC, revenue growth, size percentile, 4 sector-Z, overdue/late count, consecutive loss quarters. Tất cả flow ratios là TTM.

**Model thực chất là model khối profitability:**
- ROA = **49,5% split gain** (tính lại đúng tuyệt đối từ booster dump, 48 cây) — nhưng chỉ **16,5% số splits**, xuất hiện trong 27/48 cây, và SHAP tổng hợp mâu thuẫn thứ tự gain dưới top 2. Khối ROA+ROIC+ROE = **57,6% gain**. Claim đúng: "khối profitability thống trị; ROA là carrier chính trong fit này" — drop ROA thì ROIC/ROE (ρ≈0,9) sẽ gánh thay, nên "effectively 5-feature" phóng đại tính mong manh.
- Top 5 = 87,5% gain. **4 features không split một lần nào:** `accruals_to_assets`, `financial_debt_to_assets`, `overdue_or_late_count_4q`, `piotroski_f_score`. Gần-zero: `revenue_growth_yoy` 0,04%, `quick_ratio` 0,04%, `sector_z_cash_conversion_cycle` 0,002%.
- **Không có global SHAP/importance nào được lưu** — `explain_global_importance` chỉ chạy trong unit test; model card không có importance key; bảng gain của audit là tính lại từ booster dump, không phải artifact repo. Per-row SHAP top-5 thì có (243.622 rows).
- **"sector_z" không phải sector:** production chạy `PIT_REGIME_SYMMETRIC` (ICB coverage <80%) nên cả 4 `sector_z_*` là z-score **toàn thị trường**; tên feature và nhãn tiếng Việt ("chuẩn hóa ngành") gây hiểu lầm. Tổng gain của 4 features này chỉ 1,7%.
- **Không có lag1/delta features** trong production. Delta features (`delta_roa_4q` v.v.) đã build (`intermediates.py:1140+`) rồi drop với lý do "failed OOS ablation criteria" (`train.py:69-76`) — **không có số liệu ablation nào cho delta ở bất kỳ đâu** (đã quét toàn bộ JSON artifacts, model cards, run script, train.py): claim này là **không kiểm chứng được**. Merton ablation thì **có** số liệu (chỉ trong `eval_summary` của 121157Z): pooled XGB PR 0,2593 vs base 0,2523 (tốt hơn nhẹ), yearly-mean 0,3044 vs 0,3132 (tệ hơn nhẹ) — "did not help" là công bằng theo yearly-mean nhưng pooled lại cắt ngược; và EXRET/RELSIZE kiểu Shumway thì **chưa từng thử**.
- **Đa cộng tuyến nặng, không feature selection/VIF:** ROA–ROIC ρ=0,94, fin-debt–D/E ρ=0,95, interest coverage–ROA ρ=0,86; không có code correlation/VIF/selection nào trong `src/finintel/ml/` hay `analytics/`.
- **Missingness là signal — nhưng ý nghĩa kinh tế bị gán sai:** `net_debt_to_ebitda_missing` là split quan trọng thứ 6 (3,8% gain) trong khi ratio chỉ 0,5%; nhưng chỉ **12,2%** số null là NON_POSITIVE_EBITDA — **61,5% là MISSING_DEPRECIATION_DIRECT_CF** (artefact do công ty trình bày BCTC theo phương pháp trực tiếp nên không công bố khấu hao), 26,2% là MISSING_INPUT. Câu chuyện "không tính được EBITDA ⇒ rủi ro" chỉ đúng cho thiểu số nulls; indicator chủ yếu track artefact trình bày — và sẽ shift nếu TT99/thực hành công bố thay đổi.
- **Preprocessing PIT-safe và cẩn thận** (winsor 1%/99% train, RobustScaler fit trên train, impute median ngành → median toàn cục, `_missing` indicators; refit trong từng inner fold) — với quirks: đường XGBoost **không clip sau scaling** (logit clip ±5); công ty không có lãi vay được gán `interest_coverage` = p95 của train (**153,71**) — giá trị tùy ý; outliers thiên văn trong bảng lưu (CCC max 1,04×10¹⁰; 2.244 rows |CCC|>10.000) khiến winsorisation là load-bearing.
- **Không rò rỉ feature→label dưới Mode B** (đã kiểm từng feature): mọi feature chỉ dùng dữ liệu ≤ `a_t`; label Mode A thì tự tham chiếu (xây từ chính các ratio ở t+4) — đừng trích metrics Mode A làm performance model.
- **Thiếu so với literature:** không biến thị trường (Shumway/Campbell: relative size, excess return, volatility — mạnh nhất); không cash-flow/total-debt (Beaver 1966: predictor đơn biến tốt nhất — feature gần nhất `ocf_to_current_liabilities` chỉ 0,2% gain); không audit-opinion làm feature (dù nó là một loại label event); không Ohlson dummies/CHIN; không text/thuyết minh (Mai et al. 2019: text cộng +3,9 điểm AUC like-for-like — đã hiệu chỉnh từ +4,8).

### 4.4 Splits, leakage & protocol — ĐƯỢC MINH OAN (protocol đúng, không phải nguyên nhân)

- **Split logic** (`temporal_split.py:369-430`): thuần thời gian, `test_start = 2025-01-01`, train yêu cầu cả feature availability và label maturity (`label_available_at <= test_start`); không random, không SMOTE, không `train_test_split`/`KFold` trong `src/finintel/ml/`. Không có validation holdout riêng (`validation_start = null` mọi run) — validation hoàn toàn là inner purged-temporal OOF trong train.
- **Embargo ngầm ~1 năm:** quy tắc horizon 365d khiến train thực chất kết thúc ở FY2023 (Q4 2023 phần lớn bị loại), FY2024 là năm embargo ngầm; train 9.748 rows ≈ Σ exact FY2018–2023 (10.194) trừ 446 (run 121157Z); pattern này ổn định qua cả 5 walk-forward folds. Model stale ~15 tháng khi test 2025 — trung thực, không phải leakage.
- **Leakage audit (đã kiểm từng vector):** cùng công ty ở cả train và test — **có, theo thiết kế** (split thuần thời gian, không group theo issuer), nhưng slice `true_unseen_issuers` gần như không khác (run 121157Z: 2025 XGB ROC 0,797 vs 0,807 all-OOS; PR 0,325 vs 0,315; pooled ROC 0,758 vs 0,762) nên **issuer memorisation không thổi phồng metrics** — lưu ý "unseen" chỉ loại issuers từng positive trong train, không phải true issuer holdout. Threshold chọn trên OOF (không phải test) — sạch. Hyperparameter/early stopping trên OOF — sạch. Scaling/imputation fit trên train-only, refit từng fold — sạch. Sector-Z tính riêng trên train/test snapshot, peer pool PIT — sạch (trừ self-inclusion cùng ngày, §4.6). **Restatement trong code — đã giết:** `prepare_periods` lọc `as_of` TRƯỚC khi dedup, chọn revision mới nhất *nhìn thấy được* — PIT-safe theo thiết kế.
- **Drift/staleness làm giảm performance 2025 — ĐÃ BỊ GIẾT (như giải thích nhân quả):** (i) PSI tồn tại và cho thấy **không drift** — PSI taxonomy mean 0,024/max 0,081; PSI xấp xỉ train-era vs 2025Q1–Q3 trên 14 raw features mean 0,024/max 0,059, không feature nào >0,10; missingness còn *giảm* ở 2025 (dữ liệu đầy đủ hơn). (ii) 2025 **không phải năm tệ nhất** — PR-AUC tốt thứ 2/5 năm, ROC giữa bảng; fold 2021 (train tươi nhất tương đối, chỉ 64 positives) mới tệ nhất — phù hợp nhiễu mẫu nhỏ, không phải drift. (iii) **TT99 không thể ảnh hưởng test 2025** vì test rows toàn TT200. Fact stale ~15 tháng vẫn đúng, nhưng không có bằng chứng nó làm giảm performance 2025; PSI 23-feature chính xác vẫn OPEN (cần run tính thêm — xem §7.3).
- **Threshold & calibration:** F2-max trên inner OOF, freeze cho test (XGB 0,0871; Logit 0,0894; Altman 0,0905 ở 121157Z — cụm quanh ~0,09, ngay trên train prevalence 5,6%). Platt slope/intercept fit trên cùng OOF (XGB 1,416/0,336; Altman slope **0,150 = đúng floor clamp** — margin Altman gần như không informative sau Platt). **Không có calibration curve / ECE / reliability diagram nào** trong code/docs/artifacts; tier reliability test 2025 (run 121157Z) cho thấy over-prediction hệ thống ở R1–R3 (R1 mean PD 0,0232 vs empirical 0,0128 — gần gấp 2×; R5 0,390 vs 0,500).
- **Imbalance handling:** không SMOTE/resampling; `scale_pos_weight` **cố tình under-weight** (`clamp(0.15 × neg/pos, 1, 20)` → 2,54 thay vì 16,9 naive); Logit `class_weight="balanced"`; threshold F2 ~0,09 thay vì 0,5. Train prevalence không ổn định qua snapshot (2,55% → 5,58%) nên effective weighting cũng đổi theo — không liên quan modelling.
- **Test-peeking mức quy trình:** test 2025 giống hệt qua cả 7 run — mọi quyết định sau 22/11 đều làm trong lúc đã thấy test 2025; test không còn là pristine holdout (sẽ *thổi phồng* chứ không làm giảm metrics). Walk-forward 2021–2024 là bằng chứng OOS tương đối chưa chạm tới.

### 4.5 Thuật toán & code — nút thắt KHÔNG nằm ở thuật toán

**Inventory (đã quét toàn repo):** chỉ có XGBoost (served), Logistic Regression L2 (baseline), Altman Z″ (rule), và unsupervised PCA + K-Means + IsolationForest (mô tả, không dự báo distress). **Chưa từng thử LightGBM / RandomForest / HistGradientBoosting / neural net** trong repo này. Merton features định nghĩa nhưng không đưa vào training.
**Hyperparameters XGBoost** (`train.py:542-577`): `max_depth=3`, `learning_rate=0.03`, `subsample=0.75`, `colsample_bytree=0.7`, `reg_lambda=10.0`, `reg_alpha=1.5`, `max_delta_step=1.0`, `eval_metric="aucpr"`, monotone constraints, `base_score=0.13043478` (= 0.15/1.15), `scale_pos_weight=2.5428`, `min_child_weight=10.0`, `n_estimators=48` (early-stopped, max 400, early-stopping 25 rounds). Logit: L2 `C=0.1`, `class_weight="balanced"`, features clip (−5, 5).
**Không có bước chọn model nào:** XGBoost được hard-code làm served; cả 3 model luôn được train và báo cáo nhưng không có code nào so sánh hay chọn winner. Nếu tiêu chí là PR-AUC (chính metric dùng cho early stopping) thì **Logit sẽ thắng**; nếu là ROC-AUC/F2 thì XGB thắng. Không artifact nào ghi tiêu chí dự định. In-sample XGB PR-AUC chỉ 0,327 vs OOF 0,271 — model **không overfit**; gap nhỏ gợi ý regularisation nặng đang bóp cả signal lẫn noise. **Chưa từng chạy hyperparameter search nào** để kiểm tra giả thuyết underfit.
**Early stopping chỉ dùng 1 inner fold duy nhất** (`stopping_folds = […][:1]`, `train.py:1014-1017`): `best_n_estimators` là median của 1 giá trị (48 cây ở production; 26/17/78/61/48 qua các năm WF ở run 121157Z — **không** fold nào chạm floor 15 ở run này, như chuyên gia (c) từng claim sai; **nhưng** ở run pub 091019Z có 3/5 fold chạm đúng floor `XGB_MIN_ESTIMATORS = 15` — best_n = 15/21/15/15/48 — nên early stopping bị floor chặn là một quan sát thật ở run đó, không phải ở run được serve). Platt/threshold/tier cutoffs thì dùng mọi fold sau — chỉ stopping là single-fold.
**Serving = snapshot precomputed, không live inference:** `src/finintel/serving/` không import model bundle; API đọc Parquet snapshot đã pin. Bảng live `ml_scores_and_explanations` (38.306 rows) gồm `OUT_OF_SAMPLE_WALK_FORWARD` 9.152 / `OUT_OF_SAMPLE_LIVE` 3.925 / `IN_SAMPLE_TRAIN` 4.962 / `SCREENING_INDICATOR` 20.267 — scores lịch sử được build bằng per-year walk-forward models (đúng), không phải final model. Hai đường retrain phân kỳ (`tables.py` walk-forward vs `incremental.py` final-model scoring) là 2 nhánh theo config flag trong cùng mode retrain, **không có guard** ngăn đường final-model ghi đè lịch sử walk-forward; schema có `model_version` nhưng **không có `run_id`**.
**Train-serve nhất quán** (cùng model object, features, preprocessor; 46 inputs khớp booster) — trừ 2 rủi ro: (i) private-credit path null toàn bộ market/peer features → scores không so sánh được với pipeline chính, và fallback khi không có bundle là Altman heuristic **không calibrated**; (ii) TT99 gate null PD/tier cho rows TT99 chưa READY_FOR_GA (fail-closed đúng, nhưng là asymmetry khi serve).
**Reproducibility — KHÔNG tái lập được từ HEAD:** cả 7 run (22–26/11) đều ra đời trước commit `113cca7` (01/12, viết lại calibration 447 dòng: xóa fallback stratified/grouped, inner blocks 4→24, xóa đường calibration 3-way) và `be93af1` (01/12, 69 dòng, nới lỏng acceptance inner fold). `MODEL_VERSION` không bump — vẫn `xgboost-layer4b-v2` cho cả 2 hành vi khác nhau. Fold WF 2021 dùng `STRATIFIED_GROUP_OOF` (shuffled, non-temporal) mà HEAD cấm — published 2021 metrics không tái lập được bằng HEAD (raise `InsufficientModelData` hoặc skip lặng lẽ tùy call site). Không manifest nào ghi code commit hash. Artifacts bị git-ignored (0 file tracked dưới `data/universe_600_800/metadata`) — fresh clone không có metrics nào; tái lập cần đúng local data dir 4,1 GB + nguồn FHSC/Postgres; không có HF dataset pin. Seeds cố định (`random_state=42` khắp nơi), package versions được ghi per run — phần này tốt.

### 4.6 Lỗi code & vấn đề báo cáo đã chứng minh (bảng tổng hợp)

| # | Mức | Vấn đề | Vị trí | Tác động |
|---|---|---|---|---|
| B-01 | Cao | Metrics đã publish không tái lập từ HEAD (`113cca7`+`be93af1`); `MODEL_VERSION` không bump | `train.py` vs artifacts 22–26/11 | Mọi số headline mô tả code không còn tồn tại |
| B-02 | Cao | Fold WF 2021 dùng fallback non-temporal đã bị xóa | `eval_summary` 2021 `oof_strategy` | 5-year walk-forward đã publish không tái lập được |
| B-03 | TB | **Pooled bootstrap F2 = 0.0** cho XGB trong mọi run + model card — bug threshold | `train.py:1543` (default 0.5), call sites `:1848-1855`, `:1863-1870` | Giá trị sai được publish trong model card, cạnh các giá trị đúng; F2 còn bị loại khỏi CI keys nên không có CI nào lộ lỗi |
| B-04 | Cao | **Bug regex classifier**: removal → onset (65/338 FE); **ticker gap** drop cả entry thật | `regulatory_events_collector.py:167-171, 223-226` | ~1/3 onset có vấn đề; xem §4.1 |
| B-05 | TB | Piotroski all-or-nothing null (`ignore_nulls=False`) | `classical_scores.py:161-165` | Null 30,0% scored rows; 10,5% rows có 8/9 signals vẫn null → impute median 5.0; feature 0 gain |
| B-06 | TB | Test features materialise tại `as_of`, không phải `test_start` — vi phạm docstring của chính module | `temporal_split.py:431-513` | Latent leak; hiện chưa khai thác được chỉ vì `revision_no=1` |
| B-07 | TB | Peer pool chứa filings cùng ngày, kể cả chính row đó (self-inclusion) | `temporal_split.py:82-233` | Không đáng kể với pool ~550; có thể đáng kể với nhóm nộp đầu quý (batch size không đo được từ artifacts) |
| B-08 | TB | Hai đường retrain phân kỳ, cùng schema, không `run_id`, không guard | `tables.py:806-935` vs `incremental.py:1080-1270` | Lịch sử WF có thể bị ghi đè lặng lẽ bằng in-sample scores |
| B-09 | TB | Không có model selection; Logit thắng XGB về PR-AUC | `train.py:2147-2152` (default `model_role="SCREENING_INDICATOR"` = XGBoost, không logic chọn theo metric) | Served model không phải winner theo metric chính của chính codebase |
| B-10 | TB | Không CI cho headline test 2025; không ghi tổng số issuers test | `evaluation_report.json`, `eval_summary_685.json` | Mọi claim headline dựa trên 46 positives mà không có uncertainty |
| B-11 | TB | Không global SHAP/importance lưu trữ; design docs bị xóa/chưa từng tồn tại; 9 module trích doc đã xóa | `src/finintel/ml/supervised/explain.py:359-374`, `docs/` | Không thể kiểm tra feature importance; design rationale không kiểm chứng được |
| B-12 | Thấp | Altman Platt slope kẹt ở floor 0,15; tier cutoffs OOF-quantile nên swing mạnh theo refit (R5 cutoff theo từng fold WF: 0,201 (2021) → 0,367 (final model, 121157Z)) | `train.py:94, 320-360` | Altman baseline gần như không informative sau calibration; ý nghĩa tier không ổn định qua các refit |
| B-13 | Thấp | Frontend gán nhãn PR-AUC là "Độ chính xác" | `ModelCardCharts.tsx:40` | Người dùng hiểu sai metric |
| B-14 | Thấp | Zero-interest firms gán `interest_coverage` = p95 train (153,71); đường XGB không clip sau scaling | `unsupervised.py:227-240` | Giá trị tùy ý; outliers vẫn tới được cây |

**Đã kiểm tra và sạch:** target column `distress_target` nhất quán; không swap train/test; preprocessor/scaler fit trên train-only; onset filtering loại already-distressed rows; seeds cố định; `scale_pos_weight`/`min_child_weight` tính per fold; common-sample evaluation drop 2 rows thiếu Altman một cách explicit.

---

## 5. Đối chiếu literature — những gì khoa học thực sự nói (đã hiệu chỉnh qua 2 vòng debate)

Bảng papers đầy đủ (15 papers + verification log: full text vs abstract vs secondary) nằm trong `specialist-e-literature.md`; mọi claim dưới đây đã được **đọc lại từ nguồn gốc** ở Debate Round 2, với hiệu chỉnh ghi rõ.

### 5.1 Altman và các model cổ điển — đừng lấy 95% làm chuẩn
- **Altman (1968):** 33 bankrupt + 33 matched, **95% total accuracy 1 năm trước là in-sample** (63/66; paper tự cảnh báo upward bias); 2 năm trước: **bankrupt-only 72% (23/32), total accuracy 83% (54/65)** — claim gốc trộn total với bankrupt-only (đã hiệu chỉnh). Đây là số trên mẫu cân bằng 50/50, 1 ngành, 1 thời kỳ — không so được với PR-AUC out-of-time trên panel prevalence 1–16%.
- **Altman et al. (2017):** Z″ generic accuracy **≈0,75** quốc tế; country-specific re-estimation + biến bổ sung → **>0,90** (đã xác minh verbatim từ abstract). Vietnam không trong mẫu 31 nước châu Âu + 3 nước ngoài châu Âu (Mỹ, Trung Quốc + 1 nước không nêu tên sau paywall). **Hệ quả:** Z″ nguyên bản chỉ ~75% ngoài Mỹ; muốn >90% phải hiệu chỉnh riêng cho Việt Nam. Z″ là baseline hợp lệ **chỉ khi so like-for-like** (cùng label, cùng horizon, cùng test out-of-time, dưới dạng ranking score — ROC/PR-AUC — chứ không phải so zone classification với F2 tại threshold đã tune).
- **Ohlson (1980)** (logit, 105/2.058): vượt trội về phương pháp nhưng mong manh out-of-sample (replication chỉ bắt ~48% bankrupt). **Zmijewski (1984)** (probit 3 biến, 99% in-sample): giá trị lasting là chứng minh choice-based sampling và complete-data filtering làm lệch xác suất — cảnh báo trực tiếp cho repo (oversampling/SMOTE hay lọc complete-case đều phải hiệu chỉnh trước khi tin xác suất).
- **Shumway (2001)** (hazard model): ~nửa số accounting ratios **không significant**; market variables (relative size, past excess return, idiosyncratic volatility) mạnh nhất; chỉ 300/39.745 firm-years (0,75%) phá sản (đã xác minh abstract + nguồn thứ cấp). Repo có cấu trúc hazard (firm-quarters, forward labels, walk-forward) nhưng **đã loại chính nội dung market** khỏi features — khoảng trống lớn nhất theo literature.
- **Campbell et al. (2008):** failure = bankruptcy + performance delisting + D rating; annual failure rate **0,0–3,7%** toàn mẫu 1963–2003 (đã hiệu chỉnh từ 0,4–3,7%; mốc 0,4% chỉ từ ~1980); 8 predictors, profitability/leverage scale theo **market value** của assets. Định nghĩa failure rộng này là analogue gần nhất với nhãn Mode B của repo.
- **Tran et al. (2023, PLOS ONE — Việt Nam):** Z″ valid ở VN **chỉ khi** interest coverage là distress proxy; chỉ **4 ratios** dự báo được (EBIT/TA, NI/TA, TL/TA, TE/TL) — đã xác minh verbatim. Cảnh báo: 23 features của repo chứa nhiều redundancy.

### 5.2 ML hiện đại — trần thực tế là bao nhiêu
- **Barboza et al. (2017):** ML hơn truyền thống **~10 điểm** trung bình; RF **87% test accuracy** vs logit 69% vs LDA 50% — đã xác minh verbatim; 87% là **accuracy** trên testing sample, không phải AUC. ML thắng, nhưng chỉ ~10 điểm và chỉ tới ~87% trên thiết kế test cân bằng-ish — đó là trần thực tế, không phải 99%.
- **Mai et al. (2019):** text (MD&A) + số liệu đạt AUC 1-năm **0,856** (random split) vs **0,817** numbers-only like-for-like (DL) — text cộng **+3,9 điểm** (đã hiệu chỉnh từ +4,8; số 0,808 là AUC numbers-only của *logistic regression*, không phải baseline like-for-like). Một modality dữ liệu mới đáng giá ~4 điểm AUC — repo chưa khai thác text.
- **Hosaka (2019):** CNN + 133 biến + augmentation đạt AUC ~0,92 — nhưng là thiết kế matched/augmented, ngược với thiết kế parsimonious của repo.
- **Pawala et al. (2026, Thai SMEs — paper quan trọng nhất cho audit này):** entity leakage từ ungrouped CV thổi phồng ROC-AUC **+0,085** và PR-AUC **+0,099** (đã xác minh verbatim abstract + Table 10: ROC 0,721→0,806, PR 0,152→0,251); thiết kế đã hiệu chỉnh: gradient boosting + temporal features, ROC-AUC 0,833 (grouped-CV) nhưng **out-of-time chỉ 0,73–0,78** (walk-forward XGB 0,752/0,759; test 2024: 0,759). Ratio volatility và YoY change là dimensions dẫn đầu. Đây là paper duy nhất **định lượng** leakage và hiệu ứng định nghĩa label trên cùng dữ liệu — và là emerging-market panel như Việt Nam.
- **Tran et al. (2022, Data — paper gần repo nhất thế giới):** HOSE+HNX+UPCoM 2010–2021, 3.277 obs, 436 distressed (13,3%); label ≈ Mode A của repo (negative equity, EBITDA<interest 2 năm liên tiếp, hoặc negative operating income 3 năm); RF ROC-AUC **0,9788**, XGB 0,9702 — đã xác minh full text. Nhưng: **SMOTE trước khi chia** (text: "we used SMOTE… Finally, the data were divided into training and validation sets, 70% and 30%") và phương pháp chia **không nêu** ("random" không có trong paper — đã hiệu chỉnh từ claim của (e)); label là **firm-level static** (phân loại gần-đồng-thời), không phải dự báo forward. 0,9788 là upper bound lạc quan cho một bài toán dễ hơn nhiều — **không phải mục tiêu**.
- **Le & Tam** (VN, train 2014–21 → test 2022–24, single forward holdout): RF ROC ~0,946 — out-of-time VN **đã tồn tại** (hiệu chỉnh gap của (e): gap thực là "không study VN nào kết hợp purged + embargoed walk-forward **với** firm-grouping", không phải "không có out-of-time"). **Vu et al. (2026):** out-of-time logit benchmarks cho VN. Cả hai đều không document purging/embargo/grouping.
- **Saito & Rehmsmeier (2015):** PR baseline = prevalence (y = P/(P+N)), ROC baseline cố định 0,5 — đã xác minh full text PMC.
- **López de Prado (2018, Ch. 7):** purged K-fold + embargo; K-fold chuẩn trên overlapping labels là optimistically biased. **Cerqua et al. (2024/25):** panel leakage làm phồng OOS performance.
- **Peduzzi (1996) / Riley (2019):** ≥10 events per predictor (logit) — với 23 features cần ~230 positives; repo có 543 train positives (160 issuers) cho XGBoost depth-3 thì đỡ hơn, nhưng **positives-per-feature** mới là số cần trích, không phải rows-per-feature.

### 5.3 Chẩn đoán xếp hạng theo literature (đã hiệu chỉnh)
1. **Rare events + base rate thấp** — mạnh nhất (Shumway; Campbell; Saito; ACM 2025: ROC-AUC 0,91 nhưng F1 0,24).
2. **Đánh giá trung thực vs số rò rỉ** — mạnh (Pawala; López de Prado; Cerqua; Tran 2022 là upper bound).
3. **Label noise / sai estimand** — mạnh (Zmijewski; Campbell; Pawala: static vs event label đổi PR-AUC 0,152→0,090 mà không đổi model; audit đã đo nhiễu onset ~34%).
4. **Thiếu thông tin: không market, không text, không lag/delta** — mạnh (Shumway; Chava & Jarrow: accounting adds little once market in; Mai +3,9 AUC từ text; Karas & Režňáková: indicators significant chỉ ở dạng change; distributed-lag study 2020: lag t−3..t−5 + macro thắng single-window).
5. **Concept drift** — trung bình–mạnh theo literature (Grice & Ingram; Altman 2017) nhưng **đã bị giết như giải thích cho test 2025 của repo** (PSI ~0,024; 2025 không phải năm tệ nhất).
6. **Mẫu positive nhỏ** — trung bình (Peduzzi/Riley; Tran 2022 tự flag small sample).
7. **Features yếu/redundant** — trung bình (Shumway: nửa ratios insignificant; Tran 2023: chỉ 4 ratios).
8. **Metric/threshold mismatch** — trung bình (Saito; Barboza) — repo đã dùng F2 + recall@K, đây là vấn đề *truyền thông* hơn là modelling.
9. **Chọn thuật toán** — yếu (Barboza: RF/XGB tốt nhất nhưng chỉ ~10 điểm hơn logit; Mai: text > algorithm). **Đổi thuật toán mà không có thông tin mới thường chỉ đổi ROC-AUC 0,01–0,03. Không dẫn đầu bằng hướng này.**
**Bottom line đã hiệu chỉnh:** literature dự đoán một model ratios-only, contemporaneous, đánh giá đúng chuẩn trên công ty niêm yết VN sẽ cho ROC-AUC khoảng **0,73–0,83 out-of-time** (Pawala 0,75–0,78; Mai numbers-only 0,808–0,817) với PR-AUC thấp hơn xa — và đó là **bình thường**, không phải defect. Band 0,80–0,88 của (e) đã bị **hạ cấp**: nó trộn accuracy với ROC-AUC và không mô tả honest out-of-time performance (Pawala grouped-CV 0,833 vs out-of-time 0,75–0,78). Pooled ROC 0,762 và yearly-mean 0,834 của repo (run 121157Z) nằm **trong** khoảng đó.

---

## 6. Killed claims — những gì audit từng nghi nhưng đã bác bỏ (ghi rõ để không ai đào lại)

| # | Claim đã chết | Ai giết, bằng gì |
|---|---|---|
| K1 | "Accuracy 0.88" là metric thật của model | (c)+(d)+debate numeric: không có accuracy metric trong code; "0.88" không xuất hiện trong docs/frontend (trừ CSS opacity); ứng viên duy nhất là in-sample train ROC-AUC 0,887 bị gán nhãn sai |
| K2 | Chia tập (split) là nguyên nhân chính gây accuracy thấp (suy đoán ban đầu của Clark) | (c)+(d)+debate: protocol purged walk-forward đúng chuẩn; threshold/calibration/scaling đều sạch; issuer overlap không thổi phồng (unseen slice ≈ all-OOS) |
| K3 | Drift / train stale ~15 tháng làm giảm performance test 2025 | Debate causal #2: PSI mean 0,024/max 0,081 (taxonomy) và xấp xỉ train-vs-test mean 0,024/max 0,059 (14 features) — không drift; 2025 là năm PR tốt thứ 2; TT99 không thể ảnh hưởng test TT200-only |
| K4 | Rò rỉ restatement qua `prepare_periods` (latest revision) | Debate code #3: `prepare_periods` lọc `as_of` TRƯỚC khi dedup, chọn latest *visible* revision — PIT-safe theo thiết kế; rủi ro còn lại chỉ ở tầng dữ liệu (FHSC ghi đè im lặng) |
| K5 | Issuer leakage thổi phồng metrics của repo | (c) L1b + Pawala: unseen-issuer slice ≈ all-OOS (run 121157Z: 2025 ROC 0,797 vs 0,807; PR 0,325 vs 0,315; pooled ROC 0,758 vs 0,762); Pawala +0,085 giải thích số của *paper khác*, không phải của repo |
| K6 | "XGBoost thắng Logit 4/5 năm" / "XGBoost vượt trội baseline" | Debate numeric: XGB thắng 1/5 (091019Z) / 2/5 (121157Z) năm về PR-AUC; Logit thắng pooled PR-AUC cả 2 run; CI chồng lấn — 2 model không khác biệt có ý nghĩa thống kê |
| K7 | `dcefb89` viết lại Mode B gây nhảy prevalence 2,55%→5,58% | Debate numeric + coordinator git: expanded positives 775→776 (flat); `dcefb89` có trước cả 2 đợt run; cú nhảy là data reload + exact-date backfill |
| K8 | "0.88" là accuracy của Altman / baseline naive EBIT<interest tồn tại / RiskDesk metrics áp dụng được cho repo này | (c) §6.4-6.5: Altman test ROC 0,508/PR 0,064; không có naive baseline trong repo; RiskDesk là repo khác (label/split/baseline khác) — chỉ dùng làm contrast, không phải bằng chứng |
| K9 | "Sector_z là chuẩn hóa ngành" / "26 features" / "24 features" | (b): 23 features đếm từ source; 26 = tập Merton ablation; sector-Z production là market-wide (PIT_REGIME_SYMMETRIC) |
| K10 | "Dữ liệu rò rỉ qua features" / "threshold tune trên test" / "scaling fit trên toàn bộ dữ liệu" | (b) §3 + (c) §3: kiểm từng feature/vector — đều sạch dưới Mode B; threshold/calibration/scaling đều trên OOF/train-only |
| K11 | "Merton ablation không có số liệu" (claim của (d)) | Debate numeric: số liệu TỒN TẠI trong `eval_summary` của 121157Z (`walk_forward_merton_ablation`); (d) sai khi nói chung chung |
| K12 | "TRADING_RESTRICTION chủ yếu là hành chính" (diễn giải của (a)) | Debate causal #2: chỉ 22/1.406 headline nhắc nộp trễ; không có tabulation trigger; nộp trễ bản thân là correlate của distress — claim hạ cấp thành suy luận chưa chứng minh |
| K13 | "ROA một mình gánh 49,5% — model là ROA-model" | Debate causal #2: số gain đúng nhưng ROA chỉ 16,5% splits, 27/48 cây; SHAP mâu thuẫn thứ tự dưới top 2; khối profitability (57,6%) mới là đơn vị đúng |
| K14 | "Missingness của net_debt_to_ebitda = tín hiệu EBITDA âm ⇒ distress" | Debate causal #2: chỉ 12,2% nulls là NON_POSITIVE_EBITDA; 61,5% là artefact công bố khấu hao (direct-method CF) |
| K15 | "Band ROC-AUC 0,80–0,88 là chuẩn cho label này" | Debate causal #2 + literature R2: band trộn accuracy với ROC-AUC; Pawala out-of-time 0,73–0,78 nằm dưới band; không paper nào đánh giá label regulatory-event ở VN |
| K16 | "Không có study VN nào dùng out-of-time evaluation" | Literature R2: Le & Tam (train 2014–21 → test 2022–24) và Vu et al. (2026) đã làm out-of-time; gap thực hẹp hơn: không study nào kết hợp purged + embargoed WF với firm-grouping |
| K17 | "(c) nói các fold WF chạm floor best_n_estimators=15" | Debate code #3: ở run được serve 121157Z, giá trị thực 26/17/78/61/48 — không fold nào chạm floor. **Giới hạn:** claim chỉ đúng cho 121157Z; ở run pub 091019Z có 3/5 fold chạm đúng floor 15 (best_n = 15/21/15/15/48) — early stopping bị floor chặn là quan sát thật ở run đó (Round 3) |
| K18 | "Publish_info trỏ toàn cục về 091019Z" / "snapshot live derives from 091019Z" | Debate numeric + R2C: field này self-referential per file; golden snapshot live chứa nội dung 121157Z — 2 pointer đồng ý ở 121157Z đối với snapshot live |
| K19 | "Delta features fail OOS ablation" (comment trong code) | Debate numeric: không số liệu ablation nào cho delta ở bất kỳ đâu — claim không kiểm chứng được (không phải đã bác bỏ hoàn toàn, mà là **không có bằng chứng**) |
| K20 | "Mai et al. text cộng +4,8 AUC" / "Altman 72% là total accuracy 2 năm" / "Campbell 0,4–3,7%" | Literature R2: +3,9 điểm like-for-like; 72% là bankrupt-only, total là 83%; Campbell là 0,0–3,7% toàn mẫu |

---

## 7. Kế hoạch khắc phục — theo thứ tự tác động kỳ vọng

Nguyên tắc: sửa nhãn trước, dữ liệu sau, features sau nữa, thuật toán cuối cùng. Mọi bước đều có acceptance criteria đo được; không bước nào được "làm cho số đẹp hơn bằng cách nới lỏng protocol".

### Phase 0 — Dọn dẹp báo cáo & tính toàn vẹn (1–2 ngày, không retrain; làm ngay)
| # | Việc | File chính xác | Acceptance criteria |
|---|---|---|---|
| 0.1 | Sửa bug pooled F2: truyền frozen threshold của từng model vào `cluster_bootstrap_metrics` ở cả 2 call sites; thêm `f2_score` vào CI metric keys | `src/finintel/ml/supervised/train.py:1543, 1848-1855, 1863-1870` | Pooled F2 XGB > 0 và khớp khoảng per-year F2 (0,23–0,53); CI xuất hiện cho F2 |
| 0.2 | Sửa label frontend: "PR-AUC (Độ chính xác nhóm hiếm)" → "PR-AUC (Precision–Recall; baseline = prevalence)" | `frontend/src/components/charts/ModelCardCharts.tsx:40` | Không còn từ "chính xác" gắn với PR-AUC trong UI |
| 0.3 | Rút lại claim "accuracy 0.88" trong mọi tài liệu/luận văn; thay bằng ROC-AUC kèm run id + in-sample/OOS | Luận văn, docs, methodology pages | Mọi con số performance đều có run id + split + prevalence đi kèm |
| 0.4 | Bump `MODEL_VERSION` (vd `xgboost-layer4b-v3`) sau `113cca7`+`be93af1`; đánh dấu 7 run Nov 22–26 là stale (không tái lập từ HEAD); ghi code commit hash vào mọi manifest từ nay | `src/finintel/ml/supervised/train.py:92`; run script manifest writer | Không còn 2 hành vi khác nhau chung 1 version string; manifest mới có `code_commit` |
| 0.5 | Thêm `run_id` vào `ML_SCORES_SCHEMA`; guard: retrain với `model_artifact_dir` không được ghi đè rows `OUT_OF_SAMPLE_WALK_FORWARD` mà không đổi `model_version` | `src/finintel/storage/schemas.py:183-216`; `src/finintel/transform/incremental.py:1697-1740` | Mỗi row scores truy được về run đã tạo nó; test: chạy retrain 2 mode liên tiếp, lịch sử WF không đổi |
| 0.6 | Ghi run id chuẩn cho mọi trích dẫn: **served = 121157Z** (headline: ROC 0,807 / PR 0,315 / F2 0,386; pooled PR 0,252 [0,200–0,321]) | Model card, methodology tab, luận văn | Không còn câu nào trích "the" headline mà thiếu run id |

### Phase 1 — Sửa nhãn (tác động lớn nhất; 1–2 tuần) — ƯU TIÊN SỐ 1
| # | Việc | File chính xác | Thí nghiệm & acceptance criteria |
|---|---|---|---|
| 1.1 | Sửa regex resolution TR: thêm `(?:bị\s+)?` sau `(?:diện\s+)?` ở cả 2 alternatives; thêm slot ticker `(?:\S+\s+)?` vào head của resolution patterns (TR + CONTROL + chuyển-sang); bỏ alternative trần `bị` trong entry regex hoặc giới hạn nó (vd yêu cầu "đưa vào/chuyển sang/duy trì" đứng trước) | `src/finintel/ingestion/regulatory_events_collector.py:155-230` | Unit test mới: 12 headline trong debate-round2-regex-frontend.md §1.3 (removal có/không "bị", có/không ticker; entry thật có ticker; "duy trì"; "gỡ bỏ") — tất cả phải phân loại đúng. **Không được sửa bằng cách hard-code ticker list.** |
| 1.2 | Rebuild ledger + rerun walk-forward 2021–2025 trên cùng code+dữ liệu còn lại, so sánh PR-AUC trước/sau | `scripts/run_ml_eval_685.py` (full pipeline) | Báo cáo Δ PR-AUC pooled + per-year + Δ số first entries (kỳ vọng: 338 → ~273 genuine; TR share ~40%); đây là thí nghiệm **quyết định** đo chi phí PR-AUC của bug. Chạy trên máy lớn (pipeline từng OOM trên VM 8 GB) |
| 1.3 | Validation hand-labeled cho classifier: mẫu n≈200 headlines, stratified theo type, 2 người label độc lập | Mới: script + file kết quả trong `data/universe_600_800/regulatory_ledger/` | Báo cáo precision/recall per event type; acceptance: precision FIRST_ENTRY ≥ 0,90 (hiện tại ~0,81 theo ước tính từ bug: 65/338 sai + 49–53 misdated) |
| 1.4 | Báo cáo performance per event type (CONTROL / TR / SUSPENSION / FORCED_DELISTING / AUDIT riêng) + label-agreement Mode A vs Mode B | `src/finintel/ml/supervised/train.py` (eval) + model card | Biết được model dự báo tốt loại event nào; nếu 1 loại chiếm đa số lỗi thì tách task |
| 1.5 | Quyết định label chính: giữ Mode B (sau khi sửa), hay Mode A, hay combined — dựa trên 1.2 + 1.4, không dựa trên cảm tính | Ghi quyết định + lý do vào model card | Quyết định được ghi lại với số liệu; không đổi label chính mà không có walk-forward comparison |

### Phase 2 — Khôi phục dữ liệu & giảm thiên lệch chọn mẫu (2–4 tuần)
| # | Việc | File chính xác | Acceptance criteria |
|---|---|---|---|
| 2.1 | Khôi phục BCTC quý từ CafeF cho 21 công ty annual-only có BCTC quý hợp nhất (median 17 quý; MEC/CMT/LTC dẫn đầu): scraper trang `raw_disclosures/cafef_bctc/*.html` + PDF-table extractor | Mới: `src/finintel/ingestion/cafef_bctc_scraper.py` (chưa tồn tại) | ≥21 issuers có thêm quarterly facts; đếm lại: 87 → ≤66 annual-only; đo lại Δ train positives + Δ test PR-AUC (kỳ vọng nhỏ nhưng đo được; nếu 0 thì ghi nhận) |
| 2.2 | Cho phép ANNUAL periods vào training/scoring (scope CONSOLIDATED) hoặc scoring annual-scope riêng cho 87 công ty — thay vì loại hoàn toàn | `scripts/run_ml_eval_685.py:948,1071` (`scored_period_types`), `temporal_split.py` | 79 distressed issuers annual-only xuất hiện trong train/test (dù chỉ annual); báo cáo metrics riêng cho nhóm này |
| 2.3 | Audit exact-filing backfill: vì sao 2018 chỉ giữ 29,7% và backfill Nov 22→26 thêm 125 rows 2018 (14 positive)? FHSC publication-date coverage hay UPCOM thiếu PDF links? | `src/finintel/ingestion/fhsc_oapi_adapter.py`, `data/universe_600_800/curated/` | Báo cáo nguyên nhân theo nhóm (exchange × năm); nếu là coverage FHSC thì ghi vào model-card limitation |
| 2.4 | Bound survivorship: đối chiếu 685 tickers với historical listing lists HOSE/HNX/UPCOM (nguồn ngoài repo) | Ngoài repo | Con số firms delisted/dropped trước 2026-11-19; nếu không lấy được thì ghi UNVERIFIABLE kèm nỗ lực đã làm |
| 2.5 | Lưu labeled train/test frames + phân phối features vào artifacts mỗi run (để tính PSI, per-label missingness, issuer overlap mà không cần rerun) | `scripts/run_ml_eval_685.py` (writer mới) | Run mới chứa `train_frame.parquet` + `test_frame.parquet` (hoặc ít nhất feature deciles per split); PSI train-vs-test 23 features tính được từ artifacts |

### Phase 3 — Features (sau Phase 1–2; mỗi thay đổi đều phải qua walk-forward ablation có số liệu)
| # | Việc | File chính xác | Thí nghiệm & acceptance criteria |
|---|---|---|---|
| 3.1 | Thêm **cash-flow / total debt** (Beaver #1 — hiện vắng mặt) + thử core 4-ratio VN (EBIT/TA, NI/TA, TL/TA, TE/TL — Tran 2023) làm benchmark parsimonious | `src/finintel/analytics/ratios.py`; `src/finintel/ml/supervised/train.py:77-85` | Walk-forward ablation: Δ pooled PR-AUC + CI; chỉ giữ nếu pooled PR-AUC tăng ngoài CI hoặc yearly-mean tăng |
| 3.2 | Chạy lại **delta/lag ablation đúng cách** (delta_roa_4q, delta_liabilities_to_assets_4q, delta_current_ratio_4q + lag1 ROA/leverage/IC): lần này **lưu số liệu** vào `eval_summary` như Merton arm | `scripts/run_ml_eval_685.py` (thêm arm như Merton `:2227-2251`) | Có số liệu per-year + pooled; quyết định giữ/drop dựa trên số liệu, không dựa trên comment |
| 3.3 | Thử biến thị trường kiểu Shumway (relative size, 12m excess return vs VN-Index, idiosyncratic volatility) — cẩn thận thin-trading/price limits ở VN | `src/finintel/ingestion/market_prices_collector.py` + features mới | Walk-forward ablation; báo cáo coverage giá theo ticker; chỉ giữ nếu pooled PR-AUC tăng ngoài CI |
| 3.4 | Sửa Piotroski: sum có điều kiện theo `piotroski_valid_components_count` (vd sum partial + thêm validity count làm feature) thay vì null toàn bộ | `src/finintel/ml/classical_scores.py:158-165` | Null rate Piotroski 30% → <5%; đo Δ gain của feature (hiện 0%) |
| 3.5 | Khôi phục sector-Z thật (sửa ICB coverage ≥80%) hoặc đổi tên features/labels thành "market-wide z-score" | `src/finintel/ml/supervised/temporal_split.py:33,61-79` | Hoặc ICB coverage đạt ngưỡng (ghi số liệu), hoặc tên/label không còn nói "ngành" |
| 3.6 | Cắt 4 dead features (không split lần nào) + thử cắt khối trùng lặp (giữ 1 trong ROA/ROIC/ROE) — ablation-gated | `train.py:77-85` | Δ pooled PR-AUC ≈ 0 (kỳ vọng) + model đơn giản hơn; nếu Δ âm ngoài CI thì giữ lại |
| 3.7 | Sửa `interest_coverage` p95 (153,71) thành cách xử lý có nguyên tắc (vd cap ở ngưỡng kinh tế 20–30, hoặc binary "no-interest" flag làm feature) | `src/finintel/ml/unsupervised.py:227-240` | Δ pooled PR-AUC báo cáo; không còn giá trị tùy ý 153,71 |

### Phase 4 — Protocol, model selection & calibration (song song Phase 3)
| # | Việc | File chính xác | Acceptance criteria |
|---|---|---|---|
| 4.1 | Early stopping dùng nhiều folds (vd median best-iteration qua ≥3 folds đầu có cả 2 classes) thay vì 1 fold | `train.py:1014-1017, 1071-1081` | `best_n_estimators` ổn định hơn qua các refit (đo std qua 3 refits liên tiếp); Δ pooled PR-AUC báo cáo |
| 4.2 | Ghi lại tiêu chí chọn model (đề xuất: pooled PR-AUC walk-forward chính, F2 + ROC-AUC phụ; khác biệt phải vượt CI mới đổi model) và áp dụng: Logit vs XGB — chọn theo tiêu chí, không theo thói quen | `train.py:806` + model card | Có decision rule bằng văn bản; model served là winner theo rule đó (hiện tại sẽ là Logit về PR-AUC hoặc "không khác biệt có ý nghĩa" → giữ XGB với lý do ghi rõ) |
| 4.3 | Thử LightGBM / HistGradientBoosting / RandomForest **dưới cùng protocol** (purged WF, cùng features, cùng threshold rule) | Mới: model constructors trong `train.py` | Chỉ 1 thí nghiệm so sánh công bằng; acceptance: pooled PR-AUC tăng >0,03 ngoài CI mới đổi model (kỳ vọng theo literature: +0,01–0,03 — có thể không đổi) |
| 4.4 | Calibration: báo cáo ECE + reliability curve cho Platt layer; thử isotonic (Pawala: ECE 0,081→0,022) | `train.py:143-280` + eval | ECE + reliability diagram trong model card; tier R1–R3 over-prediction 2× phải giảm hoặc được giải thích |
| 4.5 | Threshold stability: chọn F2 trên pooled OOF + báo cáo stability band qua các folds (không chỉ 1 số) | `train.py:647-670` | Band threshold per fold trong model card; nếu band rộng (>±0,03) thì ghi cảnh báo |
| 4.6 | Recalibrate Z″ trên dữ liệu VN (coefficients + cutoffs) và báo cáo Z″ dưới dạng ranking score — baseline công bằng nhất và rẻ nhất | `src/finintel/ml/classical_scores.py` + eval mới | Z″ recalibrated ROC/PR-AUC trên cùng test 2025; kỳ vọng theo Altman 2017 + Tran 2021: cải thiện lớn so với Z″ gốc (ROC 0,508) |
| 4.7 | Sửa test materialisation: test features tại `test_start`, không phải `as_of` (B-06) + loại self-inclusion cùng ngày khỏi peer pool | `temporal_split.py:431-513, 82-233` | Test features không còn hấp thụ filings sau `test_start`; Δ metrics báo cáo (kỳ vọng ~0 vì revision_no=1 — đây là sửa phòng ngừa) |
| 4.8 | Lưu CI cho headline test 2025 + tổng số issuers test vào artifacts; model card hiển thị CI | `train.py:1628-1888` (bootstrap) + `tables.py:445-580` | Headline test có CI; không còn trích point estimate trên 46 positives mà thiếu uncertainty |

### Phase 5 — Đánh giá & truyền thông (sau khi có model mới)
| # | Việc | Acceptance criteria |
|---|---|---|
| 5.1 | Báo cáo chuẩn mới: ROC-AUC + PR-AUC **kèm prevalence baseline** + recall@5%/10% + F2, per-year + pooled, kèm CI — không bao giờ trích "accuracy" | Mọi bảng metrics đều có prevalence + CI |
| 5.2 | Chạy lại toàn bộ walk-forward trên code HEAD sau khi sửa (Phase 0–4) và publish run mới với `MODEL_VERSION` mới + code hash; đánh dấu 7 run cũ là superseded | Run mới tái lập được từ HEAD (chạy lại cho ra cùng số trong sai số seed); 2021 fold hoặc raise rõ ràng hoặc dùng temporal folds (không còn STRATIFIED_GROUP_OOF) |
| 5.3 | So sánh protocol-matched với literature: replicate Pawala ablation (random split vs time split vs purged WF trên cùng model) để stakeholders *thấy* leakage premium thay vì tranh cãi | Bảng 3 protocol trên cùng dữ liệu; chênh lệch ROC/PR-AUC báo cáo |
| 5.4 | Viết lại methodology tab: nêu rõ label là gì (regulatory first-entry), prevalence, run id, limitations (87 UPCOM, exact-filing guard, TT99) | Người dùng đọc methodology hiểu đúng bài toán trong 2 phút |

### 7.7 What NOT to do (đã có bằng chứng là sai)
- **Không** dùng random split / SMOTE trước khi chia / oversampling để "cải thiện" số — đó là cách Tran 2022 đạt 0,9788 và là self-deception (Pawala: +0,085 ROC-AUC giả).
- **Không** tune threshold/hyperparameter trên test 2025 — test đã bị dùng 7 lần, cần giữ walk-forward 2021–2024 làm bằng chứng sạch.
- **Không** trích Tran 2022 (0,9788), Le & Tam (~0,946) hay Altman 95% làm mục tiêu — chúng là bài toán khác / protocol khác.
- **Không** đổi model sang LightGBM/CNN trước khi sửa nhãn — literature nói đổi thuật toán chỉ +0,01–0,03 ROC-AUC khi không có thông tin mới.
- **Không** trình bày pooled F2 = 0.0 hay "accuracy 0.88" thêm một lần nào nữa.
- **Không** drop purged walk-forward để số đẹp hơn; không dùng Mode A metrics làm performance model (label tự tham chiếu).
- **Không** force-push / rewrite history để xóa password hay artifacts cũ (bài học 01/12); không chạy lại pipeline trên VM 8 GB (OOM) — dùng máy lớn hơn hoặc chunked rebuild.

---

## 8. Câu hỏi mở (chưa có bằng chứng đủ để trả lời — cần run/thí nghiệm, không được đoán)

| # | Câu hỏi | Cần gì để trả lời |
|---|---|---|
| O1 | Sửa regex classifier xong thì PR-AUC đổi bao nhiêu? (ước tính: bug ảnh hưởng 19–34% onsets, nhưng Δ PR-AUC chưa đo được) | Phase 1.2: rebuild ledger + rerun WF |
| O2 | PSI train-vs-test chính xác trên 23 features (đặc biệt peer-Z + filing-behaviour features)? Xấp xỉ 14 raw features cho thấy không drift, nhưng 9 features chưa thấy được | Run trong debate-round2-open-questions.md §2.4 (thêm `compute_taxonomy_drift_psi` với train frame vs test frame); cần máy lớn |
| O3 | +37d sensitivity arm thực sự có tác dụng gì? (hiệu ứng đổi dấu giữa các run: XGB PR-AUC năm test 2025: −0,081 / +0,074 / −0,019; pooled: −0,024 / +0,015) | Re-run arm trên 1 code+data version cố định, giải thích vì sao flip |
| O4 | Bao nhiêu công ty đã delisted/dropped khỏi catalog trước 2026-11-19? | Historical listing lists HOSE/HNX/UPCOM (ngoài repo) |
| O5 | Per-label missingness: positive rows có thiếu features nhiều hơn negatives không? (H6/H7 của (a)) | Labeled frames được lưu (Phase 2.5) rồi tính |
| O6 | ICB membership có ổn định 2018–2026 không (để dùng PIT_ICB an toàn)? | Backdated ICB history (không có trong repo) |
| O7 | Tiêu chí chọn model "đúng" là gì — PR-AUC, ROC-AUC, F2 hay BSS? (Logit thắng cái này, XGB thắng cái kia) | Quyết định của Clark + advisor, ghi thành rule (Phase 4.2) |
| O8 | Label chính nên là gì dài hạn — Mode B (sau sửa), Mode A, hay combined accounting+regulatory? | Phase 1.5, dựa trên 1.2 + 1.4 |
| O9 | 2021 WF fold dưới HEAD code nên raise hay skip lặng lẽ? (2 call sites đang mâu thuẫn: `strict_years=True` vs `False`) | Quyết định thiết kế + document |
| O10 | Dữ liệu giá VN có đủ sạch cho biến thị trường Shumway không (thin trading, price limits)? | Phase 3.3 coverage analysis |
| O11 | Dang & Vu (2019, JAFEB) nói gì? (chỉ thấy trong bibliography người khác, chưa đọc abstract) | Đọc abstract/full text trước khi trích dẫn — **không trích cho tới lúc đó** |
| O12 | 7.575 rows quality-gate loại bỏ gồm những gì theo từng rule/issuer (đặc biệt "multiple period ends" collisions)? | Breakdown từ gate summary (chưa có trong artifacts) |

---

## 9. English summary

**Question:** why is the ML model's accuracy not high?
**Short answer:** the #1 cause is **label noise, not the algorithm**. An independently re-executed regex bug in the regulatory-headline classifier mislabels removal notices ("ra khỏi diện bị hạn chế giao dịch") as distress onsets: 65/338 first entries (19.2%) are pure removals, and 114–118/338 (34–35%) of first entries have onset problems. A second defect (ticker gap) drops genuine entries. No model learns well from a target with ~1/3 corrupted onsets. The #2 cause is arithmetic: at 3.7% test prevalence, PR-AUC 0.315 is ~8.5× the random baseline — high ROC-AUC (0.807) with modest precision is the normal outcome for rare events, not a modelling failure. #3: the repo's purged walk-forward evaluation is honest, so its numbers *must* look worse than leaky literature numbers (Tran et al. 2022 RF ROC-AUC 0.9788 comes from a static label + SMOTE-before-split + unstated split; entity leakage alone inflates ROC-AUC by +0.085 per Pawala et al. 2026). #4: selection bias — 87 annual-only UPCOM firms (79 distressed, 24.8% of all distressed issuers) are structurally invisible to the QUARTER-only pipeline, and the exact-filing guard discards ~half the labeled sample. #5: missing information — no market variables, no lags/deltas, no cash-flow/total-debt; the model is a profitability-block model (ROA 49.5% of split gain). The split protocol is **exonerated**: it is correct and leak-free (threshold/calibration/scaling all on OOF/train-only; unseen-issuer slice ≈ all-OOS); drift as an explanation for the 2025 test was **killed** (PSI ≈ 0.024, 2025 is the 2nd-best PR year). "XGBoost accuracy 0.88" **does not exist** in the repo — the only ~0.88 figures are ROC-AUCs, most plausibly the in-sample train ROC-AUC 0.887 mislabelled as accuracy. Logistic Regression beats XGBoost on pooled PR-AUC in both runs (0.262 vs 0.252 served run) with overlapping CIs — the algorithm is not the binding constraint. **Fix order:** labels first (fix regex, rebuild ledger, re-run walk-forward), then data recovery (CafeF quarterly reports for 21 firms), then features (cash-flow/debt, proper delta/lag ablation, Shumway market variables), then model selection with a documented criterion. **Do not** chase higher numbers by loosening the evaluation protocol.

---

## Phụ lục A — Hồ sơ bằng chứng (đọc thêm)

| File | Nội dung |
|---|---|
| `specialist-a-data-labeling.md` (+ `_period_coverage_lakehouse_dedup.csv`, `_feature_missingness_lakehouse_dedup.csv`) | Dữ liệu & nhãn: nguồn FHSC, universe 685, Mode A/B, class balance, missingness |
| `specialist-b-features.md` | Features: đếm 23, bảng feature đầy đủ, gain/SHAP, leakage từng feature, preprocessing |
| `specialist-c-splits-eval.md` | Splits/eval: split logic, leakage audit, threshold/calibration, metric cross-check, bug F2=0.0 |
| `specialist-d-algorithms-code.md` | Thuật toán/code: inventory model, selection audit, 14 bugs/suspicions, reproducibility |
| `specialist-e-literature.md` | Literature: 15-paper table, synthesis §1–6, diagnosis ranking, solutions |
| `debate-round1-numeric.md` | Hòa giải số: per-year tables 2 runs, pooled PR, Merton/delta ablation, dcefb89, F2 bug, "0.88" |
| `debate-round1-causal.md` | Tấn công nhân quả: ROA gain, 87 UPCOM, TR "hành chính", classifier noise, Pawala/Tran, drift KILLED |
| `debate-round1-code.md` | Xác minh code: 113cca7, Piotroski, test-at-as_of, peer self-inclusion, retrain paths, OOM assessment |
| `debate-round2-regex-frontend.md` | Xác minh độc lập bug regex (+ticker gap), frontend sweep, docs history |
| `debate-round2-literature.md` | Xác minh lại 10 claims literature (4 hiệu chỉnh: Mai +3,9; Altman 72% bankrupt-only; Campbell 0,0–3,7%; gap VN hẹp hơn) |
| `debate-round2-open-questions.md` | Git timeline a79bf73/0aeec37, PSI train-vs-test, +37d flip, served snapshot = 121157Z, CafeF recovery |
| `debate-round3-factcheck.md` | Round 3 fact-check toàn bộ draft: 17 lỗi (0 critical / 4 material / 13 minor) — tất cả đã sửa trong bản final này; 1 claim của Round 3 (E14, "không có `ingest.py`") bị coordinator bác bỏ bằng kiểm tra trực tiếp: `src/finintel/pipeline/ingest.py:1619` tồn tại |
| `coordinator-log.md` | Log điều phối toàn bộ quá trình |

## Phụ lục B — Các số headline theo run (để trích dẫn đúng)

**Served run `ml03b_685_eval_20261126T121157Z`** (`as_of` 2026-11-26): test 2025 n=1.234, 46 pos, 28 issuers, prev 3,73%. XGB ROC 0,8068 / PR 0,3153 / F2 0,3856 / Brier 0,0319 / BSS 0,1187; Logit ROC 0,7945 / PR 0,3550 / F2 0,349; Altman ROC 0,5079 / PR 0,0640 / F2 0,150 / BSS −0,020. Train 9.748/543 (5,57%). Pooled WF: XGB PR 0,2523 [0,2004–0,3213] / ROC 0,7619; Logit PR 0,2625 [0,2044–0,3265] / ROC 0,7288. Per-year XGB PR: 0,2349 / 0,3953 / 0,3414 / 0,2791 / 0,3153. Thresholds: XGB 0,0871 / Logit 0,0894 / Altman 0,0905; Platt 1,4160/0,3359; R5 0,3676; 48 trees; spw 2,5428.
**Pub run `ml03b_685_eval_20261126T091019Z`** (`as_of` 2026-11-25): test 2025 n=1.234, 46 pos. XGB ROC 0,8143 / PR 0,3249 / F2 0,3924 / Brier 0,0318 / BSS 0,1236; Logit PR 0,3493; Altman PR 0,0640. Train 9.749/544 (5,58%). Pooled WF: XGB PR 0,2294 [0,1856–0,2848]; Logit PR 0,2636 [0,2042–0,3291]. Per-year XGB PR: 0,2330 / 0,3809 / 0,2892 / 0,2029 / 0,3249. Threshold XGB 0,0907; Platt 1,4098/0,3208; R5 0,3493.
**Nov 22 runs** (`180217Z`/`234743Z`): train 8.115/207 (2,55%); test 1.197/35; XGB test PR 0,1448 / ROC 0,7124; in-sample train ROC 0,8866. **Không so sánh được với Nov 26** (data reload + backfill + code `0aeec37` xen giữa).

## Phụ lục C — Ghi chú về độ tin cậy của audit này
- Mọi claim "đã chứng minh" đều có ít nhất 2 agent độc lập xác minh từ primary source (code/artifact), hoặc 1 agent + coordinator tự kiểm tra (git, frontend label, docs).
- Giới hạn: (i) không retrain model nào trong audit (pipeline OOM trên VM 8 GB; (a) đã thử 2 lần) — mọi Δ PR-AUC "kỳ vọng" trong §7 là dự đoán từ literature, không phải kết quả chạy; (ii) bảng cân bằng §4.1 của (a) là pipeline-published, cross-checked ~10–20%, chưa tái lập độc lập hoàn toàn; (iii) một số paper chỉ đọc abstract/secondary (ghi rõ trong `specialist-e-literature.md` §6 và `debate-round2-literature.md` paywall notes); (iv) Dang & Vu (2019) chưa xác minh — không trích.
- **Round 3:** bản draft đã qua fact-check cuối (Round 3) — tìm 17 lỗi, 0 critical, 4 material, 13 minor, tất cả đã sửa trong bản final này (lỗi hệ thống: số của run pub 091019Z trình bày như số của run được serve 121157Z). Round 3 không thể re-execute các phép recompute từ parquet (exec bị chặn trong phiên đó) — các số đếm regex (65/338, 114–118), booster gain (ROA 49,5%), breakdown null net_debt, 87 UPCOM, và các grep toàn repo dựa trên 2 lần re-derive độc lập trước đó (debate Round 1 + Round 2); cơ chế bug đã verify bằng đọc code. (v) Provenance: số 2.305.926 rows là row count của file `financial_facts.parquet` đã lưu; `facts_raw_rows` trong manifest (2.328.510 / 2.379.058) khác — các pipeline stage chưa đối chiếu đầy đủ; các tỷ lệ tính trên parquet (§4.2) vẫn đứng.
- Không có số liệu mock/fake nào trong báo cáo này. Số nào không xác minh được từ repo đều ghi "không xác minh được" hoặc "OPEN" kèm run cần thiết để trả lời.
