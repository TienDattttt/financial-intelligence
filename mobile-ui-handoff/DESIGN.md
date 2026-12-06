---
schema: impeccable/design-v1
project: FinIntel Continuity Mobile
version: 1.0.0
mode: operate
aesthetic: Institutional Financial Continuity (1:1 Web-to-Mobile Parity)
platforms:
  - iOS (HIG)
  - Android (Material Design 3)
  - Mobile Web (Responsive / PWA)
web_parity_source: frontend/src/app/globals.css
token_files:
  - tokens/tokens.json
  - tokens/tokens.css
handoff_spec: HANDOFF_SPEC.md
---

# FinIntel Continuity Mobile — Design System (`DESIGN.md`)

> Tài liệu chuẩn hóa ngôn ngữ thiết kế **FinIntel Continuity Mobile**, được xây dựng trực tiếp từ kiến trúc `FinIntel Web` để nhà phân tích tài chính, quản trị rủi ro và nhà đầu tư cá nhân làm việc liền mạch giữa máy tính và điện thoại mà không phải học lại khái niệm hay cấu trúc thông tin.

---

## 1. Triết lý Thiết kế & Bản sắc ("Institutional Continuity")

- **Đồng nhất 1:1 với FinIntel Web:** Giữ nguyên bảng màu Institutional Deep Navy (`#163a5f` Light / `#60a5fa` & `#1d4ed8` Dark), họ chữ `IBM Plex Sans` + `IBM Plex Mono`, quy ước màu cảnh báo định lượng `R1–R5`, cấu trúc 11 phân hệ và 6 tab Hồ sơ doanh nghiệp.
- **Tối ưu cho thao tác một tay (Thumb-First Operate Mode):** Chuyển Sidebar cố định bên trái của Web thành thanh điều hướng 5 tab ở mép dưới (`Tổng quan · Sàng lọc · Hồ sơ · Theo dõi · Thêm`), đưa mọi bộ lọc phức tạp, bối cảnh kỳ báo cáo và ngăn kéo truy nguồn xuống **Bottom Sheet** trượt từ dưới lên trong tầm ngón cái.
- **Kỷ luật dữ liệu & truy xuất nguồn gốc:** Mọi con số tài chính đều sử dụng chữ số đơn cách `tabular-nums`, canh phải nhất quán. Với 38 tỷ số thuộc `RATIO_LINEAGE_CATALOG` (như ROE, ROA, Debt/Equity), chạm để mở **Ngăn kéo Truy nguồn Công thức (`SourceDrawer`)** gọi `GET /api/v1/companies/{ticker}/lineage?ratio_name=...` tới đúng mã hồ sơ BCTC và hàm băm SHA-256; với điểm mô hình (1Y PD, Altman Z″, Beneish M-Score), Cờ đỏ và dòng BCTC, `SourceDrawer` hiển thị thông tin kiểm toán/kỳ báo cáo trực tiếp từ `CompanyProfileResponse`, `CompanyStatementsResponse` và `CompanyFilingsResponse`. Mọi công thức tài chính đều tính ở backend (không tính công thức tại client).
- **Trung tính, điềm tĩnh, minh bạch pháp lý:** Tránh hoàn toàn phong cách giao dịch mang tính kích động (neon glow, confetti, badge gamification). Mọi nhãn trạng thái tuân thủ nghiêm Nghị định 88/2014/NĐ-CP, Luật Chứng khoán 56/2024/QH15 và Luật Bảo vệ Dữ liệu Cá nhân 91/2025/QH15.

---

## 2. Hệ thống Màu sắc (Light & Dark Parity)

Tất cả cặp màu nền–chữ đã kiểm tra đạt chuẩn tương phản **WCAG 2.2 AA** ($\ge 4.5:1$ cho văn bản thường, $\ge 3:1$ cho icon/viền/đồ họa lớn). Không dùng màu làm dấu hiệu duy nhất — luôn kết hợp mã bậc (`R1`–`R5`), dấu `+`/`−`, hoặc icon SVG đi kèm.

| Token | Light Mode | Dark Mode | Vai trò & Quy ước sử dụng |
| --- | --- | --- | --- |
| `--canvas` | `#f8fafc` | `#0b0f14` | Nền trang tổng thể dưới các khối nội dung |
| `--surface` | `#ffffff` | `#11161f` | Card, Bottom Sheet, Top Bar, Tab Bar |
| `--surface-muted` | `#f1f5f9` | `#171e2b` | Ô nhập liệu, chip chưa chọn, nền Skeleton, tiêu đề cột bảng |
| `--surface-hover` | `#e9eff6` | `#1e293b` | Trạng thái nhấn (`pressed`) của hàng danh sách & ô KPI |
| `--border-color` | `#e2e8f0` | `#222b3a` | Viền mảnh `1px` của Card và đường phân tách hàng |
| `--border-strong-color` | `#cbd5e1` | `#334155` | Viền Input, chip đang chọn, đường ranh giới cột ghim trái |
| `--ink` | `#0f172a` | `#f1f5f9` | Chữ chính, tiêu đề màn hình, chỉ số KPI |
| `--ink-muted` | `#475569` | `#94a3b8` | Nội dung giải thích, tên doanh nghiệp, mô tả phụ |
| `--ink-subtle` | `#5b6b82` | `#8b9bb2` | Đơn vị tính, mốc thời gian, nhãn siêu nhỏ |
| `--primary` | `#163a5f` | `#1d4ed8` | Nút hành động chính (CTA), nút áp dụng bộ lọc |
| `--accent-ink` | `#163a5f` | `#60a5fa` | Tab đang chọn, liên kết, viền focus, chỉ báo đường chọn |
| `--accent-soft` | `#e8eff7` | `#17253b` | Nền pill đang chọn, dải Desktop Handoff, nền mã đang ghim |
| `--risk-low` / `soft` | `#166534` / `#eaf7ef` | `#34d399` / `#0d2b22` | Nhóm cảnh báo thấp (`R1–R2`), Altman An toàn, yếu tố giảm rủi ro SHAP |
| `--risk-mid` / `soft` | `#92400e` / `#fef3dc` | `#fbbf24` / `#2e210a` | Nhóm cảnh báo trung bình (`R3`), Vùng xám, Cảnh báo TT99/2025 |
| `--risk-high` / `soft` | `#991b1b` / `#fdecec` | `#f87171` / `#381418` | Nhóm cảnh báo cao (`R4–R5`), Cờ đỏ trọng yếu, yếu tố tăng rủi ro SHAP |
| `--up` / `--down` / `--unchanged` | `#0d7a42` / `#c7362f` / `#9a6e00` | `#34d399` / `#f87171` / `#fbbf24` | Biến động giá EOD, chênh lệch tỷ số YoY/QoQ |
| `--q1` .. `--q5` | `#991b1b` → `#166534` | `#f87171` → `#34d399` | Phân vị 5 mức (Biểu đồ Ngũ giác, Peer Band, Heatmap ngành) |

---

## 3. Hệ thống Chữ & Kỷ luật Số liệu (`Typography`)

- **Họ chữ UI (`--font-sans`):** `IBM Plex Sans` — hỗ trợ đầy đủ dấu tiếng Việt phức hợp (`ệ`, `ộ`, `ữ`, `ỷ`) không bị cắt chân ở cỡ nhỏ.
- **Họ chữ Số liệu (`--font-mono`):** `IBM Plex Mono` với bắt buộc `font-variant-numeric: tabular-nums lining-nums` cho mọi con số tài chính, mã chứng khoán, mã cờ đỏ (`RF_01`–`RF_10`), hàm băm SHA-256 và tọa độ ngày giờ.
- **Định dạng địa phương (`vi-VN`):** Dấu phẩy `,` ngăn cách thập phân (`4,8%`, `1,48`), dấu chấm `.` ngăn cách hàng nghìn (`16.420 tỷ`), dấu trừ thật `−` (`U+2212`) cho số âm (`−1,42`), dấu nhân thật `×` (`0,24×`).

| Cấp độ Token | Font | Size / Line | Weight | Ứng dụng di động |
| --- | --- | --- | --- | --- |
| `displayKpi` | Mono | `26px / 32px` | `700` | 1Y PD chính trong Hồ sơ DN, chỉ số tiêu điểm |
| `screenTitle` | Sans | `18px / 24px` | `700` | Tiêu đề trang (`Tổng quan`, `Sàng lọc DN`, mã `DGC`) |
| `monoKpi` | Mono | `18px / 22px` | `700` | Giá trị trong lưới KPI 2×2 |
| `sectionTitle` | Sans | `14px / 20px` | `600` | Tiêu đề khối phân tích, nhóm chức năng |
| `body` | Sans | `14px / 21px` | `400` | Nhận định tổng hợp, mô tả pháp lý, ghi chú phân tích |
| `cardTitle` | Sans | `13px / 18px` | `600` | Tên dòng doanh nghiệp, tiêu đề cờ đỏ, mục danh mục |
| `bodyCompact` | Sans | `12.5px / 18px` | `400` | Giải trình bằng chứng, nội dung cảnh báo |
| `label` | Sans | `12px / 16px` | `600` | Nhãn trường form, nút bấm, pill bộ lọc |
| `monoCell` | Mono | `12px / 16px` | `500` | Ô bảng BCTC, bảng So sánh, tọa độ SHAP |
| `caption` | Sans | `11px / 15px` | `500` | Nhãn phụ KPI, mốc cập nhật 3 tầng, tên sàn/ngành |
| `monoBadge` | Mono | `11px / 14px` | `700` | Badge `R1`–`R5`, mã `RF_07`, chip `TT99` |
| `tabLabel` | Sans | `10.5px / 13px` | `600` | Nhãn thanh 5 tab dưới cùng (không bao giờ < 10px) |

**Dynamic Type & Accessibility Scaling:** Nội dung văn bản hỗ trợ phóng to tới `200%` (tự động chuyển hàng 2 cột thành 1 cột khi vượt `135%`). Các thanh cố định (Top Bar, 5-Tab Bar) và ô số liệu trong bảng BCTC/Sàng lọc giới hạn tỷ lệ ở `135%` (`maxFontSizeMultiplier={1.35}`) để giữ thẳng hàng, kèm thao tác chạm dòng mở chi tiết đầy đủ cho cỡ chữ `200%`.

---

## 4. Lưới Bố cục, Khoảng cách & Vùng an toàn (`Layout & Safe Areas`)

- **Đơn vị cơ sở:** Hệ lưới **4pt / 8pt** (`4, 6, 8, 10, 12, 14, 16, 20, 24, 32px`).
- **Mốc kích thước chuẩn (Artboards):**
  - **Standard Phone (`390 × 844pt`):** Lề ngang `14px`, khoảng cách giữa các card `10px–12px`, đệm trong card `12px` (hoặc `16px` cho Auth/Sheet).
  - **Compact Phone (`375 × 812pt`):** Lề ngang `12px`, đảm bảo **0px tràn ngang** (`scrollWidth <= clientWidth`) ở mọi màn hình.
  - **Large Phone (`430 × 932pt`):** Mở rộng mềm dẻo (`fluid`), không kéo giãn font quá cỡ.
- **Khung điều hướng Continuity Shell:**
  1. **Status Bar Safe Area:** `44pt` (iOS notch) / `54pt` (Dynamic Island) / `28dp` (Android).
  2. **Sticky Top Context Bar (`48px`):** Trái: Logo chữ `FI FinIntel` (hoặc nút Back trên màn hình đẩy sâu) · Giữa/Phải: Pill Bối cảnh (`HN · Q3/26` mở Context Sheet) · Nút Tìm kiếm nhanh (`⌘K`) · Nút Chuông cảnh báo (có chấm đỏ số lượng chưa đọc).
  3. **Scrollable Workspace:** Nội dung chính cuộn dọc mượt, chừa đệm đáy `24px` + chiều cao Tab Bar để nội dung cuối (luôn có dòng lưu ý pháp lý) không bị che.
  4. **Sticky Bottom Tab Bar (`58px` + Home Indicator `34pt` iOS / `20dp` Android):** 5 mục cố định: `Tổng quan` · `Sàng lọc` · `Hồ sơ` · `Theo dõi` · `Thêm`.
- **Vùng chạm tối thiểu (Touch Targets):**
  - iOS: tối thiểu `44 × 44pt` · Android: tối thiểu `48 × 48dp` · Khoảng trống tối thiểu giữa 2 mục chạm liền kề: `8px`.
  - Các chip gọn cao `32px` (hiển thị) bắt buộc cấp `hitSlop` dọc `6px` trên/dưới để vùng nhận chạm đạt `44px`.

---

## 5. Bề mặt, Độ nổi & Bo góc (`Surface, Elevation & Radius`)

- **Phẳng mặc định (Flat-by-Default):** Card dùng nền `--surface` kết hợp viền mảnh `1px solid var(--border-color)` trên nền `--canvas`. Không lồng card trong card (nếu cần phân nhóm phụ bên trong card, dùng đường kẻ `1px` hoặc khối `--surface-muted` không viền).
- **Bo góc sắc nét chuẩn tài chính:**
  - `4px` (`--radius-sm`): Badge bậc rủi ro, mã cờ đỏ, thanh tiến trình, nhãn `TT99`.
  - `6px` (`--radius-md`): Nút bấm, ô nhập liệu, bộ chuyển đoạn (Segmented Control), ô KPI.
  - `8px` (`--radius-lg`): Card phân tích, bảng BCTC, khối cảnh báo, hộp nhận định.
  - `18px` (`--radius-sheet`): Góc trên của Bottom Sheet.
  - `9999px` (`--radius-pill`): Chip lọc, pill bối cảnh, thanh nắm kéo Sheet (`36 × 4px`).
- **Đổ bóng trung tính:** Chỉ dùng cho Popover, Floating Action Compare Bar và Bottom Sheet. **Cấm tuyệt đối** hiệu ứng đổ bóng phát sáng có màu (`colored glow`) trên nền Dark Mode.

---

## 6. Kiến trúc Thành phần & Trạng thái (`Component Primitives`)

Toàn bộ giao diện cấu thành từ **18 thành phần chuẩn hóa** (xem chi tiết props, kích thước và ví dụ tương tác trong tab **Component Library** của Handoff Studio và `HANDOFF_SPEC.md`):
1. `ContinuityTopBar` (Root variant & Push/Detail Back variant)
2. `ContinuityTabBar` (5-Tab Bottom Bar + badge đếm cảnh báo)
3. `ContextPill` + `GlobalContextSheet` (Phạm vi Hợp nhất/Công ty mẹ, Kỳ báo cáo, Độ tươi 3 tầng BCTC/EOD/Pháp lý)
4. `DesktopHandoffBanner` (Khôi phục phiên từ FinIntel Web trong < 1 chạm, có thể ẩn)
5. `KpiMetricTile` (Nhãn, giá trị Mono, delta/chú thích, chạm mở `SourceDrawer`)
6. `RiskTierBadge` (`R1`–`R5`, đi kèm mô tả bậc định lượng, màu + chữ)
7. `CompanyListCard` (Dòng sàng lọc/theo dõi: Mã, Tên, Sàn/Ngành, 1Y PD, Z″, M-Score, F-Score, Checkbox so sánh)
8. `PinnedDataTable` (Cột chỉ tiêu ghim trái `138px`, cột số tối thiểu `72px` hiển thị ~2,5–3 kỳ trên màn `375pt` kèm bóng đổ mép phải biểu thị còn dữ liệu, dùng một trục cuộn ngang duy nhất trên bảng 685 dòng S06, gắn nhãn `TT99` theo metadata backend)
9. `SegmentedTabs` & `ScrollablePillTabs` (6 tab Hồ sơ DN, 3 bảng BCTC, 3 tab Phương pháp)
10. `ShapWaterfallBar` (Thanh 2 chiều từ trục 0: đỏ sang phải = tăng rủi ro, xanh sang trái = giảm rủi ro)
11. `PentagonRadarSvg` (Ngũ giác 5 trụ cột + đường nét đứt trung vị ngành, hỗ trợ chồng 2–5 mã ở màn So sánh)
12. `RedFlagAccordionRow` (Mức độ `CRITICAL/HIGH/MEDIUM`, mã `RF_xx`, bằng chứng, công thức chạm mở `SourceDrawer`)
13. `BottomSheet` (3 nấc `peek 36% / half 58% / full 92%`, tay nắm kéo, backdrop scrim, đóng khi vuốt xuống)
14. `SourceLineageDrawer` (Công thức chuẩn, tử số/mẫu số, mã hồ sơ gốc, trạng thái kiểm toán, SHA-256)
15. `Button` (`Primary`, `Secondary`, `Ghost`, `Destructive`) × 5 trạng thái (`Default / Pressed / Focus / Disabled / Loading`)
16. `FormField` (Text, Password toggle, ô dán mã đặt lại mật khẩu 43 ký tự + tự điền Universal Link, Slider kịch bản sốc có ô nhập trực tiếp, Checkbox PDPL 2 mục đích)
17. `SystemStateBlock` (`SkeletonShimmer`, `EmptyState`, `ErrorRetry`, `OfflineStaleBanner`, `PermissionGate`, `TT99WarningBanner`)
18. `ToastSnackbar` & `DestructiveConfirmDialog`

---

## 7. Chuyển động, Phản hồi xúc giác & Cử chỉ (`Motion & Gestures`)

**Luận điểm chuyển động (Operate Mode):** Nhanh, gọn, có mục đích định hướng không gian, **không có độ nảy thừa (zero playful bounce)**, thoát luôn nhanh hơn vào (~65–75% thời lượng), và có thể ngắt giữa chừng (interruptible) ngay khi người dùng chạm tiếp.

- **Đường cong chuẩn:** `--ease-out-expo: cubic-bezier(0.22, 1, 0.36, 1)` (đồng nhất với `frontend/src/app/globals.css`). Thoát dùng `cubic-bezier(0.4, 0, 1, 1)`.
- **Thuộc tính được phép animate:** Chỉ dùng `transform` và `opacity` (GPU-composited, 60/120fps). Ngoại lệ duy nhất là `background-color` cho hiệu ứng chớp đổi số liệu (`flash-up` / `flash-down` `650ms`).
- **Quy tắc chống xung đột cử chỉ (Gesture Conflict Prevention):**
  - Màn hình có **Bảng BCTC cuộn ngang** hoặc **Biểu đồ thanh trượt ngang**: vùng vuốt quay lại từ mép trái (`edge-swipe back` trên iOS) giữ dải an toàn `20px` sát mép màn hình; phối hợp bằng `Gesture.Native()` với `activeOffsetX([-15, 15])` / `failOffsetY([-10, 10])` để không đánh nhau với quán tính cuộn gốc hay cử chỉ vuốt quay lại.
  - **Bottom Sheet có nội dung cuộn:** Chỉ kích hoạt kéo đóng Sheet khi vị trí cuộn bên trong ở đỉnh (`scrollTop === 0`).
- **Giảm chuyển động (`prefers-reduced-motion: reduce`):** Tắt toàn bộ chuyển động trượt không gian và dải quét shimmer; giữ nguyên đổi màu/độ mờ tức thì (`0.01ms`) để không mất tín hiệu cập nhật trạng thái.

---

## 8. Tuân thủ Pháp lý, Trợ năng & Các điều cấm kỵ

- **Rào chắn ngôn ngữ pháp lý (Zero-Violation Gate):**
  - **CẤM TUYỆT ĐỐI** xuất hiện trong toàn bộ UI, tooltip, thông báo đẩy hay tài liệu hướng dẫn bất kỳ nhãn xếp hạng tổ chức độc quyền nào thuộc phạm vi điều chỉnh của NĐ 88/2014/NĐ-CP hoặc lời khuyên giao dịch cổ phiếu theo Luật CK 56/2024/QH15 (kiểm tra tự động bởi `scripts/check_constraints.py`).
  - **BẮT BUỘC SỬ DỤNG:** `Nhóm cảnh báo rủi ro tài chính định lượng (R1–R5)`, `Xác suất kiệt quệ 1 năm (1Y PD)`, kèm chân trang miễn trừ trách nhiệm theo NĐ 88/2014/NĐ-CP và Luật CK 56/2024/QH15.
- **Bảo vệ Dữ liệu Cá nhân (Luật PDPL 91/2025/QH15):** Màn hình Đăng ký và Tài khoản bắt buộc có ô đồng ý tách bạch đúng 2 mục đích hiện hành (`ACCOUNT_CORE`, `ALERT_NOTIFICATIONS`), lịch sử phiên đăng nhập, nút xuất dữ liệu cá nhân dạng JSON đầy đủ (`GET /api/v3/auth/me/export`) và quy trình xác nhận 2 bước khi xóa tài khoản (gửi mật khẩu qua header `X-Confirm-Password`). Mọi quyền đẩy thông báo OS chỉ xin sau khi người dùng chủ động bật ở `S18`.
- **Các mẫu thiết kế bị cấm (Craft Floor):**
  - Không dùng nhãn mở đầu (eyebrow/kicker) chữ in hoa trải rộng phía trên tiêu đề.
  - Không dùng thanh màu nhấn dọc một bên (`border-left`) gắn lên thẻ bo góc.
  - Không dùng emoji làm biểu tượng điều hướng hoặc trạng thái (100% SVG nét đồng nhất `1.8px`).
  - Không dùng chữ chuyển sắc (gradient text) hoặc bóng phát sáng màu trên Dark Mode.
