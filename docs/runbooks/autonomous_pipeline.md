# Sổ Tay Trực Chiến Hệ Thống Tự Trị FinIntel V2.0 (`docs/runbooks/autonomous_pipeline.md`)

> Tài liệu vận hành chuẩn giúp kỹ sư trực chiến trả lời **3 câu hỏi sống còn trong `< 30` giây**:
> 1. Luồng thu thập tự động đang sống, bị chặn rate-limit (`429`) hay bị treo `dagster-daemon`?
> 2. Snapshot đang phục vụ trên UI (`X-Snapshot-ID`) trễ bao nhiêu giờ so với kỳ công bố BCTC/giá EOD gần nhất và có bị lệch con trỏ `state.sqlite` ↔ `PostgreSQL` không?
> 3. Tỷ lệ doanh nghiệp bị cách ly ở `QG1/QG2` hoặc lệch số liệu chéo `FHSC ↔ Vietcap IQ` trong kỳ chạy vừa qua là bao nhiêu?

---

## Nghiệm thu từ kho trống với một mã

Chạy trong bản triển khai kiểm thử với `FHSC_API_KEY` đã cấp và một thư mục dữ liệu mới. Docker thường áp dụng `FININTEL_APP_PG_DSN` và migration trước khi khởi động API và daemon. Cấu hình `FININTEL_BCTC_FEED_URL` nếu đã có nguồn feed công bố đã xác minh. Lịch quét mặc định chạy mỗi 30 phút. Đặt `FININTEL_INGEST_CRON` nhanh hơn khi chạy riêng nhóm một mã để quan sát đủ một chu kỳ trong thời gian ngắn.

Ví dụ trên PowerShell tại thư mục repo, sau khi cài dependency và khai báo khóa nguồn:

```powershell
$env:FININTEL_DATA_ROOT = Join-Path (Get-Location) "data/live-pilot-$([guid]::NewGuid().ToString('N'))"
$env:DAGSTER_HOME = Join-Path $env:FININTEL_DATA_ROOT 'instance'
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$env:FININTEL_INGEST_CRON = '*/1 * * * *'
New-Item -ItemType Directory -Path $env:DAGSTER_HOME -Force | Out-Null
Set-Content -LiteralPath (Join-Path $env:DAGSTER_HOME 'dagster.yaml') -Value @('telemetry:', '  enabled: false')
$pilotTickers = Join-Path $env:FININTEL_DATA_ROOT 'tickers.yaml'
Set-Content -LiteralPath $pilotTickers -Value 'tickers: [FPT]'
uv run --no-sync python -m finintel.orchestration.resources --universe-tickers-path $pilotTickers
uv run --no-sync dagster-daemon run -m finintel.orchestration.definitions
```

Giữ cùng `FININTEL_DATA_ROOT` khi chạy API. Xác nhận lần chạy đầu do `seasonal_ingestion_schedule` tạo, lần publish do `downstream_publish_sensor` tạo, và `GET /api/v1/companies/FPT/profile` cùng ba loại `/api/v2/companies/FPT/statements` trả dữ liệu trên cùng phiên bản. Nếu kho không có thay đổi mới hoặc chưa xử lý sau lần quét kế tiếp, ID phục vụ phải giữ nguyên.

Kiểm tra thêm `archive_revision` trong materialization `raw_fhsc_filings` nếu lần quét trước bị ngắt. Kho raw tăng giá trị này trong cùng giao dịch với thay đổi hồ sơ. Lần quét hoàn tất có thể yêu cầu xuất bản khi nhận một revision chưa xử lý, kể cả khi lượt đó lấy được 0 hồ sơ mới.

Đặt `FININTEL_ALERT_DELIVERY_ENABLED=true` trên daemon khi đã sẵn sàng nhận thông báo. Sensor lấy các lần publish tiếp theo kể từ thời điểm bật và dùng app database để lưu sự kiện, áp dụng đăng ký nhận và quyền đồng ý của người dùng.

---

## 1. `DaemonHeartbeatStale` — Tiến trình `dagster-daemon` ngừng gửi nhịp tim quá 180 giây

- **Triệu chứng:** Cảnh báo `DaemonHeartbeatStale` bật đỏ hoặc lịch quét `seasonal_ingestion_schedule` (`30m`) / `bctc_disclosure_feed_sensor` (`15m`) không sinh tick mới quá `45` phút; chỉ số `finintel_snapshot_freshness_age_seconds{port="bctc_snapshot"}` tăng đơn điệu.
- **Lệnh kiểm tra (`< 30s`):**
  ```powershell
  docker compose ps dagster-daemon dagster-webserver
  docker compose exec dagster-daemon dagster-daemon liveness-check
  docker compose logs --tail=80 dagster-daemon
  ```
- **Hành động khắc phục:** Kiểm tra kết nối `dagster_state` trên PostgreSQL và dung lượng ổ đĩa chứa `FININTEL_DATA_ROOT`; khởi động lại dịch vụ bằng `docker compose restart dagster-daemon`, sau đó xác nhận `configure_concurrency_pools` vẫn giữ `fhsc_api_pool=1`, `public_disclosure_pool=3`, `pipeline_write_pool=1`.

---

## 2. `ProviderRateLimitCircuitOpen` — Nhà cung cấp dữ liệu trả HTTP `429` / bảo trì hoặc mở cầu chì hạn ngạch

- **Triệu chứng:** Tốc độ tăng `rate(finintel_ingestion_requests_total{outcome="rate_limited"}[15m]) > 0` hoặc khóa `fhsc_cooldown:api.fiinquant.vn` xuất hiện trong bảng trạng thái điều phối; tiến trình thu thập tạm ngưng gọi mạng.
- **Lệnh kiểm tra (`< 30s`):**
  ```powershell
  uv run --no-sync python -c "import sqlite3, os, time; p = os.environ.get('FININTEL_DATA_ROOT', 'data') + '/metadata/state.sqlite'; c = sqlite3.connect(p); print('Now:', time.time(), 'Pacing:', c.execute('SELECT host, next_allowed_at_epoch FROM provider_rate_limits').fetchall())"
  curl -s http://127.0.0.1:8000/metrics | Select-String "finintel_ingestion_requests_total"
  ```
- **Hành động khắc phục:** **Không** xóa khóa `provider_rate_limits` để ép gọi lại khi máy chủ nguồn đang bảo trì hoặc khóa IP; xác nhận không có script CLI ngoài luồng chạy song song không đi qua `acquire_host_pacing_slot()` (`min_interval >= 1.75s` cho FHSC), chờ hết thời gian cooldown tự động và để Vietcap IQ / dữ liệu đã lưu trong kho CAS tiếp tục phục vụ snapshot hiện hành.

---

## 3. `QualityGateCircuitBreakerTripped` — Cổng chất lượng `QG1`/`QG2` chặn xuất bản snapshot mới

- **Triệu chứng:** `finintel_wap_publish_total{outcome="quarantined"}` tăng hoặc `CriticalDataQualityError` xuất hiện trong log `entry_point="dagster_sensor"` (`max_critical_issuer_ratio` vượt ngưỡng hoặc phát hiện `orphan filing_id` ở `QG2`); `downstream_publish_sensor` dừng thử lại sau `3` lần cho cùng `upstream_key`.
- **Lệnh kiểm tra (`< 30s`):**
  ```powershell
  uv run --no-sync python -m finintel.pipeline.cli health
  curl -s http://127.0.0.1:8000/metrics | Select-String "finintel_provider_discrepancy_total|finintel_wap_publish_total"
  ```
- **Hành động khắc phục:** Kiểm tra bảng `audit_quarantine` và các mã có `CROSS_PROVIDER_DISCREPANCY_WARN` (`delta > 0.5%` giữa `FHSC` và `Vietcap IQ`) trong thư mục staging của kỳ chạy lỗi; UI vẫn an toàn phục vụ snapshot `ACTIVE` liền trước. Sau khi khoanh vùng hồ sơ lỗi chuẩn mực kế toán VAS hoặc cập nhật quy tắc chuẩn hóa, phát hành kỳ chạy mới với `upstream_key` mới.

---

## 4. `ServingPointerSplitBrain` — Lệch con trỏ snapshot giữa `state.sqlite` và PostgreSQL `finintel_serving_pointer`

- **Triệu chứng:** Header `X-Snapshot-ID` trả về từ `/api/v1/snapshot/overview` khác với `active_snapshot_id` trong `state.sqlite`, hoặc `reconcile_unpromoted_snapshots()` cảnh báo có phiên bản DuckLake đã ghi trên đĩa nhưng chưa được đồng bộ lên PostgreSQL.
- **Lệnh kiểm tra (`< 30s`):**
  ```powershell
  curl -i -s http://127.0.0.1:8000/health/ready
  uv run --no-sync python -c "import sqlite3, os; p = os.environ.get('FININTEL_DATA_ROOT', 'data') + '/metadata/state.sqlite'; c = sqlite3.connect(p); print(c.execute('SELECT snapshot_id, run_id, published_at FROM active_snapshot').fetchall())"
  ```
- **Hành động khắc phục:** Đảm bảo `FININTEL_DATA_ROOT` giống hệt nhau giữa container `api`, `dagster-daemon` và môi trường CLI; kích hoạt hàm đồng bộ tiến một chiều (`forward-only` theo `ducklake_version` cao nhất đã vượt `QG2`) để upsert lại `finintel_serving_pointer` trên PostgreSQL và làm sạch khóa đệm Valkey tương ứng.
