# Multi-Agent Orchestration Loop Protocol (Superpowers TDD + Review Debate)

Tài liệu này quy định **chính xác cách điều phối vòng lặp đa agent** để thực thi toàn bộ kế hoạch trong `improve_ML_docs/` với độ tin cậy cao nhất: **Coordinator (Điều phối) → Coding Agent (TDD) → Review Debate Arena (2 Reviewers độc lập + tranh biện) → Fix Loop (sửa lỗi có test hồi quy) → Coordinator Deep Re-Review (điều phối kiểm duyệt kỹ lần cuối) → Next Task / Whole-Branch Final Gate**.

---

## 1. Kiến trúc vòng lặp (State Machine)

```mermaid
flowchart TD
    S0["0. COORDINATOR SETUP\n- Create isolated git worktree\n- Read Spec V1 + Ledger\n- Preflight conflict scan\n- Record BASE_SHA"] --> S1

    S1["1. DISPATCH CODING AGENT\n- Fresh isolated context\n- Pass Task Brief file + Interface contracts\n- Strict TDD: RED -> Verify RED -> GREEN -> Verify GREEN\n- Commit + Self-review + Write task-N-report.md"] --> S2

    S2{"Report Status?"}
    S2 -- "BLOCKED / NEEDS_CONTEXT" --> S0B["Coordinator resolves ambiguity\n(or escalates if Ask-First gate)"] --> S1
    S2 -- "DONE / DONE_WITH_CONCERNS" --> S3

    S3["2. REVIEW DEBATE ARENA (PARALLEL)\nGenerate diff package BASE..HEAD\n- Reviewer A: Spec Compliance + GATE-ML-1..6 + Anti-Mock\n- Reviewer B: Adversarial Clean Code + Edge Cases + Coupling"] --> S4

    S4{"Any Disagreement or\nCritical/Important Finding?"}
    S4 -- "Both Clean (Spec ✅ + 0 Crit/Imp)" --> S7
    S4 -- "Divergence between A & B" --> S5A["2b. CROSS-EXAMINATION DEBATE\nSynthesize A vs B with file:line proof\nReject speculation / noise; lock Verified Findings"] --> S5B
    S4 -- "Consensus Findings" --> S5B

    S5B{"Finding Severity?"}
    S5B -- "Minor only" --> S6M["Record deferred Minor in Ledger\n(for Whole-Branch Final Review)"] --> S7
    S5B -- "Spec ❌ or Critical/Important" --> S6

    S6["3. FIX LOOP (Max 5 Rounds)\n- Rounds 1-3: Resume original Coding Agent\n- Rounds 4-5: Escalate to fresh stronger model\n- MUST add RED regression test first, then fix + GREEN\n- Scoped Re-Review on FIX_BASE..HEAD"] --> S6C

    S6C{"All Findings Addressed?"}
    S6C -- "No & Round < 5" --> S6
    S6C -- "No & Round == 5 (Breaker)" --> S6B["Coordinator Adjudicates at Cap\nRecord Ruling: in Ledger\n(Stop only if structural deadlock)"] --> S7
    S6C -- "Yes (Re-Review Clean)" --> S7

    S7["4. COORDINATOR DEEP RE-REVIEW\n- Independently read git diff BASE..HEAD\n- Verify TDD RED/GREEN evidence exists & is real\n- Run independent spot-check pytest + git status\n- Check cross-task interface consistency\n- Update 04_MASTER_TASK_LIST_AND_LEDGER.md"] --> S8

    S8{"Coordinator Approves?"}
    S8 -- "NO (Caught missed bug!)" --> S6
    S8 -- "YES (Task Complete)" --> S9

    S9{"More Tasks in Module/Plan?"}
    S9 -- "Yes" --> S1
    S9 -- "No" --> S10

    S10["5. WHOLE-BRANCH FINAL REVIEW + REAL-DATA GATE\n- Diff MERGE_BASE..HEAD on strongest model\n- Triage all deferred Minors & parked Rulings\n- Run full tests/unit + Real-Data Verification Gate\n- Max 1 consolidated Fix Wave + 1 Scoped Re-Review\n- Present Rulings + Evidence to Human Partner"]
```

---

## 2. Phân vai & Nguyên tắc cách ly ngữ cảnh (Zero Context Pollution)

| Vai trò | Ngữ cảnh nhận vào | Quyền hạn | Cấm tuyệt đối |
|---|---|---|---|
| **Coordinator (Điều phối)** | Spec V1, Master Ledger, danh sách Plan, báo cáo ngắn (<15 dòng) từ subagent | Tạo worktree, cắt Task Brief, sinh Review Diff Package, dispatch/resume subagent, chạy lệnh kiểm chứng độc lập ở Bước 4, phán quyết tại Breaker Round 5 | **KHÔNG** tự sửa code sản xuất thay Coding Agent (sửa trong phiên điều phối sẽ bỏ qua cổng review và làm bẩn ngữ cảnh) |
| **Coding Agent (Implementer)** | **CHỈ** Task Brief của đúng 1 Task + Interface Consumes/Produces + Global Constraints + phần kiến thức liên quan trong `03_KNOWLEDGE_BASE_AND_REFERENCES.md` | Đọc code liên quan, viết test RED, chạy pytest, viết code GREEN, refactor, commit trên branch hiện tại, ghi báo cáo đầy đủ vào `report.md` | **KHÔNG** đọc cả file Plan khổng lồ, **KHÔNG** nhận lịch sử các task cũ, **KHÔNG** tự spawn subagent/reviewer con, **KHÔNG** sửa ngoài phạm vi Task |
| **Reviewer A (Spec & ML Gate Auditor)** | Task Brief + Global Constraints + `GATE-ML-1..6` + Implementer Report + Diff Package (`BASE..HEAD`) | Đọc-duy-nhất (Read-only), chấm Spec Compliance (`✅/❌/⚠️`), kiểm tra leakage/PIT/anti-mock/anti-hallucination, kiểm tra bằng chứng TDD | **KHÔNG** sửa file/git, **KHÔNG** tin lời Coding Agent không có bằng chứng, **KHÔNG** spawn subagent |
| **Reviewer B (Adversarial Clean Code Challenger)** | Task Brief + Diff Package (`BASE..HEAD`) *(KHÔNG truyền lập luận tự bảo vệ của Coding Agent để tránh thiên kiến đồng thuận — chuẩn `doubt-driven-development`)* | Giả định tác giả quá tự tin; săn lỗi biên, coupling ẩn, vi phạm Clean Code/DRY/YAGNI, tên sai bản chất, rò rỉ tài nguyên, hàm quá dài, test yếu | **KHÔNG** tóm tắt khen ngợi dài dòng, **KHÔNG** sửa file/git, **KHÔNG** bịa lỗi không có `file:line` |
| **Debate Adjudicator / Re-Reviewer** | Tổng hợp findings của A & B + Diff Package (`FIX_BASE..HEAD`) | Đối chất mâu thuẫn giữa A và B theo chứng cứ code, loại bỏ Noise, khóa danh sách Verified Findings; xác nhận `ADDRESSED / NOT ADDRESSED` sau mỗi vòng fix | **KHÔNG** mở rộng phạm vi sang code không liên quan khi đang re-review (chỉ báo lỗi hồi quy mới trong fix diff) |

---

## 3. Hướng dẫn thực thi chi tiết từng bước của Vòng lặp

### Bước 0 — Coordinator Setup (Chạy 1 lần cho mỗi Module / Branch)

1. **Tạo Git Worktree / Branch cô lập** (theo `superpowers:using-git-worktrees`):
   ```powershell
   git worktree add ../financial-intelligence-ml-v3 -b feat/ml-v3-remediation main
   ```
   *(Tuyệt đối không code trực tiếp trên `main`.)*
2. **Tạo thư mục scratch của phiên điều phối** (git-ignored, không commit):
   ```powershell
   New-Item -ItemType Directory -Force .superpowers\sdd\ml-v3 | Out-Null
   ```
   Mọi file tạm (`task-T0.1-brief.md`, `task-T0.1-report.md`, `task-T0.1-diff.patch`, `task-T0.1-review-A.md`, `task-T0.1-review-B.md`, `task-T0.1-debate.md`) đều lưu tại `.superpowers\sdd\ml-v3\`.
3. **Preflight Conflict Scan:** Kiểm tra danh sách file chạm tới của các task trong module hiện tại, xác nhận không có 2 implementer nào chạy song song trên cùng file (các task implementer luôn chạy **tuần tự**, còn Reviewer A & Reviewer B luôn chạy **song song**).

### Bước 1 — Dispatch Coding Agent (Chuẩn TDD)

1. Coordinator ghi lại `BASE_SHA = (git rev-parse HEAD)`.
2. Trích **duy nhất** mục của Task hiện tại từ `plans/PLAN_0X_*.md` ra `.superpowers\sdd\ml-v3\task-<ID>-brief.md`.
3. Chọn tier model phù hợp theo độ phức tạp:
   - Task chỉnh sửa cơ học 1–2 file (`T0.5`, `T0.6`): `flash` / mid-tier.
   - Task tích hợp nhiều file, regex phức tạp, ML/PIT logic (`T0.1`–`T0.4`, `T1.1`–`T3.5`): model tiêu chuẩn/mạnh (`inherit` / `pro`).
4. Dispatch bằng khuôn mẫu [`prompts/02_IMPLEMENTER_TDD_PROMPT.md`](prompts/02_IMPLEMENTER_TDD_PROMPT.md).
5. **Yêu cầu bắt buộc trong Report của Coding Agent (`task-<ID>-report.md`):**
   - **TDD RED Evidence:** Lệnh pytest đã chạy TRƯỚC khi sửa code + đoạn lỗi FAIL thực tế + giải thích vì sao lỗi đúng kỳ vọng.
   - **TDD GREEN Evidence:** Lệnh pytest đích + lệnh cụm test liên quan SAU khi sửa code + số test pass + xác nhận output sạch không warning mới.
   - **Commit(s):** Short SHA + commit message.
   - **Self-Review:** Danh sách các điểm đã tự rà về Clean Code, biên, và anti-mock.

### Bước 2 — Review Debate Arena (2 Reviewers song song + Tranh biện)

1. Coordinator tạo **1 file Review Diff Package duy nhất** (để reviewer không phải chạy git lặp lại và giữ context điều phối sạch):
   ```powershell
   $base = "<BASE_SHA>"
   $head = (git rev-parse HEAD)
   @(
     "=== COMMITS ==="
     (git log --oneline "$base..$head")
     "`n=== DIFF STAT ==="
     (git diff --stat "$base..$head")
     "`n=== FULL DIFF (-U10) ==="
     (git diff -U10 "$base..$head")
   ) | Set-Content -Encoding UTF8 ".superpowers\sdd\ml-v3\task-<ID>-diff.patch"
   ```
2. **Dispatch SONG SONG 2 Reviewer độc lập** (cùng 1 lượt gọi):
   - **Reviewer A** dùng [`prompts/03_REVIEWER_A_SPEC_ML_PROMPT.md`](prompts/03_REVIEWER_A_SPEC_ML_PROMPT.md) (nhận Brief + Global Constraints + Report + Diff).
   - **Reviewer B** dùng [`prompts/04_REVIEWER_B_CLEANCODE_ADVERSARIAL_PROMPT.md`](prompts/04_REVIEWER_B_CLEANCODE_ADVERSARIAL_PROMPT.md) (nhận Brief + Diff — **KHÔNG** nhận lời biện minh của Implementer để đảm bảo phản biện lạnh lùng).
3. **Vòng Tranh biện & Hòa giải (Review Debate Synthesis):**
   - Nếu **cả A và B đều CLEAN** (Spec `✅`, 0 Critical, 0 Important, 0 `⚠️` chưa kiểm): bỏ qua Debate & Fix Loop, đi thẳng tới **Bước 4 (Coordinator Deep Re-Review)**.
   - Nếu **A và B có bất đồng** (ví dụ A chấm `✅` còn B báo Important về edge case, hoặc A/B mâu thuẫn giải pháp sửa), hoặc có ≥1 finding Critical/Important có nguy cơ bị hiểu sai hợp đồng:
     - Coordinator chạy **1 vòng Debate Synthesis** bằng [`prompts/05_DEBATE_SYNTHESIS_AND_FIX_PROMPT.md`](prompts/05_DEBATE_SYNTHESIS_AND_FIX_PROMPT.md) (hoặc tự đối chiếu trực tiếp với `01_SPEC_ML_IMPROVEMENT_V1.md` + `file:line` thực tế).
     - Mọi finding được phân loại nghiêm ngặt theo thứ tự ưu tiên của `doubt-driven-development`:
       1. `Contract Misread` (brief chưa rõ → sửa brief/ghi Ruling trước).
       2. `Valid + Actionable (Critical / Important)` → **bắt buộc vào Fix Loop**.
       3. `Valid Trade-off / Minor` → ghi vào Ledger (`minor (deferred)`), không đẩy vào Fix Loop nhưng phải đưa vào Final Whole-Branch Review.
       4. `Noise` (không có chứng cứ `file:line` hoặc hiểu sai ngữ cảnh repo) → bác bỏ có ghi rõ lý do trong file `task-<ID>-debate.md` (cấm bỏ qua im lặng!).

### Bước 3 — Fix Loop (Sửa lỗi phát hiện + Scoped Re-Review, tối đa 5 vòng)

- **Vòng 1–3:** Resume lại **chính Coding Agent vừa code task đó** (giữ nguyên ngữ cảnh) với danh sách `Verified Findings` nguyên văn.
- **Vòng 4–5 (Escalation):** Nếu sau 3 vòng vẫn còn lỗi mở → dispatch **Coding Agent MỚI trên model mạnh hơn** với bối cảnh: *"Một implementer trước đã thử sửa 3 lần chưa dứt điểm; bạn tiếp quản từ đây, đọc `report.md` và `debate.md` để biết những gì đã thử."*
- **Luật TDD trong Fix Loop:** Với MỌI bug logic phát hiện bởi Reviewer, Coding Agent **bắt buộc viết thêm regression test (RED) tái hiện đúng bug trước**, chứng kiến nó FAIL, rồi mới sửa code để GREEN, rồi chạy lại cụm test liên quan và ghi tiếp vào `task-<ID>-report.md`.
- **Scoped Re-Review sau mỗi vòng fix:** Tạo diff mới `FIX_BASE..HEAD` và dispatch 1 Re-Reviewer chấm đúng từng finding: `ADDRESSED` / `NOT ADDRESSED`, chỉ bắt lỗi hồi quy mới trong fix diff.
- **Breaker tại Vòng 5:** Nếu hết 5 vòng vẫn còn finding mở, Coordinator dừng vòng lặp, tự phán quyết dựa trên Spec V1 và ghi rõ `Ruling: <quyết định> — <lý do> — <rủi ro nếu sai>` vào [`04_MASTER_TASK_LIST_AND_LEDGER.md`](04_MASTER_TASK_LIST_AND_LEDGER.md). Chỉ dừng toàn bộ kế hoạch để hỏi Human Partner nếu lỗi làm mọi hướng đi tiếp theo trở thành phỏng đoán.

### Bước 4 — Coordinator Deep Re-Review (Điều phối kiểm duyệt kỹ lần cuối)

> **Đây là cổng chốt chặn quan trọng nhất theo yêu cầu:** Trước khi đánh dấu một Task `DONE`, Coordinator **KHÔNG ĐƯỢC** chỉ tin lời Reviewer hay Implementer — Coordinator phải tự kiểm chứng độc lập 5 điểm:

1. **Đọc trực tiếp `git diff <BASE_SHA>..HEAD`:** Xác nhận code sạch, dễ đọc, đúng chỗ đúng file, không thừa tính năng ngoài spec, không để sót file tạm hay print debug.
2. **Kiểm tra bằng chứng TDD thật:** Đọc mục RED và GREEN trong `task-<ID>-report.md` — đảm bảo RED thực sự FAIL vì thiếu chức năng (không phải lỗi syntax/import) và không dùng mock ảo.
3. **Chạy độc lập lệnh kiểm chứng tươi (Fresh Verification):** Coordinator tự chạy ít nhất lệnh pytest cốt lõi của Task (và `git status --short`) trong phiên của mình để xác nhận `exit code == 0`, không có lỗi ẩn hoặc file chưa commit.
4. **Kiểm tra khớp nối liên-task (Interface Continuity):** Xác nhận tên hàm, chữ ký tham số, kiểu trả về, tên cột Polars ở `Produces` khớp 100% với `Consumes` của các Task tiếp theo.
5. **Chốt Sổ Cái (`04_MASTER_TASK_LIST_AND_LEDGER.md`):**
   - Nếu Coordinator phát hiện bất kỳ lỗi nào bị cả 2 Reviewer bỏ sót → **đẩy ngược về Bước 3 (Fix Loop)**!
   - Nếu sạch 100% → ghi nhận vào Ledger:
     `Task <ID>: COMPLETE (commits <base7>..<head7>, debate rounds=<D>, fix rounds=<R>, pytest=<N>/<N> PASS)`
     rồi mới chuyển sang Task tiếp theo.

### Bước 5 — Whole-Branch Final Review & Real-Data End-to-End Gate

Sau khi hoàn tất mọi task trong 1 Module (hoặc toàn bộ V1):
1. Tạo diff tổng `MERGE_BASE..HEAD` và dispatch **Whole-Branch Reviewer trên model mạnh nhất**, kèm danh sách toàn bộ `minor (deferred)` và `parked` rulings từ Ledger để sàng lọc lần cuối.
2. Nếu có finding cuối, chạy **tối đa 1 Fix Wave gộp duy nhất** + **1 Scoped Re-Review**.
3. Chạy **Toàn bộ `tests/unit`** + **Real-Data Verification Gate** của module (chạy trực tiếp trên `data/universe_600_800/` ở chế độ read-only hoặc sandbox output dir, không ghi đè dữ liệu gốc).
4. Tổng hợp mọi dòng `Ruling:` trong Ledger thành mục **"Các phán quyết đã đưa ra"** kèm bằng chứng kiểm chứng và bàn giao cho Human Partner duyệt trước khi merge (`superpowers:finishing-a-development-branch`).

---

## 4. Quy tắc dừng & Escalation (Chỉ 4 trường hợp được phép dừng giữa chừng)

Trong quá trình chạy liên tục một module, Coordinator **KHÔNG** dừng lại hỏi kiểu "Tôi có nên làm task tiếp theo không?". Chỉ dừng và hỏi Human Partner trong đúng 4 trường hợp:
1. Thao tác không thể đảo ngược hoặc có rủi ro phá hủy dữ liệu (ví dụ ghi đè golden snapshot `data/lakehouse/`).
2. Hành động thuộc mục **Ask First** của Spec V1 (đổi model production XGBoost → Logit, đổi định nghĩa nhãn chính, thêm dependency mới, push remote).
3. Cần quyết định chính sách kinh doanh / học thuật (ví dụ chọn ngưỡng ưu tiên PR-AUC vs F2 khi 2 model hòa trong CI).
4. Lỗi cấu trúc tại Breaker khiến mọi bước đi tiếp theo đều là suy đoán.
