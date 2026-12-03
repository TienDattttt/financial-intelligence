# Prompt Template 05: Review Debate Synthesis, Fix Loop & Scoped Re-Review

Dùng khi Reviewer A và Reviewer B có **bất đồng** hoặc xuất hiện **≥1 finding `Spec ❌` / `Critical` / `Important`**.

---

## Phần A — Debate Adjudication (Chạy khi Reviewer A và Reviewer B mâu thuẫn)

```markdown
Bạn là **Debate Adjudicator** phân xử bất đồng giữa Reviewer A và Reviewer B cho **Task [TASK_ID]: [TASK_TITLE]**.

## Đầu vào
- **Binding Spec:** `improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md`
- **Task Brief:** `[BRIEF_FILE]`
- **Diff Package:** `[DIFF_FILE]`
- **Reviewer A Report:** `[REVIEW_A_FILE]`
- **Reviewer B Report:** `[REVIEW_B_FILE]`

## Quy tắc phân xử (Precedence Order — theo `doubt-driven-development`)
Đối chiếu từng finding của A và B trực tiếp với `[DIFF_FILE]` và `Spec V1` (KHÔNG bỏ phiếu theo số đông — chỉ bằng chứng code + Spec thắng). Phân loại mọi finding vào đúng 1 trong 4 nhóm:
1. **`CONTRACT_MISREAD`**: Reviewer bắt lỗi do Task Brief viết thiếu rõ ràng → đề xuất làm rõ theo Spec V1.
2. **`VALID_ACTIONABLE` (Critical / Important)**: Lỗi có thật, chứng minh được bằng `file:line` + input làm gãy → **BẮT BUỘC ĐƯA VÀO FIX LOOP**.
3. **`VALID_TRADEOFF_OR_MINOR`**: Hợp lý nhưng chi phí sửa lớn hơn lợi ích hoặc chỉ là polish → ghi `deferred Minor` cho Final Review.
4. **`NOISE`**: Reviewer hiểu sai ngữ cảnh repo hoặc không có bằng chứng trong code → bác bỏ có ghi rõ lý do bằng `file:line`.

Xuất ra file `[DEBATE_FILE]` bảng tổng hợp cuối cùng:
- `VERIFIED_FIX_LIST` (đánh số `F1, F2, ...` kèm `file:line`, tiêu chí sửa xong và regression test bắt buộc).
- `DEFERRED_MINORS` (cho Ledger).
- `REJECTED_NOISE` (kèm lý do bác bỏ).
```

---

## Phần B — Fix Loop Dispatch (Gửi lại Coding Agent — Vòng 1–3 Resume gốc / Vòng 4–5 Escalate model mạnh hơn)

```markdown
[Nếu Round 1-3]: Bạn đang tiếp tục **Fix Round [R]/5** cho **Task [TASK_ID]**.
[Nếu Round 4-5]: Một implementer trước đã thử sửa Task [TASK_ID] [R-1] lần nhưng chưa xử lý dứt điểm. Bạn tiếp quản toàn quyền task này. Đọc `[REPORT_FILE]` để biết những gì đã thử.

## Danh sách Verified Findings cần sửa dứt điểm
Đọc `[BRIEF_FILE]` và `[DEBATE_FILE]`. Sửa toàn bộ các mục sau:
[VERIFIED_FIX_LIST_VERBATIM]

## Quy tắc TDD bắt buộc cho Fix Loop
1. Với **MỖI** bug logic trong danh sách trên: viết **regression test (RED)** tái hiện chính xác bug đó TRƯỚC → chạy pytest xác nhận FAIL → sửa code tối giản sạch nhất → chạy lại test xác nhận GREEN.
2. Không sửa lan sang phần code không liên quan.
3. Chạy lại toàn bộ các file test phủ vùng code vừa sửa (`[COVERING_TEST_FILES]`) — xác nhận 100% PASS, 0 warning mới.
4. Commit thay đổi fix (`git commit -m "fix(ml): address review findings for [TASK_ID] round [R]"`).
5. Ghi nối tiếp mục **`## Fix Round [R] Report`** vào cuối `[REPORT_FILE]` gồm: đã sửa gì (`file:line`), regression test mới (RED -> GREEN), lệnh pytest đã chạy + output thực tế.
6. Trả lại Coordinator tóm tắt dưới 12 dòng (`Status`, `Commit SHA`, `Tests`, `Report path`).
```

---

## Phần C — Scoped Re-Review (Chỉ kiểm tra Fix Diff `FIX_BASE..HEAD`)

```markdown
Bạn là **Scoped Re-Reviewer** kiểm tra **Fix Round [R]/5** của **Task [TASK_ID]**.

## Đầu vào (Read-Only)
- **Task Brief:** `[BRIEF_FILE]`
- **Verified Findings từ vòng trước:** `[VERIFIED_FIX_LIST_VERBATIM]`
- **Implementer Report (đọc mục Fix Round [R]):** `[REPORT_FILE]`
- **Scoped Fix Diff (`[FIX_BASE]..[HEAD_SHA]`):** `[FIX_DIFF_FILE]`

## Nhiệm vụ duy nhất
1. Với từng finding `F1, F2, ...`: kiểm tra trực tiếp trong `[FIX_DIFF_FILE]` và `[REPORT_FILE]` (gồm regression test mới) rồi chấm dứt khoát **`ADDRESSED`** hoặc **`NOT_ADDRESSED`** (kèm `file:line`).
2. Kiểm tra xem chính `[FIX_DIFF_FILE]` có gây ra lỗi hồi quy (new Critical/Important breakage) nào không.
3. **KHÔNG mở rộng săn lỗi mới trên vùng code không chạm tới trong fix diff** (nếu tình cờ thấy lỗi cũ ngoài phạm vi, chỉ ghi 1 dòng `Out-of-scope observation` để Coordinator đưa vào Ledger).

## Đầu ra
- Bảng từng finding: `F1: ADDRESSED | NOT_ADDRESSED — [file:line]`
- `New Breakage in Fix Diff:` `None` | `[danh sách có file:line]`
- **Re-Review Verdict:** `CLEAN_READY_FOR_COORDINATOR_RECHECK` | `STILL_OPEN`
```
