# FinIntel Web — Ứng dụng Phân tích Tài chính (Next.js 16)

[⬅ Quay lại README gốc](../README.md) · [Backend & Lakehouse](../src/README.md) · [Mobile App](../mobile/README.md)

Thư mục `frontend/` là giao diện web của FinIntel được xây dựng trên **Next.js 16 (App Router)**, **React 19**, **Tailwind CSS 4**, **ECharts 6** và **TanStack Query / Table**.

---

## Ngăn xếp công nghệ

| Thành phần | Thư viện / Phiên bản | Vai trò |
|---|---|---|
| Framework | `next@16.4.6`, `react@19.2.4` | App Router, Server/Client components, API proxy rewrite |
| Biểu đồ & Trực quan hóa | `echarts@6.0.0`, `lightweight-charts@5.3.0`, `@number-flow/react` | Bản đồ nhiệt ngành, biểu đồ phân tán Z'' vs PD, thác nước TreeSHAP, giá cổ phiếu EOD |
| Dữ liệu & Bảng biểu | `@tanstack/react-query@5.90`, `@tanstack/react-table@8.21`, `zod@4.1` | Quản lý cache bất đồng bộ, sắp xếp/lọc bảng đa điều kiện |
| Giao diện & Trợ năng | Tailwind CSS 4, `@base-ui/react`, `lucide-react` | Light/Dark Mode, kiểm chuẩn WCAG qua `@axe-core/playwright` |
| Kiểm thử | `vitest@4`, `@testing-library/react@16`, `@playwright/test@1.65` | 194+ unit test & kiểm thử E2E trình duyệt |

---

## Luồng kết nối dữ liệu Web ↔ Backend

<p align="center">
  <img src="../assets/readme/excalidraw-web-backend-flow.svg" alt="Sơ đồ Excalidraw Luồng kết nối dữ liệu Web Next.js 16 và Backend FastAPI" width="100%" />
</p>

Khi chạy cùng Docker Compose gốc, Caddy đứng trước điều hướng `/` vào Next.js và `/api/*` sang FastAPI cùng nguồn (same-origin), giúp cookie phiên `HttpOnly` + `SameSite` hoạt động an toàn.

> Xem trọn bộ ảnh chụp 22 màn hình Web thực tế tại mục **[Giao diện thực tế (Web & Mobile)](../README.md#giao-diện-thực-tế-web--mobile)** trong README gốc.

---

## Danh sách các màn hình & tuyến đường (`src/app/`)

| Tuyến đường | Chức năng chính |
|---|---|
| `/` | Tổng quan thị trường, KPI rủi ro, bản đồ nhiệt ngành ICB, phân bố vùng Altman Z'' |
| `/screener` | Sàng lọc đa điều kiện (bảng & biểu đồ phân tán Altman Z'' vs Xác suất kiệt quệ 1Y) |
| `/companies/[ticker]` | Hồ sơ doanh nghiệp 6 tab (Tổng quan, BCTC TT200/TT99, Tỷ số & DuPont, Cờ đỏ kế toán, ML/TreeSHAP, Nguồn & Từ điển) + **Ngăn kéo Tác nhân Điều tra V4 HITL** |
| `/companies/[ticker]/tear-sheet` | Báo cáo tóm tắt 1 trang chuẩn khổ in A4 |
| `/compare` | So sánh tối đa nhiều doanh nghiệp cùng lúc (xu hướng PD, 5 trụ cột, ma trận phân vị) |
| `/stress-test` | Mô phỏng cú sốc lãi suất/doanh thu/biên gộp theo khung IMF WP/15/216 |
| `/watchlist` | Danh mục theo dõi & ghi chú phân tích đồng bộ tài khoản |
| `/alerts` | Hộp thư cảnh báo sớm & liên kết kích hoạt Điều tra AI trực tiếp |
| `/private-scoring` | Tải tệp Excel BCTC VAS để chấm điểm và Stress-Test doanh nghiệp chưa niêm yết |
| `/developers` | Quản trị khóa B2B Open API & cấu hình Webhooks HMAC-SHA256 |
| `/methodology` | Phương pháp luận, thẻ mô hình ML, kiểm định Walk-Forward & giới hạn pháp lý |
| `/ops/qa` | Hàng đợi cách ly dữ liệu QA (`audit_quarantine`), nhật ký kiểm toán vận hành, tổng hợp HITL & phiếu leo thang từ AI Agent |
| `/investigations/[runId]` | Trang chi tiết Hồ sơ Điều tra Cảnh báo Sớm V4 (tương thích Universal Links / App Links `/investigations*`) |
| `/profile` | Quản lý phiên đăng nhập, công tắc đồng thuận PDPL tách mục đích, xuất JSON & xóa tài khoản |
| `/privacy`, `/account-deletion` | Trang công khai Chính sách Quyền riêng tư & Hướng dẫn Xóa tài khoản theo Luật PDPL 91/2025/QH15 |
| `/auth/login`, `/auth/register`, `/auth/reset-password` | Luồng xác thực tài khoản và khôi phục mật khẩu |

---

## Chạy môi trường phát triển Local

### 1. Cài đặt gói phụ thuộc

```bash
cd frontend
npm ci
```

### 2. Cấu hình biến môi trường (tùy chọn)

Tạo tệp `frontend/.env.local` nếu bạn muốn trỏ thẳng tới Backend API đang chạy ở cổng 8000 (mặc định Next.js dùng `http://127.0.0.1:8000` khi chạy dev):

```env
FININTEL_API_ORIGIN=http://127.0.0.1:8000
```

### 3. Khởi chạy Dev Server

```bash
npm run dev
```

Mở trình duyệt tại http://localhost:3000.

---

## Các lệnh kiểm tra & đồng bộ kiểu API

```bash
# Kiểm tra tổng hợp (ESLint + TypeScript + Next.js production build)
npm run check

# Chạy toàn bộ unit test (Vitest)
npm run test:unit

# Chạy kiểm thử E2E + trợ năng axe-core (cần stack đang chạy tại FININTEL_FRONTEND_URL)
npx playwright test

# Sinh lại định nghĩa TypeScript từ OpenAPI của Backend
npm run gen:api-types          # Khi Backend đang chạy ở 127.0.0.1:8000
npm run gen:api-types:offline  # Sinh offline không cần bật server
```
