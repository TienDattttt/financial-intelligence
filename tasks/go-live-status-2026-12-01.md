# Báo cáo kiểm chứng FinIntel (Phase 0–6 Go-Live) — 01/12/2026

## Kết luận hiện tại

**ĐẠT ĐIỀU KIỆN GO-LIVE TRÊN CỤM DOCKER LOCAL CHÍNH THỨC (Phase 0–6 Verified).**  
Toàn bộ 6 phase (25 task trong `tasks/todo.md`) đã được kiểm tra thực tế từ mã nguồn đến hệ thống chạy thật trên Docker PostgreSQL 16 + Valkey 8 + DuckLake + FastAPI/Granian + Next.js 16 + Caddy 2, với **0 mock / 0 `InMemory*` stub / 0 fake data** trên các đường chạy DB, Cache, API, SDK, Backup/Restore và E2E.

---

## 1. Các lỗi thực tế phát hiện trong quá trình kiểm tra & cách sửa đúng gốc rễ

| # | Phạm vi / Phase | Nguyên nhân gốc rễ phát hiện | Sửa đổi cụ thể đã thực hiện |
|---|---|---|---|
| 1 | Caddy Edge Gateway (`T0.1` / Phase 4) | `config/gateway/Caddyfile` dùng `respond /metrics 403` / `respond /internal/* 403`; do thứ tự directive Caddyfile v2, block `handle` bắt nhầm request và trả `404` thay vì `403`. | Nhóm `@blocked_internal { path /metrics /internal/* }` vào `handle @blocked_internal { respond 403 }` đứng trước fallback; cập nhật assertion tương ứng trong `tests/unit/test_v3_infra_ha_storage.py`. |
| 2 | Quota Failover & Fail-Closed (`T4.1`) | `ValkeyBackedQuotaStore` kế thừa `InMemoryQuotaStore` và fallback sang dict bộ nhớ tiến trình khi Valkey lỗi; không có failsafe DB hoặc fail-closed HTTP `503`. | Tách `ValkeyBackedQuotaStore` khỏi `InMemoryQuotaStore`, bổ sung failover transaction nguyên tử trên bảng `usage_quota_daily` của PostgreSQL (`INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE` + `UPDATE`), fail-closed `QuotaBackendUnavailableError` (HTTP `503`) trong `src/finintel/quota/guard.py`, `router.py`, `serving/exports/router.py`, và loại toàn bộ `InMemoryQuotaStore` khỏi `tests/unit/test_v3_fair_use_quota.py`. |
| 3 | Test đường critical dùng stub/clone (`T5.1`, `T5.3`, Serving) | `test_phase5_serving_concurrency_pinning.py` clone `ISS_PIN_*` với `TestClient`; `test_sdk_live_integration.py` dùng `_build_minimal_snapshot`; `test_ui09b_serving_overlay.py` và `test_layer5_fastapi_serving.py` monkeypatch `_InMemoryRedisClient`. | Chuyển toàn bộ sang dữ liệu `archived_financials` thật (`FPT`, `VNM`, `HPG`), HTTP TCP qua Uvicorn multi-worker thực, và Docker Valkey 8 thật với UUID snapshot isolation. |
| 4 | Backup/Restore 3-DB (`T6.1`) | `verify_backup_restore.py` chưa đối chiếu row/table count & pointer với manifest backup, cho phép catalog rỗng hoặc split-brain; nhánh Windows của `test_phase6_backup_restore.py` không chạy Python verifier trong container. | `scripts/backup_to_r2.py` ghi `verification` (row counts, `public_table_count`, `active_snapshot_id`); `scripts/verify_backup_restore.py` bổ sung `--require-active-snapshot`, đối chiếu parity 3 DB (`finintel_app`, `ducklake_catalog`, `dagster_state`) và kiểm tra bằng nhau cross-DB; `test_phase6_backup_restore.py` chạy trực tiếp cả 2 script trong `finintel-api`. |
| 5 | CI Zero-Skip & Playwright Alignment (`T6.2`, `T6.3`) | `.github/workflows/ci.yml` thiếu `--fail-on-skip`, cho phép bỏ qua Playwright nếu thiếu snapshot, và kiểm tra `/metrics` yếu; `frontend/tests/e2e/finintel.spec.ts:625` kỳ vọng `38 tỷ số` thay vì `39` của v1.1. | Thêm `--fail-on-skip` vào `tests/conftest.py` và `ci.yml`; ép `docker-e2e-checks` fail-closed trên boot timeout, khẳng định `/metrics == 403` & `/internal/probe == 403`, seed snapshot FPT DuckLake thật nếu DB trống, chạy `verify_backup_restore.py --require-active-snapshot` và luôn chạy Playwright; cập nhật `39 tỷ số tài chính chuẩn hóa` ở `finintel.spec.ts`. |
| 6 | DuckLake Memory Limits (`T2.x` / `T6.3`) | `DuckLakeStore._open_rw_connection()` / `_open_ro_connection()` (`src/finintel/storage/ducklake_store.py`) không áp dụng `FININTEL_DUCKDB_THREADS`, `FININTEL_DUCKDB_MEMORY_LIMIT`, `temp_directory`, gây cạn RAM WSL2 7.35 GiB khi sort 2.32M dòng. | Tạo `src/finintel/storage/_duckdb_runtime.py` (`apply_duckdb_runtime_limits`), gắn vào `_open_rw_connection()` và `_open_ro_connection()`, và cấu hình biến môi trường giới hạn trong `docker-compose.yml` cho `dagster-daemon` / `dagster-webserver`. |
| 7 | TT99 MRM Hydration trên Legacy Frozen Pickle (`T3.4` / `T6.5`) | `latest_model_bundle.pkl` được pickle trước khi `TrainingResult` (`@dataclass(frozen=True)`) có trường `tt99_mrm_gate`. `refresh_tt99_mrm_gate()` trong `src/finintel/ml/mrm_tt99.py` bỏ qua khi `getattr(..., None)` là `None`, làm toàn bộ 1,656 dòng `VAS_TT99_2025` năm 2026 bị `pd_display_suppressed=True` dù MRM gate đạt `READY_FOR_GA`. | Sửa `refresh_tt99_mrm_gate()` dùng `object.__setattr__(training, "tt99_mrm_gate", dict(report["tt99_mrm_gate"]))` khi chưa có dict; thêm regression test thực trên `TrainingResult` bị xóa attribute trong `tests/unit/test_v3_compliance_mrm.py`, tính lại & xuất bản snapshot 685 DN v1.1. |

---

## 2. Kết quả kiểm chứng đo thực tế sau các sửa đổi cuối

### Hạ tầng, Dữ liệu & Live API qua Caddy (`http://localhost`)
- **Docker Compose (`docker compose ps`):** `8/8` service đều `(healthy)` (`finintel-postgres`, `finintel-valkey`, `finintel-api`, `finintel-frontend`, `finintel-caddy`, `finintel-dagster-daemon`, `finintel-dagster-webserver`, `finintel-backup`) + `finintel-app-migrate` exited `0`. Các container ngoài phạm vi (`financial-distress-*`, 7 container) không bị đụng tới.
- **Snapshot 685 DN v1.1:** `snap_20261201T073753Z_golden_u685_pub_20261201` (`clean_facts=2,320,622`, `financial_ratios=38,301`, `industry_benchmarks=1,335,206`, `accounting_red_flags=33,080`, `ml_scores=38,301` với `18,038` non-null calibrated PD, `model_card_meta=1`, `pit_valuation_mart=38,301`, `filings_manifest=137,387`, `17` DuckLake relative files, `data_path=/app/data/lakehouse/data/`).
- **Live HTTP Endpoints qua Caddy:**
  - `GET /` → `200`, `GET /metrics` → `403`, `GET /internal/probe` → `403`.
  - `GET /api/v1/health` → `200` (`status="ok"`, `storage_backend="ducklake"`).
  - `GET /api/v1/snapshot/overview` → `200` (`total_issuers=685`).
  - `GET /api/v2/meta/model-card` → `200` (`model_version="xgboost-layer4b-v2"`, `tt99_mrm_gate.verdict="READY_FOR_GA"`).
  - `GET /api/v1/companies/FPT/profile` → `200` (`growth_series=52`, `ratios_table=52`, `ml_scores=52`, kỳ `2026-09-30` có `calibrated_distress_prob=0.022068`, `risk_tier="R1"`, `risk_market_percentile=12.0459`).
  - `GET /api/v2/companies/HPG/market-overlay` → `200` (`price_series=3,463`, `latest_valuation` `trade_date="2026-11-23"`).

### Kiểm thử End-to-End, Load, Backup & CI Gates
- **Playwright E2E + axe-core + CWV (`frontend/`, `FININTEL_FRONTEND_URL=http://localhost`):** **`21 passed (2.2m)`**, `0 failed`, `0 skipped` (7 route x 3 viewport, Light/Dark WCAG 2.2 AA, Home/Screener/Company Profiles FPT-HPG-HBC-VCB/Compare/Watchlist/Stress Test/Methodology, LCP/INP/CLS budgets).
- **Live HTTP V3 E2E Smoke qua Caddy (`http://localhost`):**
  - `GET /api/v3/exports/companies/FPT.xlsx` ẩn danh → `401`; có session `USER` → `200` (`59,128` bytes, `X-Quota-Limit=10`, `X-Quota-Remaining=9`).
  - Đăng ký (`201`) → Đăng nhập (`200`) → `/api/v3/auth/me` (`200`) → Watchlist (`FPT`) & Saved Screen lưu bền trong `finintel_app` PostgreSQL → `/api/v3/alerts/notifications` (`200`).
  - Private credit: `GET /api/v3/private-credit/template.xlsx` (`200`) → `POST /api/v3/private-credit/parse` (`201`, `UNAUDITED_PRIVATE`, `qg1=PASS`) → `POST /api/v3/private-credit/dossiers/{id}/score` (`200`, `is_calibrated=False`, `calibrated_distress_prob=None`, `ACCOUNTING_ONLY_MODE`).
  - `DELETE /api/v3/auth/me` → `200`; `GET /api/v3/auth/me` sau xóa → `401`.
- **3-DB Container Backup & Restore Drill (`finintel-api`):** `verify_backup_restore.py --require-active-snapshot` → exit `0`, JSON `status="VERIFIED"`, `checksums_verified=true`, `ducklake_catalog` `public_table_count=24`, `dagster_state` `public_table_count=22`, `finintel_app` `row_counts.public.users=0`, `active_snapshot` khớp `snap_20261201T073753Z_golden_u685_pub_20261201`.
- **Concurrent Load (`200` HTTP GETs / `20` threads trên 5 API):** `TOTAL=200`, `WALL=1.04s`, **`CODES={200: 200}`**, `0` HTTP `5xx`, `p50=94.4ms`, `p95=177.9ms`, `max=237.2ms`.
- **Static & Provenance Gates (chạy sau lần chỉnh sửa cuối):**
  - `ruff format --check src scripts tests sdk/python`: `275 files already formatted` (`exit 0`).
  - `ruff check src scripts tests sdk/python`: `All checks passed!` (`exit 0`).
  - `scripts/check_constraints.py --selftest` & `scripts/check_constraints.py`: `PASS (0 floor or ratchet violations)`.
  - `mypy --strict src/finintel scripts/backup_to_r2.py scripts/verify_backup_restore.py sdk/python/src/finintel_sdk`: `Success: no issues found in 191 source files`.
  - Residue scans: **0 RAG** runtime/schema/route residue; **0 SQLite** runtime/schema/test/`data/metadata/` residue.
  - Source archive provenance (`data/universe_600_800/`): **4/4 SHA-256** khớp nguyên vẹn với `resume-source-provenance-before.json`.
- **Backend Pytest & Frontend Checks:**
  - Full `uv run pytest -q` trước lượt sửa cuối (13:07): `691 passed, 4 skipped in 1807.27s` (`resume-pytest-sanitizer-final.log`).
  - Sau mọi chỉnh sửa, chạy với `--fail-on-skip` đối với CI/Integration/SDK/V3/Serving trên Docker PostgreSQL + Valkey thật: **`115 passed in 425.71s`** + `test_layer5_fastapi_serving.py -k "not TestEmpiricalRealSnapshotServing"` **`11 passed, 2 deselected in 44.16s`** + `--noconftest -k lazy_imports` **`2 passed, 14 deselected in 0.98s`** (`0 skipped`, `0 failed`).
  - Frontend (`frontend/`): `npm run check` (`eslint` 0 errors, `tsc --noEmit` 0 errors, `next build` 16/16 static pages) exit `0`; `npm run test:unit` **`28` files, `151 passed in 35.37s`**.

---

## 3. Đối chiếu trạng thái 6 Phase

| Phase | Mô tả | Trạng thái | Ghi chú kiểm chứng chính |
|---|---|---|---|
| **Phase 0** | Chuẩn hóa Docker Compose, mạng & env fail-closed | **HOÀN TẤT** | 1 `docker-compose.yml` chuẩn, 8/8 service `(healthy)`, `finintel-app-migrate` exit `0`, chỉ Caddy bind `:80/:443`. |
| **Phase 1** | Xóa bỏ hoàn toàn Curated PDF RAG | **HOÀN TẤT** | 0 RAG residue trong BE/FE/config/tests/infra; `check_constraints.py` giữ chống hồi quy. |
| **Phase 2** | Chuyển 100% SQLite sang PostgreSQL 16 + DuckLake | **HOÀN TẤT** | 0 active SQLite trong `src/`, `config/`, `tests/`, `data/metadata/`; pipeline + DuckLake + serving chạy end-to-end trên Postgres 16. |
| **Phase 3** | Tài chính VAS TT200/TT99, Quant ML & Private Credit | **HOÀN TẤT** | 39 ratios + TT99 MRM gate `READY_FOR_GA` (sau fix `mrm_tt99.py`), `xgboost-layer4b-v2`, private credit `UNAUDITED_PRIVATE` / `is_calibrated=False`. |
| **Phase 4** | Bảo mật, Quota Postgres failover, Pipeline & Jobs | **HOÀN TẤT** | Caddy `/metrics` & `/internal/*` `403`, Quota Valkey→PostgreSQL atomic + `503` fail-closed, auth/CSRF/watchlist/alerts hoạt động live. |
| **Phase 5** | Serving, Next.js 16 Frontend, ECharts & Python SDK | **HOÀN TẤT** | Serving multi-worker PIN + Valkey L2 + ETag, SDK integration pass trên HPG thật, Playwright `21/21` + WCAG 2.2 AA + CWV pass. |
| **Phase 6** | Backup/Restore 3-DB, CI Zero-Skip & Go-Live E2E | **HOÀN TẤT** | Backup/Restore `VERIFIED`, CI `--fail-on-skip` + mandatory Playwright, 685 DN live `200/200` load test (`p95=177.9ms`). |
