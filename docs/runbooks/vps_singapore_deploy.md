# Hướng dẫn Deploy FinIntel Tách Lớp: Vercel Singapore (`sin1`) + VPS Singapore

Kiến trúc này giải quyết triệt để độ trễ 23–52 giây khi chuyển tab bằng cách:
1. Đặt **Frontend Next.js 16** trên **Vercel Singapore (`sin1`)** (đã ghim cứng trong `frontend/vercel.json`) — bỏ vòng định tuyến qua Mỹ (`iad1`).
2. Đặt **Backend API + PostgreSQL 16 + Valkey 8 + Caddy 2 HTTPS + dữ liệu SSD cục bộ (~935 MB)** trên **1 VPS Ubuntu tại Singapore** (`docker-compose.vps-api.yml`).
3. Bật sẵn toàn bộ tối ưu mới trong codebase: **L1 RAM Cache + Hash Index**, **5 bộ đệm L1B mở rộng**, **Valkey L2 Cache**, **Startup Background Pre-Warm**, **Hover/Idle Tab Prefetch**, **30 phút React Query `gcTime`**, và **Edge Cache `s-maxage=3600`**.

---

## Phần 1 — Chọn VPS Singapore miễn phí phù hợp sinh viên ĐATN (không cần Azure for Students)

| Lựa chọn | Chi phí & Điều kiện | Cấu hình tại Singapore | Phù hợp nhất khi |
|---|---|---|---|
| **Cách A (Đã kiểm chứng Production — Đang chạy)** | **AWS Lightsail Singapore (`ap-southeast-1a`)** — gói `\$12/tháng` (được trừ vào Free Credits tài khoản AWS mới) | **2 vCPU, 2 GB RAM (+ 3 GB swap), 60 GB SSD**, 3 TB transfer, Static IP miễn phí khi gắn máy | Triển khai nhanh trong 5 phút, độ trễ từ VN ~67–92 ms, chạy trọn Postgres + Valkey + API + Caddy HTTPS + dữ liệu SSD cục bộ ổn định 24/7. |
| **Cách B (Miễn phí dài hạn)** | **Oracle Cloud (OCI) Always Free** — \$0 vĩnh viễn (cần thẻ Visa/MasterCard debit VN để xác minh 0đ, không trừ tiền) | **2 OCPU ARM Ampere, 12 GB RAM, 200 GB SSD**, 10 TB egress/tháng | Muốn chạy 24/7 dài hạn, dư RAM chạy cả Postgres + Valkey + API + Dagster. *Mẹo tránh lỗi "Out of Capacity" ở Singapore:* nâng cấp tài khoản lên PAYG (vẫn miễn phí 100% nếu chỉ tạo đúng trong hạn mức Always Free). |
| **Cách C (Thay thế 90 ngày)** | **Google Cloud Free Trial** — tặng **\$300 trong 90 ngày**, tự động dừng không trừ tiền sau khi hết hạn | VM `e2-medium` (**2 vCPU, 4 GB RAM, 30 GB SSD**) tại `asia-southeast1` (Singapore) — tốn ~\$30/tháng trong quỹ \$300 | Dự phòng nếu muốn dùng quỹ Free Trial 90 ngày tại Singapore. |

---

## Phần 2 — Tạo & cấu hình mạng VPS Singapore (AWS Lightsail / OCI / GCP)

1. Tạo máy ảo **Ubuntu 24.04 LTS** (hoặc 22.04 LTS) tại region **Singapore**:
   - **AWS Lightsail:** Region `Singapore (ap-southeast-1)`, OS Only `Ubuntu 24.04 LTS`, gói `2 GB RAM / 2 vCPUs / 60 GB SSD`, gắn 1 **Static IP**, vào tab **Networking → IPv4 Firewall** mở thêm TCP `80`, TCP `443`, UDP `443` (bên cạnh TCP `22`). Tạo thêm 3 GiB `/swapfile` (`vm.swappiness=20`) để tránh OOM khi build Docker.
   - **OCI:** Shape `VM.Standard.A1.Flex` (`2 OCPU`, `12 GB RAM`, `50 GB` boot volume). Vào **VCN → Security Lists → Ingress Rules** mở TCP `80`, TCP `443`, UDP `443` từ `0.0.0.0/0`. Trên Ubuntu của OCI, mở thêm iptables nếu có:
     ```bash
     sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
     sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
     sudo netfilter-persistent save || true
     ```
   - **GCP:** Compute Engine → Create Instance → Region `asia-southeast1` (Singapore), Machine `e2-medium` (2 vCPU, 4 GB RAM), Disk 30 GB Balanced SSD, tick chọn **Allow HTTP traffic** và **Allow HTTPS traffic**.
2. Trỏ DNS tên miền phụ API (ví dụ `api.finintel.yourdomain.com`) về IP public của VPS (nếu dùng Cloudflare DNS, để **DNS Only** lần đầu để Caddy cấp chứng chỉ Let's Encrypt, sau đó có thể bật **Proxied (đám mây cam)** và thêm Cache Rule cho `/api/v1/*`, `/api/v2/*`).
   - *Không có tên miền riêng?* Bạn có thể dùng tên miền miễn phí `nip.io` (ví dụ `api.<VPS_IP>.nip.io`) — Caddy sẽ tự cấp HTTPS hợp lệ cho `api.<VPS_IP>.nip.io`!

---

## Phần 3 — Đồng bộ dữ liệu thật (685 DN + Giá EOD + Pháp lý) từ máy local lên VPS

> [!IMPORTANT]
> Bước này đảm bảo cả **39 tỷ số + ML/SHAP** lẫn **biểu đồ Giá & Định giá PIT (`market-overlay`)** đều có dữ liệu đầy đủ 100% trên ổ SSD cục bộ của VPS (không bị rỗng `price_series: []` như container ephemeral).

1. **Xuất 3 database PostgreSQL đang chạy từ cụm Docker local (Windows PowerShell):**
   ```powershell
   docker compose exec -T api uv run --no-sync python scripts/backup_to_r2.py --local-only --output-dir /tmp/vps_seed_backup
   docker compose cp api:/tmp/vps_seed_backup ./vps_seed_backup
   ```
2. **SSH vào VPS, clone repo và tạo thư mục dữ liệu:**
   ```bash
   git clone https://github.com/TienDattttt/financial-intelligence.git ~/financial-intelligence
   mkdir -p ~/finintel-data/lakehouse ~/finintel-data/market_prices ~/finintel-data/regulatory_ledger ~/finintel-data/bonds
   ```
3. **Upload bộ dữ liệu tối ưu (~935 MB) + bản dump Postgres từ máy local lên VPS:**
   ```powershell
   scp -r ./data/lakehouse/*           ubuntu@<VPS_IP>:~/finintel-data/lakehouse/
   scp -r ./data/market_prices/*       ubuntu@<VPS_IP>:~/finintel-data/market_prices/
   scp -r ./data/regulatory_ledger/*   ubuntu@<VPS_IP>:~/finintel-data/regulatory_ledger/
   scp -r ./vps_seed_backup/*          ubuntu@<VPS_IP>:~/vps_seed_backup/
   ```
   *(Lưu ý: nếu có thư mục `data/bonds`, copy thêm tương tự.)*

---

## Phần 4 — Khởi chạy Backend trên VPS bằng 1 lệnh

1. Trên VPS, tạo tệp `~/financial-intelligence/.env.vps` (KHÔNG commit lên git):
   ```dotenv
   FININTEL_PG_USER=finintel
   # Tạo mật khẩu hex an toàn không chứa ký tự đặc biệt URI: openssl rand -hex 24
   FININTEL_PG_PASSWORD=<THAY_BANG_HEX_48_KY_TU>

   FININTEL_API_DOMAIN=api.<VPS_IP>.nip.io
   FININTEL_APP_PUBLIC_URL=https://<TEN-DU-AN>.vercel.app
   FININTEL_CORS_ORIGINS=https://<TEN-DU-AN>.vercel.app
   FININTEL_HOST_DATA_ROOT=/home/ubuntu/finintel-data

   # Tối ưu hiệu năng phục vụ demo hội đồng
   FININTEL_WORKERS=2
   FININTEL_DUCKDB_THREADS=2
   FININTEL_DUCKDB_MEMORY_LIMIT=1GB
   FININTEL_STARTUP_PREWARM=1
   FININTEL_PREWARM_TICKERS=FPT,HPG,VNM,MWG,GAS
   FININTEL_PUBLIC_EDGE_CACHE_SECONDS=3600
   FININTEL_OBJECT_STORE_BACKEND=local
   ```
2. Khởi chạy Postgres trước để nạp dữ liệu catalog (lần đầu duy nhất):
   ```bash
   cd ~/financial-intelligence
   docker compose -f docker-compose.vps-api.yml --env-file .env.vps up -d postgres
   # Chờ postgres healthy (~5s), sau đó restore 3 DB từ ~/vps_seed_backup/<timestamp>/:
   DUMP_DIR=$(ls -td ~/vps_seed_backup/*/ | head -n 1)
   for db in ducklake_catalog dagster_state finintel_app; do
     docker compose -f docker-compose.vps-api.yml --env-file .env.vps exec -T postgres \
       pg_restore --clean --if-exists --no-owner --no-privileges -U finintel -d "$db" < "${DUMP_DIR}${db}.dump"
   done
   ```
3. Chạy script bootstrap + build + verify + pre-warm tự động:
   ```bash
   chmod +x scripts/deploy_vps.sh
   ./scripts/deploy_vps.sh --env-file .env.vps --require-market-overlay --max-p95-ms 250
   ```
   Script sẽ tự động kiểm tra `/health/ready`, xác nhận `cache_enabled: true`, xác nhận Caddy chặn `/metrics` (`403`), pre-warm toàn bộ 5 mã tiêu biểu và báo cáo độ trễ `p50 / p95 / max`.

---

## Phần 5 — Deploy Frontend Next.js 16 lên Vercel Singapore (`sin1`)

1. Vào [vercel.com](https://vercel.com) → **Add New Project** → chọn repo GitHub `TienDattttt/financial-intelligence`.
2. Cấu hình:
   - **Root Directory:** `frontend`
   - **Framework Preset:** `Next.js` (tự động đọc `frontend/vercel.json` với `"regions": ["sin1"]`)
   - **Environment Variables (Production & Preview):**
     - `FININTEL_API_ORIGIN` = `https://api.<VPS_IP>.nip.io` *(hoặc domain API riêng của bạn, không có dấu `/` ở cuối)*
3. Nhấn **Deploy**. Sau khi có URL Vercel chính thức (ví dụ `https://finintel-datn.vercel.app`), cập nhật lại `FININTEL_APP_PUBLIC_URL` và `FININTEL_CORS_ORIGINS` trong `.env.vps` trên VPS rồi chạy:
   ```bash
   ./scripts/deploy_vps.sh --env-file .env.vps --skip-pull --require-market-overlay
   ```

---

## Phần 6 — Tự động hóa CD & Rollback với GitHub Actions

Workflow `.github/workflows/cd-vps-vercel.yml` cho phép triển khai hoặc rollback an toàn ngay trên tab **Actions**:
- **Secrets cần thêm trong GitHub Repo → Settings → Secrets and variables → Actions:**
  - `FININTEL_VPS_HOST`, `FININTEL_VPS_USER`, `FININTEL_VPS_SSH_KEY`
  - `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID`
- **Variables tùy chọn:**
  - `FININTEL_API_PUBLIC_URL` (ví dụ `https://api.finintel.vn`)
  - `FININTEL_WEB_PUBLIC_URL` (ví dụ `https://finintel-datn.vercel.app`)
- **Rollback trong < 1 phút:** Chạy `CD Deploy` → nhập commit SHA ổn định trước đó vào ô `git_ref` (hoặc dùng `npx vercel rollback`).

---

## Phần 7 — Checklist 5 phút trước khi bước vào phòng bảo vệ ĐATN

Chạy 1 lệnh duy nhất từ laptop trước giờ demo để chắc chắn 100% cache ấm, độ trễ `< 300 ms` và biểu đồ giá PIT đầy đủ:

```powershell
uv run --no-sync python scripts/prewarm_demo.py `
  --base-url https://api.<VPS_IP>.nip.io `
  --tickers FPT,HPG,VNM,MWG,GAS,VCB,MSN `
  --max-p95-ms 400 `
  --require-cache `
  --require-market-overlay
```
