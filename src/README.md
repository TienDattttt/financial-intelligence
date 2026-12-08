# FinIntel Backend — Hồ dữ liệu 4 tầng, Học máy & Tác nhân Điều tra V4

[⬅ Quay lại README gốc](../README.md) · [Web Frontend](../frontend/README.md) · [Mobile App](../mobile/README.md)

Thư mục `src/finintel/` chứa toàn bộ lõi xử lý dữ liệu tài chính, chuẩn hóa kế toán Việt Nam, mô hình học máy dự báo xác suất kiệt quệ, bộ mô phỏng Stress-Test IMF, REST API phục vụ (FastAPI + Granian) và **Tác nhân Điều tra Cảnh báo sớm V4** chạy trên LangGraph.

---

## Cấu trúc các gói trong `src/finintel/`

| Package | Vai trò chính |
|---|---|
| `ingestion/` | Thu thập BCTC và dữ liệu giá EOD có kiểm soát tải nguồn (pacing lease) và chặn SSRF |
| `normalization/` | Ánh xạ chuẩn kế toán **VAS TT200/2014 ↔ TT99/2025/TT-BTC** (cầu nối mã 120/135, chi phí đi vay mã 24) |
| `quality/` | Kiểm định 4 cổng chất lượng (QG1–QG4: cân đối kế toán, bước nhảy đơn vị, thiếu chỉ tiêu) và hàng đợi cách ly `audit_quarantine` |
| `storage/` & `pipeline/` | Lưu trữ cột 4 tầng **DuckLake + Polars** gắn snapshot bất biến, truy vấn Point-in-Time (PIT) |
| `analytics/` & `transform/` | Bộ **39 tỷ số tài chính** 5 trụ cột, phân vị ngành ICB, DuPont 5 nhân tố, **10 cờ đỏ kế toán** và **IMF Stress-Test** (`WP/15/216`) |
| `ml/` | Huấn luyện & suy luận **XGBoost 28 biến đơn điệu**, hiệu chỉnh Platt (`R1–R5`), giải trình **TreeSHAP** và thẻ mô hình |
| `private_credit/` | Phân tích & chấm điểm doanh nghiệp chưa niêm yết từ tệp Excel VAS tải lên |
| `agents/` | **Tác nhân Điều tra V4** (LangGraph PCE-DAG, công cụ T1–T6, đọc PDF subprocess T7, ẩn danh PII, CaMeL LLM Adapter, Symbolic Certifier 5 cổng, Worker lease queue) |
| `serving/` | FastAPI + Granian ASGI (`/api/v1..v4`), bộ nhớ đệm Valkey L2 theo khóa snapshot, ETag, OpenTelemetry |
| `auth/`, `workspace/`, `alerts/`, `api_gateway/`, `quota/`, `ops/`, `hitl/` | Xác thực Argon2id + HttpOnly session, PDPL 91/2025, Watchlist/Ghi chú, Cảnh báo đa kênh, B2B Open API & HMAC Webhooks, Hàng đợi QA |
| `orchestration/` | Định nghĩa asset & lịch chạy tự động bằng Dagster |
| `domain/` | Quy tắc tuân thủ pháp lý dùng chung (`compliance.py`, `compliance_guard.py`) |

---

## Kiến trúc Hồ dữ liệu 4 tầng & Chuẩn hóa VAS

<p align="center">
  <img src="../assets/readme/excalidraw-lakehouse-vas.svg" alt="Sơ đồ Excalidraw Kiến trúc Hồ dữ liệu 4 tầng và Chuẩn hóa VAS TT200 sang TT99" width="100%" />
</p>

- **Chống nhìn trước (Point-in-Time):** Mọi bản ghi gắn cặp mốc `period_end_date` và `effective_available_at`; truy vấn chỉ đọc dữ liệu đã công bố tại hoặc trước ngày `as_of`.
- **Cầu chuyển đổi Thông tư 99/2025/TT-BTC:** Tự động đối chiếu dịch chuyển giữa khoản cho vay ngắn hạn và đầu tư tài chính ngắn hạn (`pure_cash_ratio` vs `canonical_cash_ratio`) để không phát cảnh báo giả khi doanh nghiệp chuyển chuẩn kế toán.

---

## Mô hình Học máy & Mô phỏng Stress-Test

- **Mô hình dự báo kiệt quệ 1 năm:** `xgboost-layer4b-v3` với 28 đặc trưng đơn điệu về mặt kinh tế, đánh giá theo Walk-Forward Out-of-Sample (tránh rò rỉ tương lai), hiệu chỉnh xác suất bằng Platt Scaling và chia 5 mức cảnh báo `R1` → `R5`.
- **Giải trình minh bạch:** Mỗi doanh nghiệp được tính đóng góp cục bộ từng đặc trưng qua **TreeSHAP** (log-odds tăng/giảm rủi ro).
- **Mô phỏng sức chịu đựng (IMF WP/15/216):** Cho phép áp cú sốc đồng thời lên lãi suất (`bps`), doanh thu (`%`), biên lợi nhuận gộp (`pp`), vòng quay khoản phải thu/tồn kho (`ngày`) để đo tỷ trọng nợ có hệ số thanh toán lãi vay `ICR < 1` ở cả cấp toàn thị trường lẫn từng doanh nghiệp.

---

## Tác nhân Điều tra Cảnh báo sớm V4

Tác nhân V4 nằm trong [`src/finintel/agents/`](./finintel/agents/) và vận hành qua container riêng `finintel-agent-worker`:

<p align="center">
  <img src="../assets/readme/excalidraw-forensic-agent-v4.svg" alt="Sơ đồ Excalidraw Tác nhân Điều tra Cảnh báo sớm V4 CaMeL và Symbolic Certifier 5 cổng" width="100%" />
</p>

### Bảo vệ chi phí & độ tin cậy
- **Ngân sách 2 pha trên PostgreSQL (`budget.py`):** Giữ hạn mức trước khi chạy và quyết toán chi phí thực sau khi xong; giới hạn tần suất theo từng người dùng.
- **Bộ ngắt mạch & Failover (`llm_adapter.py`):** Circuit Breaker lưu trên Valkey (5 lỗi → mở mạch 120 giây), hỗ trợ failover tự động (ví dụ trên Groq: `openai/gpt-oss-120b` → `openai/gpt-oss-20b`), và tự hạ cấp sang chế độ **`DETERMINISTIC_ONLY` (0 USD)** nếu toàn bộ nhà cung cấp LLM gián đoạn.

---

## Phát triển cục bộ (không cần Docker)

### 1. Cài đặt gói phụ thuộc bằng `uv`

```bash
# Cài đầy đủ nhóm ML, Platform (API/Dagster), Agents (LangGraph/PyMuPDF) và Dev
uv sync --locked --group ml --group platform --group agents --dev
```

*(Nếu chỉ chạy các bài test lõi không cần Postgres/LangGraph: `uv sync --locked --group ml --dev`)*

### 2. Khởi chạy hạ tầng nền (Postgres + Valkey)

```bash
docker compose up -d postgres valkey app-migrate
```

### 3. Chạy API Server và Agent Worker cục bộ

```bash
# Terminal 1: Khởi chạy FastAPI qua Granian trên cổng 8000
uv run --no-sync granian --interface asgi --host 127.0.0.1 --port 8000 finintel.serving.api:app

# Terminal 2: Khởi chạy Forensic Agent Worker V4
LANGGRAPH_STRICT_MSGPACK=true uv run --no-sync python -m finintel.agents.worker
```

### 4. Khởi tạo snapshot dữ liệu mẫu cục bộ

Nếu thư mục `data/` đang trống sau khi mới clone repo, bạn có thể dựng nhanh 1 snapshot DuckLake mẫu (dùng fixture `tests/fixtures/raw_samples/fpt_2025_spike_reference.json`) giống như luồng tự động trong [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) hoặc kiểm thử trực tiếp với bộ unit test offline:

```bash
# Kiểm thử smoke LLM (không cần DB, mặc định dùng stub 0đ)
uv run --no-sync python scripts/smoke_agent_live_llm.py --provider stub

# Smoke test thật với Groq (đã đặt GROQ_API_KEY và FININTEL_AGENT_OPENAI_BASE_URL)
uv run --no-sync python scripts/smoke_agent_live_llm.py --provider openai --model openai/gpt-oss-120b --ticker FPT
```

### 5. Kiểm tra chất lượng mã nguồn

```bash
uv run --no-sync ruff format --check src scripts tests
uv run --no-sync ruff check src scripts tests
uv run --no-sync mypy --strict src/finintel
uv run --no-sync pytest tests/unit/test_agent_api_store_budget.py tests/unit/test_agent_engine_verifier_pdf.py tests/unit/test_agent_import_isolation.py tests/unit/test_agent_phase7_regressions.py -q
```
