# Plan 02: Regulatory Headline Classifier Overhaul & Mode B Label Purification (`ml-label-engine`)

> **For agentic workers:** REQUIRED SUB-SKILL: Execute task-by-task via [`02_ORCHESTRATION_LOOP_PROTOCOL.md`](../02_ORCHESTRATION_LOOP_PROTOCOL.md) (Superpowers `subagent-driven-development` + strict `test-driven-development` + Review Debate + Coordinator Deep Re-Review). **Phụ thuộc:** Hoàn tất toàn bộ `PLAN_01` (`T0.1`–`T0.6`).

**Goal:** Xóa bỏ toàn bộ 7 nhóm lỗi phân loại tiêu đề pháp lý tiếng Việt đang làm hỏng `32,8%` positive tập train (`178/543`), `43,5%` positive WF 2021, và làm rò rỉ `9/46` (`19,6%`) ca already-distressed vào Test 2025; tách rõ trạng thái `CONTINUATION` (`duy trì`/`giữ nguyên`) khỏi `FIRST_ENTRY` onset; kiểm chứng định lượng trên toàn bộ `786.587` raw headlines thật và mẫu hand-labeled `n >= 200`; chạy thí nghiệm Walk-Forward trước/sau để đo $\Delta\text{PR-AUC}$ thực.

**Architecture:** Thiết kế lại bộ phân loại thành pipeline xác định gồm 4 tầng rõ ràng, dễ đọc, dễ bảo trì: (1) **Exclusion Gate** (loại án cá nhân lãnh đạo, kế hoạch khắc phục, cảnh báo, khôi phục giao dịch toàn thời gian dưới diện kiểm soát), (2) **Resolution Gate** (bắt trọn gỡ bỏ/chuyển xuống cảnh báo của TR, CONTROL, SUSPENSION với `(?:bị\s+)?`, `gỡ/dỡ bỏ`, `tạm ngừng`, và cụm danh từ linh hoạt nhiều từ cho tên/mã cổ phiếu), (3) **Action-Type Extraction** (phân biệt `ENTRY` mới vs `CONTINUATION` `duy trì`/`giữ nguyên`/`tiếp tục`, khôi phục `155` thông báo UPCoM `Thông báo [về việc] hạn chế giao dịch`, `129` `diện bị kiểm soát`, `35` `sang điện kiểm soát`), và (4) **Stateful Interval Builder** ghi nhận `event_stage ∈ {"FIRST_ENTRY", "ESCALATION", "CONTINUATION"}` để `CONTINUATION` mồ côi đánh dấu `already_distressed_at_t = True` (left-censored) nhưng **không** tạo nhãn onset `y = 1`.

**Tech Stack:** Python 3.11 (`.venv\Scripts\python.exe`), `re`, Polars, Pytest, dữ liệu gốc bất biến tại `data/universe_600_800/raw_regulatory/`.

**Spec:** [`improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md`](../01_SPEC_ML_IMPROVEMENT_V1.md)  
**Knowledge Base:** [`improve_ML_docs/03_KNOWLEDGE_BASE_AND_REFERENCES.md`](../03_KNOWLEDGE_BASE_AND_REFERENCES.md)

## Global Constraints
- **KHÔNG BAO GIỜ** sửa bất kỳ file nào trong `data/universe_600_800/raw_regulatory/` (dữ liệu nguồn bất biến).
- **KHÔNG BAO GIỜ** hard-code danh sách ticker (`ACS`, `KSQ`, `DDG`, `PBC`...) vào regex/classifier — mọi quy tắc phải khái quát theo cấu trúc ngữ pháp thông báo sàn HOSE/HNX/UPCoM.
- **Tách rạch ròi `CONTINUATION` khỏi `FIRST_ENTRY`:** Một thông báo `duy trì`/`giữ nguyên`/`tiếp tục` **không có** tiền sử mở trước đó là `event_stage = "CONTINUATION"` (kích hoạt `already_distressed_at_t = True` từ `event_date` đến `resolution_date`, nhưng **KHÔNG** tạo `y = 1`).
- **Composite headline precedence:** Nếu cùng 1 tiêu đề vừa nêu *duy trì* diện cũ vừa công bố *đưa vào/chuyển sang* diện nặng hơn (ví dụ `CVN 2024`, `DDG 2025`, `ECI 2025`, `SPI 2024`, `VHL 2025`), đó là `EVENT` (tạo `FIRST_ENTRY` hoặc `ESCALATION`), **KHÔNG** bị coi là `CONTINUATION` thuần hay `RESOLUTION` (trừ trường hợp gỡ cảnh báo kèm đưa vào hạn chế giao dịch: `EVENT` thắng `RESOLUTION` của `WARNING`!).
- **Dọn sạch dead code:** Xóa nhánh alt 1 không dấu `giao\s+dich` ở `regulatory_events_collector.py:168`.

## Review Focus
1. **Multi-token subject phrase (`T1.1`):** Dùng mẫu linh hoạt `(?:(?:cổ\s+phiếu|chứng\s+khoán)(?:\s+của)?(?:\s+[^,.;:()]{1,60})?\s+)?` có giới hạn độ dài & dấu câu (chống catastrophic backtracking ReDoS!), thay vì `(?:\S+\s+)?` vốn vỡ trên tên công ty nhiều từ.
2. **Composite headline (`ra khỏi diện cảnh báo` + `đưa vào diện bị hạn chế giao dịch`) (`T1.1`):** Ví dụ `ECI 2025-10-28` vừa thoát cảnh báo vừa bị đưa vào hạn chế giao dịch — Resolution của `WARNING` (vốn không thuộc Port 1) không được che khuất `EVENT:TRADING_RESTRICTION`.
3. **Personal executive insider-trading suspension (`PBC 2026-08-20`) (`T1.1`):** Tiêu đề `"Tổng giám đốc ... bị phạt và đình chỉ giao dịch chứng khoán do không báo cáo..."` phải trả về `None` (không phải `SUSPENSION` doanh nghiệp), trong khi `"đình chỉ giao dịch cổ phiếu ..."` của sàn vẫn là `EVENT:SUSPENSION`.
4. **Orphan `CONTINUATION` vs Prior Open State (`T1.2`):** Khi có 1 thông báo `duy trì` mà trước đó **đã có** `FIRST_ENTRY` đang mở → gán `ESCALATION` (hoặc giữ nguyên chuỗi đang mở); khi **chưa có** state mở → gán `CONTINUATION` (left-censored active state, `already_distressed_at_t = True`, KHÔNG tạo `y = 1`).
5. **Backward compatibility của `target.py` & `schemas.py` (`T1.2`):** Cả `REGULATORY_EVENT_STAGES` (`schemas.py:461`) và `_ALLOWED_REGULATORY_EVENT_STAGES` (`target.py:60`) phải đồng bộ thêm `"CONTINUATION"`; các bảng ledger cũ chỉ có `FIRST_ENTRY`/`ESCALATION` vẫn hoạt động bình thường.

---

### Task T1.1: Viết lại toàn diện `classify_regulatory_headline` vá đủ 7 nhóm lỗi (TDD trên headline thật)

**Files:**
- Modify: `src/finintel/ingestion/regulatory_events_collector.py:125-287, 804-906`
- Test: `tests/unit/test_regulatory_events_collector.py`

**Interfaces:**
- Consumes: `RawHeadlineCandidate`, `_normalize_text`, `_extract_effective_date`, `extract_exchange_from_text`.
- Produces:
  - `ClassifiedHeadline`: giữ các field hiện có và thêm `is_continuation: bool = False` (default `False` để tương thích ngược với caller/test cũ!).
  - `classify_regulatory_headline(headline: str, *, event_date: date, body_text: str = "") -> ClassifiedHeadline | None`.

- [ ] **Step 1 (RED): Viết bộ unit test dựa trên headline THẬT trích từ kho `raw_regulatory/` (tối thiểu 28 case phủ đủ 7 nhóm lỗi)**

Thêm vào `tests/unit/test_regulatory_events_collector.py` các test hàm tách biệt rõ ràng (mỗi hàm kiểm 1 hành vi, zero mocks):
1. `test_tr_resolution_with_bi_and_ticker_and_no_ticker_not_misclassified_as_event`:
   - `"đưa cổ phiếu ra khỏi diện bị hạn chế giao dịch"` → `kind="RESOLUTION", event_type="TRADING_RESTRICTION"`
   - `"đưa cổ phiếu ACS ra khỏi diện bị hạn chế giao dịch"` → `kind="RESOLUTION", event_type="TRADING_RESTRICTION"`
   - `"đưa cổ phiếu ACS ra khỏi diện hạn chế giao dịch"` → `kind="RESOLUTION", event_type="TRADING_RESTRICTION"`
   - `"đưa ra khỏi diện bị hạn chế giao dịch"` (`DGT`/`OCH`) → `kind="RESOLUTION", event_type="TRADING_RESTRICTION"`
   - `"Ra khỏi diện bị hạn chế giao dịch"` (`SCC`) → `kind="RESOLUTION", event_type="TRADING_RESTRICTION"`
   - `"dỡ bỏ diện hạn chế giao dịch đối với cổ phiếu ACM"` (giọng Bắc `dỡ bỏ`) → `kind="RESOLUTION", event_type="TRADING_RESTRICTION"`
   - `"ra khỏi hiện bị hạn chế giao dịch"` (typo `hiện` như `SAC` — hoặc rõ ràng ghi nhận quy tắc xử lý trong spec) → kiểm tra chính xác hành vi mong muốn!
2. `test_control_and_suspension_resolutions_handle_bi_ticker_and_tam_ngung`:
   - `"đưa cổ phiếu ACS ra khỏi diện kiểm soát"` → `RESOLUTION / CONTROL`
   - `"đưa cổ phiếu FID ra khỏi diện bị kiểm soát"` → `RESOLUTION / CONTROL`
   - `"chuyển cổ phiếu ACS từ diện kiểm soát sang diện cảnh báo"` → `RESOLUTION / CONTROL`
   - `"HNM: Đưa cổ phiếu ra khỏi diện tạm ngừng giao dịch chuyển sang diện bị cảnh báo"` → `RESOLUTION / SUSPENSION`
   - `"dỡ bỏ kiểm soát đối với cổ phiếu CT6"` → `RESOLUTION / CONTROL`
3. `test_silent_drop_recovery_upcom_tr_and_dien_bi_kiem_soat_and_dien_typo`:
   - `"ACS: Thông báo về việc hạn chế giao dịch"` (UPCoM 2018–2022) → `EVENT / TRADING_RESTRICTION, is_continuation=False`
   - `"ABC: Thông báo hạn chế giao dịch cổ phiếu"` → `EVENT / TRADING_RESTRICTION, is_continuation=False`
   - `"AAV: Quyết định đưa cổ phiếu vào diện bị kiểm soát"` (`diện bị kiểm soát`) → `EVENT / CONTROL, is_continuation=False`
   - `"KSQ: Đưa cổ phiếu KSQ vào diện bị kiểm soát"` (ticker + `bị`) → `EVENT / CONTROL, is_continuation=False`
   - `"AAT: Chuyển cổ phiếu từ diện cảnh báo sang điện kiểm soát"` (typo `điện`) → `EVENT / CONTROL, is_continuation=False`
   - `"AGM: Chuyển cổ phiếu sang kiểm soát từ ngày 10/05/2023"` (thiếu từ `diện`) → `EVENT / CONTROL, is_continuation=False`
   - `"XPH: Quyết định về việc đưa cổ phiếu XPH vào diện hạn chế giao dịch"` (ticker gap entry) → `EVENT / TRADING_RESTRICTION, is_continuation=False`
4. `test_continuation_duy_tri_separated_from_composite_new_entry`:
   - `"ABC: Thông báo duy trì diện hạn chế giao dịch"` → `EVENT / TRADING_RESTRICTION, is_continuation=True`
   - `"CIG: Giữ nguyên diện kiểm soát đối với cổ phiếu CIG"` → `EVENT / CONTROL, is_continuation=True`
   - `"Tiếp tục duy trì diện bị hạn chế giao dịch"` → `EVENT / TRADING_RESTRICTION, is_continuation=True`
   - Composite genuine entry: `"ECI: Đưa ra khỏi diện bị cảnh báo và Quyết định đưa vào diện bị hạn chế giao dịch"` → `EVENT / TRADING_RESTRICTION, is_continuation=False`
   - Composite genuine entry: `"CVN: Quyết định chuyển cổ phiếu từ diện kiểm soát sang diện hạn chế giao dịch và duy trì diện cảnh báo"` → `EVENT / TRADING_RESTRICTION, is_continuation=False`
5. `test_exclusions_block_ceo_personal_ban_remediation_plan_and_fulltime_restore`:
   - `"Tổng giám đốc Pharbaco (PBC) bị phạt và đình chỉ giao dịch chứng khoán do không báo cáo dự kiến giao dịch"` → `None`
   - `"SDG: Kế hoạch khắc phục tình trạng chứng khoán bị kiểm soát"` → `None`
   - `"DLG: Cổ phiếu được giao dịch toàn thời gian trở lại dưới dạng chứng khoán bị kiểm soát"` → `None` (hoặc `is_continuation=True` — **CHỌN DỨT KHOÁT**: vì cổ phiếu vẫn *đang* bị kiểm soát, đánh dấu `EVENT / CONTROL, is_continuation=True` để giữ active state mà KHÔNG tạo `FIRST_ENTRY`, tuyệt đối không tạo onset giả!)

- [ ] **Step 2 (Verify RED)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_regulatory_events_collector.py -k "tr_resolution_with_bi or control_and_suspension_resolutions or silent_drop_recovery or continuation_duy_tri or exclusions_block_ceo" -v`  
Expected: **FAIL** toàn bộ 5 test mới đúng với các bug đã chứng minh.

- [ ] **Step 3 (GREEN): Thiết kế regex sạch, tách hằng số rõ ràng tại `regulatory_events_collector.py`**

  - Định nghĩa 1 building-block tái sử dụng gọn sạch:
    `_SUBJECT_OPT = r"(?:(?:cổ\s+phiếu|chứng\s+khoán)(?:\s+của)?(?:\s+[^,.;:()]{1,60})?\s+)?"`
  - Thêm vào `_EXCLUDE_PATTERNS`:
    - Án phạt cá nhân lãnh đạo / cổ đông nội bộ: `r"(?:tổng\s+giám\s+đốc|giám\s+đốc|chủ\s+tịch|thành\s+viên\s+hđqt|cổ\s+đông\s+lớn|người\s+nội\s+bộ|cá\s+nhân).*?(?:bị\s+phạt|đình\s+chỉ\s+giao\s+dịch)"`
    - Kế hoạch / lộ trình / báo cáo / giải trình khắc phục: `r"(?:kế\s+hoạch|lộ\s+trình|báo\s+cáo|giải\s+trình|biện\s+pháp)\s+khắc\s+phục"`
  - Cập nhật `_RESOLUTION_PATTERNS`:
    - `CONTROL`: hỗ trợ `(?:đưa\s+_SUBJECT_OPT ra\s+khỏi|thoát\s+(?:khỏi\s+)?|(?:gỡ|dỡ)(?:\s+bỏ)?)\s*(?:diện\s+)?(?:bị\s+)?kiểm\s+soát`, và chuyển sang cảnh báo với `_SUBJECT_OPT` + `(?:diện|điện)`.
    - `TRADING_RESTRICTION`: xóa dead code `giao\s+dich`, hỗ trợ `(?:đưa\s+_SUBJECT_OPT ra\s+khỏi|thoát\s+(?:khỏi\s+)?|(?:gỡ|dỡ)(?:\s+bỏ)?)\s*(?:(?:diện|hiện)\s+)?(?:bị\s+)?hạn\s+chế\s+giao\s+dịch` (và `ra\s+khỏi\s+(?:diện|hiện)\s+(?:bị\s+)?hạn\s+chế\s+giao\s+dịch` không cần `đưa`).
    - `SUSPENSION`: thêm `ra\s+khỏi\s+(?:diện\s+)?(?:bị\s+)?(?:đình\s+chỉ|tạm\s+ngừng)\s+giao\s+dịch` và `(?:gỡ|dỡ)(?:\s+bỏ)?\s*(?:diện\s+)?(?:đình\s+chỉ|tạm\s+ngừng)\s+giao\s+dịch` (với negative lookahead giữ nguyên khi vẫn còn kiểm soát/hạn chế giao dịch).
  - Tách rõ entry pattern và continuation pattern cho cả `TRADING_RESTRICTION` và `CONTROL`:
    - Bỏ nhánh `|bị` đứng trần khỏi `_TRADING_RESTRICTION_RE`! Thay bằng động từ hành động rõ ràng: `đưa _SUBJECT_OPT vào`, `chuyển _SUBJECT_OPT (?:từ ...)? sang`, `thông\s+báo(?:\s+về\s+việc)?\s+hạn\s+chế\s+giao\s+dịch` (bắt `155` UPCoM!), `cổ\s+phiếu\s+[^,.;:()]{1,40}\s+bị\s+(?:đưa\s+vào\s+)?(?:diện\s+)?hạn\s+chế\s+giao\s+dịch`, `hạn\s+chế\s+giao\s+dịch\s+(?:từ|kể\s+từ)`.
    - Trong `_CONTROL_RE`: thêm `(?:bị\s+)?` sau `(?:diện|điện)\s+` (bắt `129` `diện bị kiểm soát` + `35` `sang điện kiểm soát`!), thêm `_SUBJECT_OPT`, và cho phép `chuyển ... sang (?:(?:diện|điện)\s+)?(?:bị\s+)?kiểm\s+soát` (bắt `AGM`/`SRA`).
    - `_CONTINUATION_RE`: khớp `(?:tiếp\s+tục\s+)?(?:duy\s+trì|giữ\s+nguyên)|giao\s+dịch\s+toàn\s+thời\s+gian\s+trở\s+lại\s+dưới\s+dạng\s+chứng\s+khoán\s+bị\s+kiểm\s+soát`. Một headline chỉ được gán `is_continuation=True` khi khớp continuation pattern và **KHÔNG** khớp new-entry action verb (`đưa ... vào`, `chuyển ... sang` diện nặng hơn).

- [ ] **Step 4 (Verify GREEN)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_regulatory_events_collector.py -v`  
Expected: **PASS 100%** (toàn bộ test cũ + 5 nhóm test mới).

- [ ] **Step 5 (Commit)**

```powershell
git add src/finintel/ingestion/regulatory_events_collector.py tests/unit/test_regulatory_events_collector.py
git commit -m "fix(labels): overhaul Vietnamese regulatory headline classifier for removals, silent drops, and continuations"
```

---

### Task T1.2: Hỗ trợ `event_stage = "CONTINUATION"` trong Schema, Ledger Builder & Mode B Target

**Files:**
- Modify: `src/finintel/storage/schemas.py:461`
- Modify: `src/finintel/ingestion/regulatory_events_collector.py:1066-1135`
- Modify: `src/finintel/ml/supervised/target.py:60, 311-335`
- Test: `tests/unit/test_regulatory_events_collector.py`, `tests/unit/test_layer4_ml_supervised.py`

**Interfaces:**
- Consumes: `ClassifiedHeadline.is_continuation` từ `T1.1`.
- Produces:
  - `REGULATORY_EVENT_STAGES = frozenset({"FIRST_ENTRY", "ESCALATION", "CONTINUATION"})` (`schemas.py:461`).
  - `_ALLOWED_REGULATORY_EVENT_STAGES = frozenset({"FIRST_ENTRY", "ESCALATION", "CONTINUATION"})` (`target.py:60`).
  - Trong `build_regulatory_events_table`: nếu `not _has_active_distress(...)`: gán `"CONTINUATION"` khi `cls.is_continuation` là `True`, ngược lại gán `"FIRST_ENTRY"`; nếu đã có active distress → gán `"ESCALATION"`.
  - Trong `target.py:312-330`: `_is_future_first_entry` CHỈ kích hoạt với `event_stage == "FIRST_ENTRY"` (không kích hoạt với `"CONTINUATION"`), còn `_is_active_reg_state` (`already_distressed_at_t`) kích hoạt cho **mọi** stage (`FIRST_ENTRY | ESCALATION | CONTINUATION`) từ `event_date` đến `resolution_date`.

- [ ] **Step 1 (RED): Viết 2 failing tests**
  1. `test_orphan_duy_tri_becomes_continuation_and_does_not_create_first_entry` (`test_regulatory_events_collector.py`): Feed 1 ứng viên duy nhất `"ABC: Duy trì diện hạn chế giao dịch"` vào `build_regulatory_events_table` → assert `event_stage == "CONTINUATION"` (không phải `"FIRST_ENTRY"`); sau đó nếu có `RESOLUTION` sau đó → `resolution_date` đóng đúng interval của dòng `CONTINUATION` này.
  2. `test_mode_b_continuation_marks_already_distressed_without_creating_positive_onset` (`test_layer4_ml_supervised.py`): Chạy `build_distress_targets(..., mode="REGULATORY_DISTRESS")` với 1 dòng `CONTINUATION` ngày `2022-05-01` (`resolution_date=None`):
     - Quý trước `2022-05-01` (trong vòng 365 ngày): `distress_target == 0` (KHÔNG tạo `y = 1` onset giả!) và `already_distressed_at_t == False`.
     - Quý sau `2022-05-01`: `already_distressed_at_t == True` (bị loại đúng khỏi tập onset!).

- [ ] **Step 2 (Verify RED)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_regulatory_events_collector.py tests/unit/test_layer4_ml_supervised.py -k "orphan_duy_tri or mode_b_continuation" -v`  
Expected: **FAIL** (`ContractViolationError` hoặc `event_stage == "FIRST_ENTRY"`).

- [ ] **Step 3 (GREEN): Cập nhật đồng bộ 3 file**
  - `schemas.py:461`: thêm `"CONTINUATION"` vào `REGULATORY_EVENT_STAGES`.
  - `target.py:60`: import `REGULATORY_EVENT_STAGES` từ `finintel.storage.schemas` (DRY!) thay vì lặp frozenset; xác nhận `target.py:313` vẫn yêu cầu `event_stage == "FIRST_ENTRY"` cho `_is_future_first_entry` và giữ mọi stage cho `_is_active_reg_state`.
  - `regulatory_events_collector.py:1125-1131`: khi chưa có active distress, dùng `"CONTINUATION" if cls.is_continuation else "FIRST_ENTRY"`, và vẫn đưa index vào `open_indices[cls.event_type]` để các thông báo `RESOLUTION` sau này đóng được `resolution_date`. Đồng thời khi deduplicate trong ngày (`dedup_daily`), ưu tiên `is_continuation=False` hơn `is_continuation=True` nếu cùng `(event_date, kind, event_type)`.

- [ ] **Step 4 (Verify GREEN)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_regulatory_events_collector.py tests/unit/test_layer4_ml_supervised.py tests/unit/test_ml_phase3_contracts.py -v`  
Expected: **PASS 100%**.

- [ ] **Step 5 (Commit)**

```powershell
git add src/finintel/storage/schemas.py src/finintel/ingestion/regulatory_events_collector.py src/finintel/ml/supervised/target.py tests/unit/test_regulatory_events_collector.py tests/unit/test_layer4_ml_supervised.py
git commit -m "feat(labels): separate CONTINUATION stage from FIRST_ENTRY onset in ledger and Mode B target"
```

---

### Task T1.3: Xây dựng Script Audit xác định trên toàn bộ `786.587` raw headlines & xuất tập phân tầng `n >= 200` để gán nhãn kiểm định

**Files:**
- Create: `scripts/audit_regulatory_classifier.py`
- Test: `tests/unit/test_regulatory_events_collector.py`

**Interfaces:**
- Produces:
  - Hàm `audit_classified_ledger(candidates, ledger_df) -> dict[str, Any]` (thuần, dễ test) báo cáo:
    - Số lượng `FIRST_ENTRY` / `ESCALATION` / `CONTINUATION` theo `event_type` và năm.
    - Số lượng suspected removal phrases (`ra khỏi`, `gỡ bỏ`, `dỡ bỏ`, `thoát khỏi`) còn sót trong `FIRST_ENTRY` (mục tiêu = `0`).
    - Số lượng `duy trì`/`giữ nguyên`/`tiếp tục` thuần còn sót trong `FIRST_ENTRY` (mục tiêu = `0`).
    - Số lượng unmatched keyword headlines (các tiêu đề chứa `"hạn chế giao dịch"` / `"kiểm soát"` / `"đình chỉ"` / `"hủy niêm yết"` không nằm trong `_EXCLUDE_PATTERNS` nhưng trả `None`) — in top 30 template chưa bắt được để Reviewer kiểm tra trực tiếp!
  - Hàm `export_stratified_validation_sample(candidates, *, n_samples: int = 240, seed: int = 42) -> pl.DataFrame` tạo file CSV/Parquet mẫu phân tầng (40 mỗi loại: `CONTROL`, `TRADING_RESTRICTION`, `SUSPENSION`, `FORCED_DELISTING`, `RESOLUTION`, `UNMATCHED_KEYWORD_NEAR_MISS`) và hàm `evaluate_hand_labeled_csv(labeled_csv: Path) -> dict[str, Any]` tính chính xác Precision/Recall/F1 từng `event_type` và cho `FIRST_ENTRY`.

- [ ] **Step 1 (RED): Viết unit test kiểm tra `audit_classified_ledger` bắt được removal/duy-trì sót và `evaluate_hand_labeled_csv` tính đúng Precision/Recall/F1**

- [ ] **Step 2 (Verify RED)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_regulatory_events_collector.py -k "audit_classified_ledger or hand_labeled_csv" -v`  
Expected: **FAIL** (`ModuleNotFoundError` / `ImportError`).

- [ ] **Step 3 (GREEN): Viết `scripts/audit_regulatory_classifier.py` sạch, có CLI `--raw-dir` và `--output-dir` (chỉ đọc `raw_regulatory/`, ghi báo cáo ra thư mục sandbox)**

- [ ] **Step 4 (Verify GREEN + Real-Archive Run)**

Run: `.venv\Scripts\python.exe -m pytest tests/unit/test_regulatory_events_collector.py -v`  
Run: `.venv\Scripts\python.exe scripts/audit_regulatory_classifier.py --raw-dir data/universe_600_800/raw_regulatory --output-dir .superpowers/sdd/ml-v3/label_audit`  
Kiểm tra output thực tế trên `786.587` headlines:
- `removal_in_first_entry == 0`
- `pure_duy_tri_in_first_entry == 0`
- `ceo_personal_ban_in_first_entry == 0`
- In rõ số lượng khôi phục của 5 nhóm silent-drop (`155` UPCoM TR, `129` `diện bị kiểm soát`, `35` `điện kiểm soát`, `26` `dỡ bỏ`, `25` `ra khỏi diện bị kiểm soát`) và top-30 unmatched keyword headlines còn lại. Nếu phát hiện template thật quan trọng bị sót → **mở thêm regression test ở T1.1 trước khi chuyển sang T1.4!**

- [ ] **Step 5 (Commit)**

```powershell
git add scripts/audit_regulatory_classifier.py tests/unit/test_regulatory_events_collector.py
git commit -m "feat(labels): add deterministic 786k-headline classifier audit and stratified validation harness"
```

---

### Task T1.4: Kiểm định thủ công mẫu phân tầng `n >= 200` (Human-in-the-loop Gate) & Chốt ngưỡng chất lượng nhãn

**Files:**
- Create (artifact kết quả kiểm định): `data/universe_600_800/regulatory_ledger/classifier_validation_v3.json` (chỉ sau khi Human/Reviewer gán nhãn xong file CSV mẫu `n = 240`).

- [ ] **Step 1:** Sinh file mẫu phân tầng `n = 240` bằng `scripts/audit_regulatory_classifier.py --export-sample` (không chứa cột dự đoán của classifier trong bản gửi gán nhãn để tránh thiên kiến xác nhận!).
- [ ] **Step 2:** Thực hiện gán nhãn độc lập (Human Partner hoặc 2 Reviewer độc lập đối chiếu từng dòng, mọi bất đồng do Human Partner chốt).
- [ ] **Step 3:** Chạy `evaluate_hand_labeled_csv` và xác nhận **Precision `FIRST_ENTRY` ≥ 0,92**, **Recall `FIRST_ENTRY` ≥ 0,90**. Nếu chưa đạt → phân tích lỗi, thêm RED test vào `T1.1` và sửa đến khi đạt.

---

### Task T1.5: Thí nghiệm Ablation Nhãn (Trước vs Sau) trên Walk-Forward 2021–2025 + Báo cáo per-event-type

**Files:**
- Modify: `src/finintel/ml/supervised/train.py` (thêm helper `evaluate_per_event_type_recall(trained, test_df, regulatory_events) -> dict[str, Any]` báo cáo recall theo từng loại sự kiện `CONTROL / TRADING_RESTRICTION / SUSPENSION / FORCED_DELISTING / AUDIT`)
- Test: `tests/unit/test_layer4_ml_supervised.py`

- [ ] **Step 1 (RED): Viết unit test `test_evaluate_per_event_type_recall_breaks_down_positive_hits`**
- [ ] **Step 2 (Verify RED)** → `.venv\Scripts\python.exe -m pytest tests/unit/test_layer4_ml_supervised.py -k "per_event_type_recall" -v`
- [ ] **Step 3 (GREEN):** Cài đặt `evaluate_per_event_type_recall` trong `train.py` và gắn vào `evaluate_walk_forward`.
- [ ] **Step 4 (Verify GREEN + Real-Data Sandbox Experiment):**
  - Rebuild ledger sạch vào thư mục sandbox (chưa ghi đè bản gốc nếu chưa duyệt) và chạy Walk-Forward 2021–2025 so sánh **cùng code `HEAD` (sau M1)** trên:
    - Arm A: Ledger cũ (`1.406` rows, `338` FE)
    - Arm B: Ledger mới (`T1.1`–`T1.2`)
  - Ghi rõ vào báo cáo: $\Delta$ số `FIRST_ENTRY`, $\Delta$ train positives, $\Delta$ Test 2025 positives (xác nhận `KSQ/DDG/AAV/ECI` repeat-escalations đã bị loại đúng làm `already_distressed_at_t = True`), $\Delta$ pooled & per-year PR-AUC/ROC-AUC/F2 cho cả 3 model, và bảng recall từng loại sự kiện.
  - *(Nếu phát hiện 1 event type chiếm đa số lỗi → dừng ở cổng Ask First để trình Human Partner quyết định nhãn chính trước khi vào M3.)*
- [ ] **Step 5 (Commit)**

```powershell
git add src/finintel/ml/supervised/train.py tests/unit/test_layer4_ml_supervised.py
git commit -m "feat(ml): add per-event-type recall diagnostics to walk-forward evaluation"
```
