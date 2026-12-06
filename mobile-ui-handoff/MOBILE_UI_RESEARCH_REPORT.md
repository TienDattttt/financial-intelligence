# Báo cáo Nghiên cứu UI/UX Mobile Tài chính & 5 Phương án Full 100% Tính năng Web cho FinIntel

> **Quyết định đã chốt:** **Phương án 01 · FinIntel Continuity** (5-Tab + Institutional Directory + Global Context Sheet + Command Search `⌘K`), đã được chuẩn hóa thành hệ thống thiết kế và bàn giao đầy đủ trong `mobile-ui-handoff/` và trên [Figma Design](https://www.figma.com/design/hjnIDpDzodAee0CYysXvF0).
> **Demo so sánh 5 phương án gốc:** `mobile-ui-demos/index.html`.

---

## 1. Nghiên cứu Chuyên sâu: Cách Các Super-App Tài chính Đưa 10–30+ Chức năng Desktop lên Mobile

| Nguồn & Ứng dụng tham chiếu | Bài toán UX phức tạp trên Mobile | Kiến trúc giải quyết được chứng minh hiệu quả |
|---|---|---|
| **Webull & TradingView Mobile** *(Trading Powerhouses)* | Vừa cần Watchlist, Markets, Charts, Screener, vừa cần công cụ nâng cao (Stress, Alerts, Replay) mà không vượt quá 5 nút thanh đáy | **5-Tab Center Action Dock** (nút trung tâm nổi bật bật kho công cụ Pro ngay vùng ngón cái) + **Contextual Toolbar** đổi theo màn hình phân tích. |
| **Bloomberg Mobile, Mercury & Ramp** *(Institutional Fintech)* | Hệ sinh thái 12+ phân hệ định chế đòi hỏi sự nhất quán tuyệt đối giữa Desktop Terminal và Mobile | **5-Tab chuẩn + Structured Directory Hub** (4–5 tuyến tần suất cao ở thanh đáy; mục cuối mở danh mục phân nhóm rõ ràng cho toàn bộ phân hệ chuyên sâu). |
| **Linear, Koyfin & Stripe Radar** *(Power-User / Risk)* | Chuyên viên rủi ro cần nhảy tức thì từ một cảnh báo sang bất kỳ mã CK hoặc công cụ phân tích nào trong `< 2` chạm | **3-Tab Tối giản + Thumb-Zone Command Launcher (`⌘K`)** nổi ngay trên thanh đáy để vừa tìm 685 mã vừa nhảy thẳng 11 phân hệ. |
| **Simply Wall St, Quartr, Seeking Alpha & Simplize** *(Research & Editorial)* | BCTC 3 bảng, chỉ số pháp y, phân rã DuPont và thuyết minh dài dễ gây ngợp trên màn hình nhỏ | **4-Tab Cụm nghiệp vụ + Dải phân nhánh đầu trang (Top Topic Sub-Ribbon)** kết hợp trực quan hóa Ngũ giác 5 trụ cột + chuyển đổi mượt giữa chế độ đọc và chế độ bảng. |
| **Copilot Money, Revolut, TCInvest + NN/g & UXCam 2025–2026** *(Native Hybrid-Shell)* | Cân bằng giữa độ sâu enterprise (> 10 module) với trải nghiệm ứng dụng bản địa Apple HIG / Material 3 | **Hybrid-Shell (4-Tab Bản địa + Bento App-Launcher Hub + Detent Bottom Sheets)**: kiến trúc mở rộng bền vững cho Enterprise Fintech. |
| **NN/g & Koyfin Mobile Tables / Heatmaps** | Bảng BCTC 4–8 kỳ, Sàng lọc đa cột và Bản đồ ngành Treemap bị vỡ khi thu nhỏ lên 375–390px | **Pinned First Column** (ghim cứng cột Khoản mục / Mã CK bên trái, vuốt ngang cột kỳ/chỉ số); **Sector Heatmap Grid** đảm bảo mỗi ô chạm `≥ 44–56px`; **Dual-View Toggle** (`Thẻ` · `Bảng ghim cột` · `Phân tán Scatter`). |

---

## 2. Kiểm kê 100% Độ phủ Chức năng Web → Mobile (11/11 Phân hệ + 6/6 Tab Hồ sơ DN)

| # | Phân hệ FinIntel Web | Tính năng đã ánh xạ đầy đủ lên Mobile |
|---|---|---|
| **0** | **Global Controls (`AppShell`)** | Bottom Sheet chọn **Phạm vi (`Hợp nhất / Công ty mẹ`) · Kỳ dữ liệu (`Q3/2026..FY2025`) · Độ tươi 3 tầng (`BCTC / EOD / Pháp lý`)**, Tìm kiếm nhanh `⌘K`, Chuông cảnh báo, Sáng/Tối. |
| **1** | **Tổng quan (`/`)** | 4 KPI rủi ro, **Bản đồ rủi ro ngành ICB (chạm lọc ngành)**, Danh sách suy giảm `R1–R5` + cầu nối `TT99`, Phân bố Altman Z″, Thanh tiếp nối Desktop. |
| **2** | **Sàng lọc DN (`/screener`)** | Presets lưu sẵn, **Bottom Sheet Bộ lọc đa tiêu chí**, 3 chế độ xem **`Thẻ DN` · `Bảng ghim cột NN/g` · `Biểu đồ phân tán Scatter`**, tick chọn đa mã sang So sánh. |
| **3** | **Hồ sơ DN (`/companies/[ticker]`)** | **Đủ 6 tab Web + Tear-Sheet + Formula Lineage Sheet:** ① `Tổng quan & Bond Wall` · ② `BCTC 3 bảng (KQKD/CĐKT/LCTT · Tỷ đ vs % · TT99)` · ③ `Tỷ số & Ngũ giác + DuPont + Peer Band` · ④ `Chất lượng LN (Core Earnings, Beneish 8, Piotroski 9, RF_01..10)` · ⑤ `Mô hình & SHAP + Merton DTD` · ⑥ `Nguồn BCTC & SHA-256`. |
| **4** | **Theo dõi (`/watchlist`)** | Nhiều danh sách Watchlist đồng bộ, **Ghi chú phân tích chỉnh sửa trực tiếp**, 1 chạm đẩy sang So sánh / Stress-Test. |
| **5** | **Cảnh báo (`/alerts`)** | 2 tab **`Hộp thư`** và **`Kênh & Quy tắc`** (Push, Email, Telegram, Webhook + **Test Webhook** + ngưỡng **Merton DTD**). |
| **6** | **So sánh (`/compare`)** | Chọn 2–5 mã linh hoạt, **Ngũ giác 5 trụ cột chồng lớp đa mã**, bảng đối chiếu **`Giá trị thực tế` vs `Phân vị`**. |
| **7** | **Kịch bản sốc (`/stress-test`)** | Chọn phạm vi **`Thị trường` · `Watchlist` · `1 DN`**, Presets sốc, thanh trượt trực tiếp, **Ghim Kịch bản A đối chiếu Kịch bản B**. |
| **8** | **Chấm điểm DN tư nhân (`/private-scoring`)** | Nạp BCTC Excel/CSV, **Kiểm định cân bằng QG1 (Tổng TS = Nợ + VCSH)**, chấm điểm Altman Z″ / Nhóm `R1–R5` / ICR / Cờ đỏ. |
| **9** | **Dữ liệu & Phương pháp (`/methodology`)** | Đủ 3 tab Web: **`Từ điển chỉ số`**, **`Model Card`** (Altman vs Logit vs XGBoost vs Merton), **`Cổng TT99/2025`**. |
| **10** | **Developers API (`/developers`)** | Quản lý **API Keys** (Tạo khóa mới / Thu hồi), hạn mức sử dụng, mã mẫu **`Python SDK` / `cURL`**. |
| **11** | **Tài khoản, PDPL & Ops QA (`/profile` · `/ops/qa`)** | Hồ sơ vai trò, Quota, Phiên đăng nhập Desktop + Mobile, **Quyền PDPL (Luật 91/2025/QH15)** và **Hàng đợi kiểm duyệt Ops QA** (`INTERNAL_OPS`). |

---

## 3. Ma trận Đánh giá 5 Kiến trúc Mobile

| Tiêu chí quyết định | 01 · Continuity *(Chốt)* | 02 · Command Cockpit | 03 · Editorial Dossier | 04 · Pro Terminal | 05 · Adaptive Native |
|---|:---:|:---:|:---:|:---:|:---:|
| **Đủ 100% tính năng Web (11 phân hệ + 6 tab DN)** | 5/5 | 5/5 | 5/5 | 5/5 | 5/5 |
| **Liền mạch Desktop ↔ Mobile** | 5/5 | 4/5 | 3/5 | 4/5 | 4/5 |
| **Tốc độ rà soát cảnh báo & cờ đỏ** | 4/5 | 5/5 | 3/5 | 4/5 | 4/5 |
| **Dễ hiểu với Stakeholder / Quản lý** | 4/5 | 4/5 | 5/5 | 3/5 | 5/5 |
| **Độ sâu định lượng (BCTC / Stress / Bảng)** | 4/5 | 5/5 | 4/5 | 5/5 | 4/5 |
| **Cảm giác Native & Công thái học ngón cái** | 4/5 | 5/5 | 4/5 | 4/5 | 5/5 |
| **Tốc độ & Chi phí triển khai** | 5/5 | 4/5 | 3/5 | 3/5 | 3/5 |
