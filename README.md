<div align="center">

<img src="./assets/readme/finintel-logo.png" width="76" height="76" alt="FinIntel Logo" />

# FinIntel — Nền tảng Cảnh báo sớm Rủi ro Tài chính & Kế toán Điều tra

<p>
  <strong>Hệ thống phân tích rủi ro tài chính định lượng, chuẩn hóa báo cáo tài chính VAS (TT200 → TT99/2025/TT-BTC), mô phỏng sức chịu đựng IMF và Tác nhân Điều tra AI có kiểm chứng số học cho doanh nghiệp niêm yết Việt Nam.</strong>
</p>

<p>
  <a href="https://github.com/TienDattttt/financial-intelligence/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/TienDattttt/financial-intelligence/ci.yml?branch=main&style=flat-square&logo=githubactions&logoColor=white&label=CI" alt="CI Status"></a>
  <img src="https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11">
  <img src="https://img.shields.io/badge/FastAPI-0.165-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Next.js-16-000000?style=flat-square&logo=nextdotjs&logoColor=white" alt="Next.js 16">
  <img src="https://img.shields.io/badge/Expo-SDK%2058-1B1F23?style=flat-square&logo=expo&logoColor=white" alt="Expo SDK 58">
  <img src="https://img.shields.io/badge/DuckLake-Polars-4F46E5?style=flat-square" alt="DuckLake Polars">
  <img src="https://img.shields.io/badge/LangGraph-CaMeL%20V4-D97706?style=flat-square" alt="LangGraph CaMeL V4">
  <img src="https://img.shields.io/badge/Three.js-3D%20Map-0EA5E9?style=flat-square&logo=threedotjs&logoColor=white" alt="Three.js 3D Architecture">
</p>

<p>
  <a href="https://finintel-web.vercel.app"><strong>🌐 Mở Web Demo Trực tiếp</strong></a> ·
  <a href="https://tiendattttt.github.io/financial-intelligence/"><strong>🧊 Bản đồ Kiến trúc 3D Tương tác (Three.js)</strong></a> ·
  <a href="#-cài-đặt--chạy-local-từ-az"><strong>🚀 Chạy ở Local</strong></a>
</p>

<p>
  <a href="#tổng-quan">Tổng quan</a> •
  <a href="#kiến-trúc-hệ-thống">Kiến trúc 3D &amp; Excalidraw</a> •
  <a href="#giao-diện-thực-tế-web--mobile">Giao diện</a> •
  <a href="#cấu-trúc-monorepo">Monorepo</a> •
  <a href="#-cài-đặt--chạy-local-từ-az">Cài đặt Local</a> •
  <a href="#kiểm-thử--chất-lượng">Kiểm thử</a> •
  <a href="#tuân-thủ-pháp-lý-việt-nam">Pháp lý</a>
</p>

<br />

<img src="./assets/readme/hero-3d-mockup.png" alt="FinIntel Web Next.js 16 và Mobile Expo SDK 58 trên khung thiết bị 3D" width="96%" />

<sub><i>Giao diện vận hành thực tế của FinIntel (mặt cắt Q3/2026): Bảng tổng quan rủi ro thị trường 525 doanh nghiệp trên Web (trái) và Hồ sơ điều tra AI phê duyệt HITL trên Mobile (phải).</i></sub>

</div>

---

## Tổng quan

**FinIntel** được xây dựng cho bài toán giám sát sức khỏe tài chính và cảnh báo sớm kiệt quệ doanh nghiệp trên thị trường chứng khoán Việt Nam (quy mô **685 doanh nghiệp niêm yết** trên HOSE, HNX, UPCOM; mặt cắt kỳ gần nhất Q3/2026 đánh giá đầy đủ **525 doanh nghiệp**).

Hệ thống giải quyết trực tiếp 4 điểm nghẽn thực tế trong phân tích tài chính định lượng tại Việt Nam:

1. **Đứt gãy chuẩn kế toán TT200 → TT99/2025/TT-BTC:** Chuẩn hóa chỉ tiêu báo cáo tài chính từ năm 2013 đến 2026 qua giai đoạn chuyển tiếp Thông tư 200/2014 sang Thông tư 99/2025/TT-BTC, tự động kiểm định cân đối kế toán và cách ly bản ghi sai lệch vào hàng đợi QA.
2. **Đa tầng định lượng chống nhìn trước (Point-in-Time):** Tính toán **39 tỷ số tài chính** 5 trụ cột, phân rã **DuPont 5 nhân tố**, **10 quy tắc cờ đỏ kế toán** (Beneish M-Score, dòng tiền, kiểm toán), mô hình **XGBoost 28 biến đơn điệu** hiệu chỉnh Platt (`R1–R5`) giải trình bằng **TreeSHAP** và mô phỏng **Stress-Test theo khung IMF WP/15/216**.
3. **Tác nhân Điều tra Cảnh báo sớm V4 không bịa số:** Áp dụng kiến trúc cách ly **CaMeL (`tools=[]`)** trên LangGraph: toàn bộ dữ liệu số từ DuckLake và văn bản PDF (đọc trong subprocess riêng, ẩn danh PII cục bộ) được đóng băng vào `EvidenceLedger` trước khi gọi LLM, sau đó phải đi qua **Symbolic Certifier 5 cổng** (đối chiếu số học, quét số trong văn xuôi tiếng Việt, kiểm trích dẫn PDF nguyên văn, kiểm mốc PIT và lọc ngôn ngữ tuân thủ) cùng quy trình phê duyệt **Human-in-the-Loop (HITL)**.
4. **Đa nền tảng đồng bộ (Web · Mobile · B2B Open API):** Trải nghiệm thống nhất giữa Web Next.js 16, Mobile Expo SDK 58 (Skia, sinh trắc học, Deep Link HITL), chấm điểm doanh nghiệp chưa niêm yết qua tệp Excel VAS và cổng B2B Webhook ký số HMAC-SHA256.

---

## Kiến trúc hệ thống

### 1. Bản đồ Kiến trúc

<p align="center">
  <a href="https://tiendattttt.github.io/financial-intelligence/" title="Bấm để mở Bản đồ Kiến trúc 3D Tương tác trực tiếp trên GitHub Pages">
    <img src="./assets/readme/3d-architecture-preview.gif" alt="Bản xem trước động Bản đồ Kiến trúc 3D Three.js của FinIntel" width="96%" />
  </a>
</p>

> [!TIP]
> **Bấm trực tiếp vào ảnh 3D phía trên** hoặc mở **[Bản đồ Kiến trúc 3D Tương tác](https://tiendattttt.github.io/financial-intelligence/)** để **xoay 360° không gian 4 tầng kính, bấm từng khối 3D bay camera và mở thẳng tệp mã nguồn, bật mô phỏng gói tin sống (`Luồng Tra cứu` / `Luồng Điều tra AI`), hoặc chuyển nhanh sang chế độ 2D kéo thả** *(cũng chạy ngay khi mở [`site/index.html`](./site/index.html) sau khi clone)*.

### 2. Luồng dữ liệu & Tác nhân Điều tra V4

<p align="center">
  <img src="./assets/readme/excalidraw-system-flow.svg" alt="Sơ đồ Excalidraw luồng dữ liệu và Tác nhân Điều tra V4 của FinIntel" width="100%" />
</p>

### 3. Sơ đồ liên kết các phân hệ Monorepo

<p align="center">
  <img src="./assets/readme/excalidraw-monorepo-modules.svg" alt="Sơ đồ Excalidraw liên kết các phân hệ Monorepo FinIntel" width="100%" />
</p>

<p align="center">
  <a href="./src/README.md"><strong>⚙️ Tài liệu Backend · Lakehouse · ML · Agent V4</strong></a> ·
  <a href="./frontend/README.md"><strong>🌐 Tài liệu Web Next.js 16</strong></a> ·
  <a href="./mobile/README.md"><strong>📱 Tài liệu Mobile Expo SDK 58</strong></a>
</p>

---

## Giao diện thực tế (Web & Mobile)

Toàn bộ **37 màn hình (54 ảnh chụp độ phân giải cao)** dưới đây được chụp trực tiếp trên hệ thống vận hành thực tế (Light Mode, mặt cắt dữ liệu Q3/2026 — tài khoản thử nghiệm PDPL). Bốn màn hình tiêu biểu hiển thị sẵn bên dưới; bấm vào từng mục gập để mở xem **đầy đủ 100% giao diện Web (22 màn hình) và Mobile (15 màn hình)**.

<table>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_01_market_overview_p1.png" alt="Tổng quan thị trường Web" /><br/>
      <sub><b>Tổng quan Thị trường &amp; Bản đồ nhiệt Ngành</b> — 525 DN đánh giá, phân bố rủi ro &amp; cờ đỏ</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_04_company_overview_FPT_p1.png" alt="Hồ sơ doanh nghiệp FPT" /><br/>
      <sub><b>Hồ sơ Doanh nghiệp (FPT)</b> — Kết luận định lượng nhanh, giá EOD &amp; chỉ số rủi ro</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_08_company_ml_shap_p2.png" alt="Giải trình TreeSHAP cho HBC" /><br/>
      <sub><b>Giải trình Mô hình ML (TreeSHAP — HBC)</b> — Phân tách yếu tố làm tăng / giảm log-odds</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_11_forensic_agent_drawer_p2.png" alt="Ngăn kéo Tác nhân Điều tra V4 HITL" /><br/>
      <sub><b>Tác nhân Điều tra V4 &amp; Phê duyệt HITL</b> — Chỉnh cú sốc in-memory (0đ LLM) &amp; duyệt chuyên viên</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>🌐 Web — Nhóm 1: Phân tích Thị trường &amp; Sàng lọc (3 màn hình · 4 ảnh)</b></summary>

<br/>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_01_market_overview_p1.png" alt="Tổng quan thị trường phần 1" /><br/>
      <sub><b>01a. Tổng quan thị trường (Phần trên)</b> — KPI tổng quan &amp; Bản đồ nhiệt rủi ro ngành</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_01_market_overview_p2.png" alt="Tổng quan thị trường phần 2" /><br/>
      <sub><b>01b. Tổng quan thị trường (Phần dưới)</b> — Doanh nghiệp cần chú ý &amp; phân bố Altman Z''</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_02_screener_table.png" alt="Sàng lọc doanh nghiệp dạng bảng" /><br/>
      <sub><b>02. Sàng lọc đa điều kiện (Bảng)</b> — Lọc 525 DN theo sàn, ngành, nhóm R1–R5, cờ đỏ</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_03_screener_scatter.png" alt="Sàng lọc biểu đồ phân tán" /><br/>
      <sub><b>03. Sàng lọc (Biểu đồ phân tán)</b> — Altman Z'' vs Xác suất kiệt quệ 1Y</sub>
    </td>
  </tr>
</table>

</details>

<details>
<summary><b>🌐 Web — Nhóm 2: Hồ sơ Doanh nghiệp 6 Tab, Tear-Sheet A4 &amp; Tác nhân Điều tra V4 (8 màn hình · 14 ảnh)</b></summary>

<br/>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_04_company_overview_FPT_p1.png" alt="Hồ sơ FPT tổng quan phần 1" /><br/>
      <sub><b>04a. Hồ sơ FPT — Tổng quan (Phần trên)</b> — Kết luận nhanh &amp; diễn biến giá cổ phiếu</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_04_company_overview_FPT_p2.png" alt="Hồ sơ FPT tổng quan phần 2" /><br/>
      <sub><b>04b. Hồ sơ FPT — Tổng quan (Phần dưới)</b> — Yếu tố dẫn dắt rủi ro &amp; cơ cấu vốn</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_05_company_statements_FPT.png" alt="BCTC chuẩn hóa FPT" /><br/>
      <sub><b>05. Tab Báo cáo tài chính chuẩn hóa</b> — Hiển thị ranh giới chuyển chuẩn TT200 → TT99</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_09_company_sources_lineage_FPT.png" alt="Nguồn dữ liệu và Từ điển tỷ số FPT" /><br/>
      <sub><b>09. Tab Nguồn dữ liệu &amp; Truy xuất 40 tỷ số</b> — Công thức VAS &amp; truy nguồn từng chỉ tiêu</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_06_company_ratios_FPT_p1.png" alt="Tỷ số 5 trụ cột FPT phần 1" /><br/>
      <sub><b>06a. Tab Tỷ số — Hồ sơ 5 trụ cột</b> — So sánh phân vị chuẩn ngành ICB</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_06_company_ratios_FPT_p2.png" alt="Phân rã DuPont 5 nhân tố FPT phần 2" /><br/>
      <sub><b>06b. Tab Tỷ số — Phân rã DuPont 5 nhân tố</b> — Bóc tách ROE &amp; bảng tỷ số chi tiết</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_07_company_forensic_redflags_p1.png" alt="Lợi nhuận cốt lõi HBC phần 1" /><br/>
      <sub><b>07a. Tab Cờ đỏ kế toán (HBC — Phần trên)</b> — Lợi nhuận hoạt động cốt lõi theo kỳ</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_07_company_forensic_redflags_p2.png" alt="10 quy tắc cờ đỏ HBC phần 2" /><br/>
      <sub><b>07b. Tab Cờ đỏ kế toán (HBC — Phần dưới)</b> — 10 quy tắc cờ đỏ &amp; lịch sử công bố</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_08_company_ml_shap_p1.png" alt="Lịch sử Altman Z và PD HBC phần 1" /><br/>
      <sub><b>08a. Tab Mô hình ML (HBC — Phần trên)</b> — Diễn biến lịch sử Altman Z'' &amp; xác suất kiệt quệ</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_08_company_ml_shap_p2.png" alt="Biểu đồ thác nước TreeSHAP HBC phần 2" /><br/>
      <sub><b>08b. Tab Mô hình ML (HBC — Phần dưới)</b> — Biểu đồ thác nước TreeSHAP &amp; giải trình</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_10_company_tearsheet_FPT_p1.png" alt="Tear-Sheet A4 FPT phần 1" /><br/>
      <sub><b>10a. Tear-Sheet 1 trang A4 (FPT — Phần trên)</b> — Tổng hợp rủi ro &amp; định giá PIT</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_10_company_tearsheet_FPT_p2.png" alt="Tear-Sheet A4 FPT phần 2" /><br/>
      <sub><b>10b. Tear-Sheet 1 trang A4 (FPT — Phần dưới)</b> — Chuẩn ngành, cờ đỏ &amp; miễn trừ pháp lý</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_11_forensic_agent_drawer_p1.png" alt="Ngăn kéo Forensic Agent FPT phần 1" /><br/>
      <sub><b>11a. Tác nhân Điều tra V4 (FPT — Certified)</b> — Kết luận chứng thực &amp; cầu tiền mặt TT99</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_11_forensic_agent_drawer_p2.png" alt="Ngăn kéo Forensic Agent HBC HITL phần 2" /><br/>
      <sub><b>11b. Tác nhân Điều tra V4 (HBC — HITL)</b> — Chỉnh cú sốc in-memory &amp; phê duyệt chuyên viên</sub>
    </td>
  </tr>
</table>

</details>

<details>
<summary><b>🌐 Web — Nhóm 3: So sánh đa doanh nghiệp, Stress-Test IMF, Danh mục &amp; Cảnh báo (4 màn hình · 6 ảnh)</b></summary>

<br/>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_12_compare_p1.png" alt="So sánh diễn biến PD FPT HPG VNM" /><br/>
      <sub><b>12a. So sánh đa mã (Phần trên)</b> — Diễn biến xác suất kiệt quệ FPT · HPG · VNM</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_12_compare_p2.png" alt="So sánh 5 trụ cột FPT HPG VNM" /><br/>
      <sub><b>12b. So sánh đa mã (Phần dưới)</b> — Hồ sơ 5 trụ cột &amp; ma trận chỉ số</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_13_stress_test_p1.png" alt="Stress-Test IMF +200 bps phần 1" /><br/>
      <sub><b>13a. Stress-Test IMF (+200 bps — Phần trên)</b> — Tham số cú sốc &amp; tác động theo ngành</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_13_stress_test_p2.png" alt="Stress-Test IMF +200 bps phần 2" /><br/>
      <sub><b>13b. Stress-Test IMF (+200 bps — Phần dưới)</b> — Danh sách DN chịu áp lực trả lãi trước/sau sốc</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_14_watchlist.png" alt="Danh mục theo dõi Watchlist" /><br/>
      <sub><b>14. Danh mục theo dõi &amp; Ghi chú phân tích</b> — Theo dõi biến động nhóm rủi ro theo quý</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_15_alerts_center.png" alt="Trung tâm cảnh báo sớm" /><br/>
      <sub><b>15. Trung tâm Cảnh báo sớm</b> — Hộp thư thông báo kèm nút kích hoạt Điều tra AI</sub>
    </td>
  </tr>
</table>

</details>

<details>
<summary><b>🌐 Web — Nhóm 4: Doanh nghiệp Tư nhân, B2B Open API, Phương pháp luận, QA &amp; PDPL (7 màn hình · 10 ảnh)</b></summary>

<br/>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_16_private_scoring_p1.png" alt="Chấm điểm DN tư nhân phần 1" /><br/>
      <sub><b>16a. Chấm điểm DN chưa niêm yết (Phần trên)</b> — Nạp tệp Excel VAS &amp; kiểm định QG1</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_16_private_scoring_p2.png" alt="Chấm điểm DN tư nhân phần 2" /><br/>
      <sub><b>16b. Chấm điểm DN chưa niêm yết (Phần dưới)</b> — Altman Z'', DuPont &amp; Stress-Test riêng</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_17_developers_b2b.png" alt="Cổng phát triển B2B Open API" /><br/>
      <sub><b>17. Quản trị B2B Open API &amp; Webhooks</b> — Khóa API ẩn secret &amp; Webhook HMAC-SHA256</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_19_ops_qa_quarantine.png" alt="Hàng đợi cách ly QA" /><br/>
      <sub><b>19. Quản trị Hàng đợi cách ly QA</b> — 133 phiếu cách ly từ DuckLake &amp; nạp bản đính chính</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_18_methodology_model_card_p1.png" alt="Phương pháp luận và Thẻ mô hình phần 1" /><br/>
      <sub><b>18a. Phương pháp luận &amp; Thẻ mô hình</b> — 28 đặc trưng XGBoost &amp; ngưỡng R1–R5</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_18_methodology_model_card_p2.png" alt="Giám sát rủi ro mô hình và ranh giới pháp lý phần 2" /><br/>
      <sub><b>18b. Giới hạn mô hình &amp; Ranh giới pháp lý</b> — Độ nhạy Manski &amp; công bố SR 11-7</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_20_ops_qa_escalations.png" alt="Phiếu chuyển cấp từ Tác nhân AI" /><br/>
      <sub><b>20. Hàng đợi QA — Tab Chuyển cấp AI</b> — Duyệt phiếu leo thang sai lệch TT99 từ Agent V4</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_22_auth_login.png" alt="Màn hình đăng nhập FinIntel" /><br/>
      <sub><b>22. Màn hình Đăng nhập</b> — Phiên HttpOnly/SameSite &amp; tuyên bố pháp lý VN</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_21_profile_pdpl_p1.png" alt="Hồ sơ cá nhân và PDPL phần 1" /><br/>
      <sub><b>21a. Hồ sơ tài khoản &amp; Đồng thuận PDPL</b> — Tách mục đích xử lý dữ liệu theo Luật 91/2025</sub>
    </td>
    <td width="50%" align="center">
      <img src="./assets/readme/screens/web/web_21_profile_pdpl_p2.png" alt="Xuất JSON và Xóa tài khoản PDPL phần 2" /><br/>
      <sub><b>21b. Phiên đăng nhập, Xuất JSON &amp; Xóa tài khoản</b> — Quyền chủ thể dữ liệu PDPL</sub>
    </td>
  </tr>
</table>

</details>

<details>
<summary><b>📱 Mobile (Expo SDK 58) — Trọn bộ 15 màn hình di động (20 ảnh)</b></summary>

<br/>

<table>
  <tr>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_01_overview.png" alt="Mobile Tổng quan" /><br/>
      <sub><b>01. Tổng quan &amp; 5 Tab</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_02_screener_table.png" alt="Mobile Sàng lọc bảng" /><br/>
      <sub><b>02. Sàng lọc (Danh sách)</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_03_screener_scatter.png" alt="Mobile Sàng lọc Skia" /><br/>
      <sub><b>03. Phân tán Skia</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_05_company_tearsheet_FPT.png" alt="Mobile Tear-Sheet FPT" /><br/>
      <sub><b>05. Tear-Sheet &amp; PDF</b></sub>
    </td>
  </tr>
  <tr>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_04_company_FPT_p1.png" alt="Mobile Hồ sơ FPT phần 1" /><br/>
      <sub><b>04a. Hồ sơ FPT (Trên)</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_04_company_FPT_p2.png" alt="Mobile Hồ sơ FPT phần 2" /><br/>
      <sub><b>04b. Hồ sơ FPT (Dưới)</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_06_compare.png" alt="Mobile So sánh" /><br/>
      <sub><b>06. So sánh đa mã</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_07_stress_test.png" alt="Mobile Stress-Test" /><br/>
      <sub><b>07. Stress-Test IMF</b></sub>
    </td>
  </tr>
  <tr>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_08_watchlist.png" alt="Mobile Watchlist" /><br/>
      <sub><b>08. Watchlist Cloud</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_09_alerts.png" alt="Mobile Cảnh báo" /><br/>
      <sub><b>09. Hộp thư Cảnh báo</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_10_forensic_agent_hitl_p1.png" alt="Mobile Forensic Agent FPT" /><br/>
      <sub><b>10a. Điều tra AI (FPT)</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_10_forensic_agent_hitl_p2.png" alt="Mobile Forensic Agent HITL HBC" /><br/>
      <sub><b>10b. Duyệt HITL (HBC)</b></sub>
    </td>
  </tr>
  <tr>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_11_private_scoring.png" alt="Mobile Chấm điểm DN tư nhân" /><br/>
      <sub><b>11. Chấm điểm DN tư nhân</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_12_ops_qa_p1.png" alt="Mobile QA Hàng đợi" /><br/>
      <sub><b>12a. QA Cách ly</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_12_ops_qa_p2.png" alt="Mobile QA Chuyển cấp AI" /><br/>
      <sub><b>12b. QA Chuyển cấp AI</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_14_auth_unlock_or_login.png" alt="Mobile Đăng nhập" /><br/>
      <sub><b>14. Đăng nhập &amp; Pháp lý</b></sub>
    </td>
  </tr>
  <tr>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_13_profile_pdpl_p1.png" alt="Mobile Hồ sơ PDPL phần 1" /><br/>
      <sub><b>13a. Hồ sơ &amp; PDPL (Trên)</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_13_profile_pdpl_p2.png" alt="Mobile Hồ sơ PDPL phần 2" /><br/>
      <sub><b>13b. Xuất / Xóa dữ liệu</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_15_more_and_methodology_p1.png" alt="Mobile Menu mở rộng" /><br/>
      <sub><b>15a. Menu mở rộng</b></sub>
    </td>
    <td width="25%" align="center">
      <img src="./assets/readme/screens/mobile/mob_15_more_and_methodology_p2.png" alt="Mobile Thẻ mô hình" /><br/>
      <sub><b>15b. Thẻ mô hình ML</b></sub>
    </td>
  </tr>
</table>

</details>

---

## Cấu trúc Monorepo

Mỗi phân hệ chính có tài liệu kỹ thuật riêng đi sâu vào kiến trúc mã nguồn, biến môi trường và lệnh phát triển:

| Phân hệ | Đường dẫn | Công nghệ lõi | Tài liệu chi tiết |
|---|---|---|---|
| **Backend · Data Lakehouse · ML · V4 Agent** | `src/finintel/` | Python 3.11, FastAPI, Granian, Polars, DuckDB/DuckLake, XGBoost, SHAP, LangGraph, Dagster | 👉 **[Đọc `src/README.md`](./src/README.md)** |
| **Ứng dụng Web** | `frontend/` | Next.js 16 (App Router), React 19, Tailwind CSS 4, ECharts 6, TanStack Query & Table, Playwright | 👉 **[Đọc `frontend/README.md`](./frontend/README.md)** |
| **Ứng dụng Di động** | `mobile/` | Expo SDK 58, React Native 0.88, Expo Router, React Native Skia, SecureStore, Jest | 👉 **[Đọc `mobile/README.md`](./mobile/README.md)** |
| **Hạ tầng, Migration & Gateway** | `config/`, `scripts/`, `docker-compose.yml` | PostgreSQL 16, Valkey 8, Caddy 2, Prometheus, Tempo, Grafana | Xem hướng dẫn bên dưới |
| **Bản đồ Kiến trúc Tương tác** | `site/index.html` | Đồ thị node tương tác SVG + JS thuần (triển khai tự động qua GitHub Pages) | **[Xem trực tuyến](https://tiendattttt.github.io/financial-intelligence/)** |

```text
financial-intelligence/
├── src/                        # Backend API, Hồ dữ liệu 4 tầng, ML & V4 Forensic Agent
│   ├── README.md               # Tài liệu chuyên sâu Backend
│   └── finintel/               # 21 package nghiệp vụ (agents, analytics, auth, ml, serving, storage...)
├── frontend/                   # Ứng dụng Web Next.js 16
│   └── README.md               # Tài liệu chuyên sâu Frontend
├── mobile/                     # Ứng dụng di động Expo SDK 58
│   └── README.md               # Tài liệu chuyên sâu Mobile
├── config/                     # Migration PostgreSQL, Caddyfile, Prometheus/Tempo/Grafana, danh sách mã
├── scripts/                    # Công cụ vận hành, sao lưu, kiểm định độ trễ, smoke test LLM
├── tests/                      # Bộ kiểm thử unit, integration và đánh giá agent (evals)
├── assets/readme/              # 5 sơ đồ Excalidraw SVG và 54 ảnh giao diện Web/Mobile
├── site/                       # Trang Bản đồ Kiến trúc Tương tác cho GitHub Pages
├── docker-compose.yml          # Khởi chạy trọn bộ hệ thống ở local
└── .env.example                # Mẫu biến môi trường (không chứa bí mật thật)
```

---

## 🚀 Cài đặt & Chạy Local từ A→Z

### 1. Yêu cầu môi trường

| Công cụ | Phiên bản tối thiểu | Dùng cho |
|---|---|---|
| **Docker & Docker Compose** | Docker Engine 24+ / Compose v2 | Chạy nhanh toàn bộ cụm Postgres, Valkey, API, Worker, Web, Caddy |
| **Python & `uv`** | Python `3.11` · `uv 0.9+` | Chạy Backend / kiểm thử Python cục bộ ngoài Docker |
| **Node.js & `npm`** | Node.js `>= 24` | Chạy Web Next.js 16 và Mobile Expo SDK 58 |

### 2. Clone mã nguồn & tạo tệp cấu hình `.env`

```bash
git clone https://github.com/TienDattttt/financial-intelligence.git
cd financial-intelligence
cp .env.example .env
```

*(Trên Windows PowerShell: `Copy-Item .env.example .env`)*

### 3. Điền biến môi trường vào `.env`

#### Nhóm A — Bắt buộc điền (đặt mật khẩu bất kỳ cho môi trường local)

| Biến môi trường | Ý nghĩa | Ví dụ chạy local |
|---|---|---|
| `FININTEL_PG_PASSWORD` | Mật khẩu tài khoản PostgreSQL chính | `finintel_local_pg_2026` |
| `FININTEL_AGENT_PG_PASSWORD` | Mật khẩu role tách quyền cho `agent-worker` | `finintel_local_agent_2026` |
| `FININTEL_DUCKLAKE_RO_PASSWORD` | Mật khẩu role chỉ đọc cho `ducklake_catalog` | `finintel_local_ro_2026` |

#### Nhóm B — Cấu hình Tác nhân Điều tra AI V4 (chọn 1 trong 3 chế độ)

| Chế độ | Biến cần đặt trong `.env` | Ghi chú |
|---|---|---|
| **1. Chạy miễn phí 0đ không cần API key (Mặc định)** | `FININTEL_AGENT_LLM_PROVIDER=stub` | Dùng mô hình tất định cục bộ, vẫn chạy đủ 6 công cụ T1–T6, kiểm chứng 5 cổng và luồng HITL |
| **2. Chạy LLM thật miễn phí với Groq (Khuyên dùng)** | `FININTEL_AGENT_LLM_PROVIDER=openai`<br/>`FININTEL_AGENT_MODEL=openai/gpt-oss-120b`<br/>`FININTEL_AGENT_FAILOVER_MODEL=openai/gpt-oss-20b`<br/>`FININTEL_AGENT_OPENAI_BASE_URL=https://api.groq.com/openai/v1`<br/>`FININTEL_AGENT_OPENAI_USE_RESPONSES_API=false`<br/>`FININTEL_AGENT_OPENAI_REASONING_EFFORT=low`<br/>`GROQ_API_KEY=<key từ console.groq.com>` | Miễn phí, không cần thẻ tín dụng, tự failover giữa 2 model trên Groq |
| **3. Chạy với Gemini hoặc OpenAI** | `FININTEL_AGENT_LLM_PROVIDER=gemini` + `GEMINI_API_KEY=...`<br/>*(hoặc `openai` + `OPENAI_API_KEY=...`)* | Dùng `gemini-3.1-flash-lite` / `gpt-6.1-terra` |

#### Nhóm C — Tùy chọn (để trống vẫn chạy bình thường)

- `FHSC_API_KEY`: khóa nạp dữ liệu báo cáo tài chính từ nguồn FHSC (chỉ cần khi chạy Dagster ingest thật).
- `FININTEL_RESEND_API_KEY`, `FININTEL_TELEGRAM_BOT_TOKEN`: gửi cảnh báo qua Email / Telegram.
- `FININTEL_GRAFANA_PASSWORD`: chỉ cần khi bật cụm giám sát `--profile observability`.

### 4. Khởi chạy toàn bộ hệ thống (1 lệnh)

```bash
docker compose up -d --build
```

Kiểm tra các dịch vụ đã sẵn sàng (`healthy`):

```bash
docker compose ps
```

| Dịch vụ | Địa chỉ truy cập ở Local | Mô tả |
|---|---|---|
| **Web App + API Gateway (Caddy)** | http://localhost | Giao diện Next.js 16 & API proxy `/api/*` |
| **Kiểm tra trạng thái API** | http://localhost/api/v1/health | Trả về snapshot đang hoạt động & trạng thái DuckLake |
| **Dagster Webserver** | http://127.0.0.1:3002 | Theo dõi lịch & trạng thái pipeline ETL |
| **Mobile App (Expo SDK 58)** | http://localhost:8081 | Chạy riêng trong `mobile/` (xem [`mobile/README.md`](./mobile/README.md)) |
| **Grafana / Prometheus / Tempo** | http://127.0.0.1:3001 | Tùy chọn: `docker compose --profile observability up -d` |

> [!NOTE]
> Thư mục `data/` không được commit lên Git để giữ kho mã nhẹ và bảo vệ bản quyền dữ liệu nguồn. Nếu bạn mới clone lần đầu chưa có snapshot dữ liệu trong `data/`, xem mục **Khởi tạo snapshot dữ liệu mẫu cục bộ** trong [`src/README.md`](./src/README.md#4-khởi-tạo-snapshot-dữ-liệu-mẫu-cục-bộ).

### 5. Chạy riêng từng ứng dụng khi phát triển (không qua Docker)

- **Backend API & Agent Worker:** xem hướng dẫn `uv sync` tại **[`src/README.md`](./src/README.md#phát-triển-cục-bộ-không-cần-docker)**.
- **Frontend Next.js 16 (Hot Reload trên cổng 3000):** xem **[`frontend/README.md`](./frontend/README.md#chạy-môi-trường-phát-triển-local)**.
- **Mobile Expo SDK 58 (iOS Simulator / Android Emulator / Web):** xem **[`mobile/README.md`](./mobile/README.md#chạy-ứng-dụng-ở-local)**.

---

## Kiểm thử & Chất lượng

```bash
# 1. Backend: lint, format, kiểm tra kiểu nghiêm ngặt & unit tests
uv run ruff check src tests scripts
uv run mypy --strict src/finintel
uv run pytest tests/unit/ -q

# 2. Smoke test nhanh kết nối LLM cho Tác nhân Điều tra V4
uv run --no-sync python scripts/smoke_agent_live_llm.py --provider stub

# 3. Frontend: ESLint + TypeScript + Next.js build + Vitest
npm --prefix frontend run check
npm --prefix frontend run test:unit

# 4. Mobile: Expo lint + TypeScript + Jest
npm --prefix mobile run lint
npm --prefix mobile run typecheck
npm --prefix mobile test -- --watchAll=false
```

---

## Tuân thủ pháp lý Việt Nam

- **Nghị định 88/2014/NĐ-CP & Luật Chứng khoán 56/2024/QH15:** FinIntel là công cụ nghiên cứu và phân tích rủi ro tài chính định lượng; hệ thống không cung cấp dịch vụ đánh giá mức độ tin cậy tổ chức phát hành và không đưa ra đề xuất giao dịch chứng khoán. Mọi văn bản sinh ra từ Tác nhân AI V4 đều đi qua bộ lọc tuân thủ `compliance_guard.py`.
- **Luật Bảo vệ Dữ liệu Cá nhân 91/2025/QH15 (PDPL):** Hỗ trợ đồng thuận tách mục đích (dữ liệu tài khoản cốt lõi tách riêng với thông báo cảnh báo), ẩn danh dữ liệu cá nhân Việt Nam (CCCD, SĐT, Email, số tài khoản) ngay tại cục bộ trước khi gửi văn bản công bố tới mô hình ngôn ngữ, kèm chức năng xuất dữ liệu JSON và xóa vĩnh viễn tài khoản trong `/profile`.

---

## Đóng góp & Liên hệ

Dự án phát triển theo quy ước **Conventional Commits** (`feat(...)`, `fix(...)`, `docs(...)`, `refactor(...)`) và nhánh `main` luôn ở trạng thái vượt qua toàn bộ cổng CI (Python, Next.js, Mobile, Docker E2E + Playwright `axe-core`).
