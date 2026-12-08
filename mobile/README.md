# FinIntel Mobile — Ứng dụng Di động (Expo SDK 58)

[⬅ Quay lại README gốc](../README.md) · [Backend & Lakehouse](../src/README.md) · [Web Frontend](../frontend/README.md)

Thư mục `mobile/` là ứng dụng di động iOS/Android của FinIntel phát triển bằng **Expo SDK 58**, **React Native 0.88**, **Expo Router** và **React Native Skia**, đồng bộ dữ liệu, danh mục theo dõi, cảnh báo đẩy và luồng phê duyệt HITL với hệ thống FinIntel.

---

## Tính năng & Ngăn xếp công nghệ

| Thành phần | Thư viện / Phiên bản | Vai trò |
|---|---|---|
| Nền tảng & Điều hướng | `expo@~58.1.1`, `expo-router@~58.0.34`, `react-native@0.88.1` | File-based routing (5 tab chính + màn hình chi tiết + Deep Link `/investigations/[runId]`) |
| Đồ thị hiệu năng cao | `@shopify/react-native-skia@2.14.0`, `react-native-reanimated@4.7` | Vẽ biểu đồ phân tán, xu hướng rủi ro và thác nước mượt trên GPU |
| Danh sách & Cache | `@shopify/flash-list@2`, `@tanstack/react-query@5`, `expo-sqlite` | Cuộn mượt danh sách 525+ doanh nghiệp, lưu cache ngoại tuyến |
| Bảo mật & Tiện ích gốc | `expo-secure-store`, `expo-local-authentication`, `expo-notifications`, `expo-print`, `expo-document-picker` | Lưu phiên an toàn, mở khóa sinh trắc học (Face ID / Vân tay), thông báo đẩy PDPL, xuất PDF Tear-Sheet, tải tệp Excel VAS |
| Kiểm thử | `jest-expo@~58.0.16`, `@testing-library/react-native@14` | 29 bộ kiểm thử (245+ unit tests) |

---

## Bản đồ màn hình (`mobile/app/`)

> Xem trọn bộ ảnh chụp 15 màn hình Mobile thực tế tại mục **[Giao diện thực tế (Web & Mobile)](../README.md#giao-diện-thực-tế-web--mobile)** trong README gốc, hoặc mở nhanh xem trước ngay bên dưới.

<details>
<summary><b>📱 Mở xem 4 màn hình Mobile tiêu biểu (Tổng quan · Hồ sơ FPT · Điều tra HITL · Stress-Test)</b></summary>

<br/>

<table>
  <tr>
    <td width="25%" align="center"><img src="../assets/readme/screens/mobile/mob_01_overview.png" alt="Mobile Tổng quan" /><br/><sub><b>Tổng quan</b></sub></td>
    <td width="25%" align="center"><img src="../assets/readme/screens/mobile/mob_04_company_FPT_p1.png" alt="Mobile Hồ sơ FPT" /><br/><sub><b>Hồ sơ FPT</b></sub></td>
    <td width="25%" align="center"><img src="../assets/readme/screens/mobile/mob_10_forensic_agent_hitl_p2.png" alt="Mobile Duyệt HITL" /><br/><sub><b>Duyệt HITL</b></sub></td>
    <td width="25%" align="center"><img src="../assets/readme/screens/mobile/mob_07_stress_test.png" alt="Mobile Stress-Test" /><br/><sub><b>Stress-Test</b></sub></td>
  </tr>
</table>

</details>

```text
mobile/app/
├── (tabs)/
│   ├── index.tsx              # Tổng quan thị trường & bản đồ rủi ro ngành
│   ├── screener.tsx           # Sàng lọc doanh nghiệp (Danh sách & Biểu đồ phân tán Skia)
│   ├── watchlist.tsx          # Danh mục theo dõi đồng bộ Web ↔ Mobile
│   ├── company-entry.tsx      # Tra cứu nhanh mã chứng khoán
│   └── more.tsx               # Menu mở rộng (Cảnh báo, Stress-Test, So sánh, Phương pháp luận...)
├── companies/[ticker]/
│   ├── index.tsx              # Hồ sơ doanh nghiệp đầy đủ trên di động
│   └── tear-sheet.tsx         # Báo cáo tóm tắt 1 trang & nút xuất PDF / XLSX
├── investigations/[runId].tsx # Hồ sơ Tác nhân Điều tra V4 & màn hình phê duyệt HITL
├── alerts/index.tsx           # Hộp thư cảnh báo sớm & cài đặt Push theo đồng thuận PDPL
├── compare.tsx                # So sánh đa doanh nghiệp
├── stress-test.tsx            # Mô phỏng Stress-Test IMF (ưu tiên hiển thị kết quả trước)
├── private-scoring.tsx        # Chấm điểm doanh nghiệp tư nhân từ tệp Excel VAS
├── ops/qa.tsx                 # Quản trị hàng đợi QA & phiếu chuyển cấp từ AI Agent
├── profile.tsx                # Hồ sơ cá nhân, quyền đồng thuận PDPL, xuất JSON / xóa tài khoản
├── methodology.tsx            # Thẻ mô hình ML & giới hạn phương pháp
└── (auth)/                    # Đăng nhập, đăng ký, khôi phục mật khẩu & mở khóa sinh trắc học
```

---

## Chạy ứng dụng ở Local

### 1. Cài đặt gói phụ thuộc

```bash
cd mobile
npm ci
```

### 2. Trỏ địa chỉ Backend API

Ứng dụng đọc biến `EXPO_PUBLIC_API_BASE_URL` (có thể tạo tệp `mobile/.env.local` hoặc truyền trực tiếp khi khởi chạy):

| Môi trường chạy | Giá trị `EXPO_PUBLIC_API_BASE_URL` khuyến nghị |
|---|---|
| Web preview (`expo start --web`) hoặc iOS Simulator | `http://localhost` *(khi chạy Docker Compose)* hoặc `http://127.0.0.1:8000` |
| Android Emulator | `http://10.0.2.2` hoặc `http://10.0.2.2:8000` |
| Điện thoại thật cùng mạng Wi-Fi | `http://<IP-LAN-may-tinh>` (ví dụ `http://192.168.1.15`) |
| Kết nối API Production | URL HTTPS công khai của backend |

### 3. Khởi chạy Expo

```bash
# Mở Metro bundler (quét QR hoặc chọn iOS / Android / Web)
npm start

# Hoặc chạy trực tiếp từng nền tảng
npm run android
npm run ios
npm run web
```

---

## Kiểm thử & Đồng bộ Design Tokens

```bash
# Kiểm tra lint & kiểu TypeScript
npm run lint
npm run typecheck

# Chạy toàn bộ bộ kiểm thử Jest
npm test -- --watchAll=false

# Kiểm tra đồng bộ bảng màu & design tokens với frontend
npm run sync-tokens:check

# Xuất bản thử nghiệm web bundle
npm run export:web
```
