/**
 * FinIntel Mobile UI Studio V2 — Modules 6–11 (100% Web Parity)
 * 6. compare      (/compare) — 2–5 Tickers + Multi-Polygon 5-Pillar Radar + Value vs Percentile Matrix
 * 7. stress       (/stress-test) — Scope (Market/Watchlist/Company) + Live Sliders + Pin A vs B + Sector Impact
 * 8. private      (/private-scoring) — SME Dossier QG1 Check + Local Altman Z″/Tier + Private Stress-Test
 * 9. methodology  (/methodology) — 3 Sub-Tabs: Dictionary Search / Model Card / Data Quality & TT99 Gate
 * 10. developers  (/developers) — Open API Keys (Create/Rotate/Revoke) + Usage + Python/cURL Snippets
 * 11. profile     (/profile & /ops/qa) — Account/Quota/PDPL Consents + Ops QA Quarantine Queue
 */

window.FININTEL_MODULES_PRO = (() => {
  const {
    COMPANIES,
    SECTORS,
    RATIO_DICTIONARY,
    MODEL_BENCHMARKS,
    PRIVATE_SAMPLES,
    OPS_TICKETS,
    getCompany,
    formatViNum,
    formatInt,
  } = window.FININTEL_DEMO;
  const { icon, renderPentagonSvg } = window.FININTEL_MODULES_CORE;

  function computeStress(revShock, rateBps, ebitBps, scope, watchlistTickers, singleTicker) {
    const pool =
      scope === "COMPANY"
        ? [getCompany(singleTicker || "HPG")]
        : scope === "WATCHLIST"
          ? (watchlistTickers || ["DGC", "FPT", "HPG", "NVL"]).map(getCompany)
          : COMPANIES;

    const factor = Math.abs(revShock) * 0.14 + (rateBps / 100) * 0.55 + Math.abs(ebitBps / 100) * 0.42;
    const issuers = pool.map((c) => {
      const levMult = 0.65 + c.debtEquity * 0.85;
      const stressedPd = Math.min(48, +(c.pd * (1 + factor * 0.28 * levMult)).toFixed(2));
      const stressedIcr = Math.max(
        0.1,
        +(c.icr * (1 + revShock / 100) * (1 + ebitBps / 1800) / (1 + rateBps / 450)).toFixed(2)
      );
      const nextTier =
        stressedPd >= 10 ? "R5" : stressedPd >= 4 ? "R4" : stressedPd >= 2.2 ? "R3" : stressedPd >= 0.8 ? "R2" : "R1";
      return {
        ...c,
        stressedPd,
        stressedIcr,
        nextTier,
        migrated: nextTier > c.tier,
        newlyBreached: c.icr >= 1 && stressedIcr < 1,
      };
    });

    const newlyBreachedCount = issuers.filter((x) => x.newlyBreached).length;
    const migratedUpCount = issuers.filter((x) => x.migrated).length;
    const avgPd = issuers.reduce((acc, x) => acc + x.stressedPd, 0) / Math.max(1, issuers.length);
    const distressPct = Math.min(46, +(15.9 + factor * 2.1).toFixed(1));
    return { issuers, newlyBreachedCount, migratedUpCount, avgPd, distressPct };
  }

  /* ========================================================================
     MODULE 6: SO SÁNH NGANG HÀNG (/compare)
     ======================================================================== */
  function renderCompare(st) {
    const picked = (st.compareTickers && st.compareTickers.length >= 2 ? st.compareTickers : ["HPG", "HSG", "DGC"]).slice(0, 4);
    const objs = picked.map(getCompany);
    const matrixMode = st.compareMode || "VALUE"; // VALUE | PERCENTILE

    const metricRows = [
      { lbl: "Bậc rủi ro", fn: (c) => c.tier, pctFn: (c) => c.positionLabel.replace("An toàn hơn ", ">").replace(" rủi ro nhất", "") },
      { lbl: "1Y PD", fn: (c) => `${formatViNum(c.pd, 2)}%`, pctFn: (c) => `P${Math.max(5, Math.min(99, Math.round(100 - c.pd * 6)))}` },
      { lbl: "Altman Z″", fn: (c) => formatViNum(c.altmanZ, 2), pctFn: (c) => `P${Math.min(98, Math.round(c.altmanZ * 17))}` },
      { lbl: "Beneish M", fn: (c) => formatViNum(c.mScore, 2), pctFn: (c) => (c.mScore > -1.78 ? "Nghi vấn" : "An toàn") },
      { lbl: "F-Score", fn: (c) => `${c.fScore}/9`, pctFn: (c) => `${Math.round((c.fScore / 9) * 100)}%` },
      { lbl: "ROE TTM", fn: (c) => `${formatViNum(c.roe, 1)}%`, pctFn: (c) => `P${c.pillars.profit}` },
      { lbl: "CFO / LNST", fn: (c) => `${formatViNum(c.cfoToNi, 2)}×`, pctFn: (c) => `P${c.pillars.cashflow}` },
      { lbl: "ICR", fn: (c) => `${formatViNum(c.icr, 1)}×`, pctFn: (c) => (c.icr < 1 ? "< 1×" : `P${c.pillars.liquidity}`) },
      { lbl: "Cờ đỏ", fn: (c) => `${c.redFlagCount}`, pctFn: (c) => `${c.redFlagCount}/10` },
    ];

    return `
      <div class="m-stack">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <h1 class="m-page-h1" style="font-size:17px;">So sánh doanh nghiệp (2–5 mã)</h1>
          <span class="m-badge tone-accent">${objs.length} mã</span>
        </div>

        <div class="m-hscroll" aria-label="Bật tắt mã so sánh">
          ${COMPANIES.map((c) => {
            const on = picked.includes(c.ticker);
            return `<button type="button" class="m-pill" data-action="toggle-compare-ticker" data-ticker="${c.ticker}" aria-pressed="${on}">${c.ticker}${on ? " ✓" : " +"}</button>`;
          }).join("")}
        </div>

        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
            <span style="font-size:12.5px;font-weight:700;">Chồng lớp Ngũ giác 5 trụ cột</span>
            <div style="display:flex;gap:8px;font-family:var(--m-font-num);font-size:10.5px;font-weight:700;">
              ${objs
                .slice(0, 3)
                .map((c, idx) => {
                  const cols = ["var(--m-accent)", "var(--m-mid)", "var(--m-high)"];
                  return `<span style="color:${cols[idx]};">● ${c.ticker}</span>`;
                })
                .join("")}
            </div>
          </div>
          ${renderPentagonSvg(objs[0], objs)}
        </div>

        <div class="m-seg">
          <button type="button" class="m-seg-btn" data-action="compare-mode" data-mode="VALUE" aria-pressed="${matrixMode === "VALUE"}">Giá trị thực tế</button>
          <button type="button" class="m-seg-btn" data-action="compare-mode" data-mode="PERCENTILE" aria-pressed="${matrixMode === "PERCENTILE"}">Phân vị thị trường</button>
        </div>

        <div class="m-card">
          <div class="m-pinned-wrap">
            <table class="m-pinned-table">
              <thead>
                <tr>
                  <th>Chỉ tiêu</th>
                  ${objs.map((c) => `<th style="color:var(--m-accent);">${c.ticker}</th>`).join("")}
                </tr>
              </thead>
              <tbody>
                ${metricRows
                  .map(
                    (r) => `
                  <tr>
                    <td style="font-weight:600;">${r.lbl}</td>
                    ${objs.map((c) => `<td>${matrixMode === "VALUE" ? r.fn(c) : r.pctFn(c)}</td>`).join("")}
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;
  }

  /* ========================================================================
     MODULE 7: KỊCH BẢN SỐC STRESS-TEST (/stress-test) — LIVE + PIN A vs B
     ======================================================================== */
  function renderStressTest(st) {
    const scope = st.stressScope || "MARKET"; // MARKET | WATCHLIST | COMPANY
    const rev = st.stressRev ?? -15;
    const rate = st.stressRate ?? 200;
    const ebit = st.stressEbit ?? -200;
    const tab = st.stressTab || "TOP";
    const wlTickers = st.watchlists[st.activeWatchlist] || ["DGC", "FPT", "HPG", "NVL"];
    const sim = computeStress(rev, rate, ebit, scope, wlTickers, st.ticker);
    const pinned = st.stressPinnedA;

    const tableRows = (
      tab === "NEWLY"
        ? sim.issuers.filter((i) => i.stressedIcr < 1.5)
        : [...sim.issuers].sort((a, b) => b.stressedPd - a.stressedPd)
    ).slice(0, 6);

    return `
      <div class="m-stack">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <h1 class="m-page-h1" style="font-size:17px;">Mô phỏng kịch bản sốc</h1>
          <button type="button" class="m-btn-outline" data-action="stress-pin-a" style="min-height:34px;padding:0 10px;font-size:11px;">
            ${icon("pin", 13)}<span>${pinned ? "Bỏ ghim A" : "Ghim Kịch bản A"}</span>
          </button>
        </div>

        <div class="m-seg" role="group" aria-label="Phạm vi chạy Stress-Test">
          <button type="button" class="m-seg-btn" data-action="stress-scope" data-val="MARKET" aria-pressed="${scope === "MARKET"}">Thị trường</button>
          <button type="button" class="m-seg-btn" data-action="stress-scope" data-val="WATCHLIST" aria-pressed="${scope === "WATCHLIST"}">Watchlist</button>
          <button type="button" class="m-seg-btn" data-action="stress-scope" data-val="COMPANY" aria-pressed="${scope === "COMPANY"}">1 DN (${st.ticker})</button>
        </div>

        <div class="m-hscroll">
          ${[
            { lbl: "Lãi suất +200bps", r: -5, bps: 200, e: -100 },
            { lbl: "Suy giảm BĐS", r: -25, bps: 150, e: -300 },
            { lbl: "Cú sốc kép", r: -20, bps: 300, e: -350 },
            { lbl: "Cơ sở (0)", r: 0, bps: 0, e: 0 },
          ]
            .map(
              (p) => `<button type="button" class="m-pill" data-action="stress-preset" data-rev="${p.r}" data-rate="${p.bps}" data-ebit="${p.e}">${p.lbl}</button>`
            )
            .join("")}
        </div>

        <div class="m-card m-card-pad" style="display:flex;flex-direction:column;gap:10px;">
          <div>
            <div style="display:flex;justify-content:space-between;font-size:12px;">
              <span style="font-weight:600;">Cú sốc Doanh thu</span>
              <span class="num" style="font-family:var(--m-font-num);font-weight:700;color:${rev < 0 ? "var(--m-high)" : "var(--m-low)"};">${rev}%</span>
            </div>
            <input type="range" class="m-range" min="-35" max="0" step="5" value="${rev}" data-action="stress-slider" data-param="rev" aria-label="Cú sốc Doanh thu" />
          </div>
          <div>
            <div style="display:flex;justify-content:space-between;font-size:12px;">
              <span style="font-weight:600;">Tăng lãi suất vay</span>
              <span class="num" style="font-family:var(--m-font-num);font-weight:700;color:${rate > 0 ? "var(--m-mid)" : "var(--m-low)"};">+${rate} bps</span>
            </div>
            <input type="range" class="m-range" min="0" max="400" step="50" value="${rate}" data-action="stress-slider" data-param="rate" aria-label="Tăng lãi suất vay" />
          </div>
          <div>
            <div style="display:flex;justify-content:space-between;font-size:12px;">
              <span style="font-weight:600;">Thu hẹp biên EBIT</span>
              <span class="num" style="font-family:var(--m-font-num);font-weight:700;color:${ebit < 0 ? "var(--m-high)" : "var(--m-low)"};">${ebit} bps</span>
            </div>
            <input type="range" class="m-range" min="-500" max="0" step="50" value="${ebit}" data-action="stress-slider" data-param="ebit" aria-label="Thu hẹp biên EBIT" />
          </div>
        </div>

        <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;">
          <div class="m-kpi-tile" style="border:1px solid var(--m-border);border-radius:var(--m-radius);">
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Vùng nguy cơ</span>
            <span class="num" style="font-family:var(--m-font-num);font-size:16px;font-weight:800;color:var(--m-high);">${formatViNum(sim.distressPct, 1)}%</span>
          </div>
          <div class="m-kpi-tile" style="border:1px solid var(--m-border);border-radius:var(--m-radius);">
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Tăng bậc R</span>
            <span class="num" style="font-family:var(--m-font-num);font-size:16px;font-weight:800;color:var(--m-mid);">+${sim.migratedUpCount}/${sim.issuers.length}</span>
          </div>
          <div class="m-kpi-tile" style="border:1px solid var(--m-border);border-radius:var(--m-radius);">
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Thủng ICR &lt; 1×</span>
            <span class="num" style="font-family:var(--m-font-num);font-size:16px;font-weight:800;">${sim.newlyBreachedCount} mã</span>
          </div>
        </div>

        ${
          pinned
            ? `<div class="m-card m-card-pad" style="background:var(--m-accent-soft);">
                <div style="font-size:12px;font-weight:700;margin-bottom:4px;">Đối chiếu Kịch bản A (đã ghim) vs B (hiện tại)</div>
                <div class="num" style="font-size:11.5px;display:flex;justify-content:space-between;">
                  <span>Vùng nguy cơ: ${formatViNum(pinned.distressPct, 1)}% → <strong>${formatViNum(sim.distressPct, 1)}%</strong></span>
                  <span style="font-weight:700;color:${sim.distressPct > pinned.distressPct ? "var(--m-high)" : "var(--m-low)"};">${sim.distressPct >= pinned.distressPct ? "+" : ""}${formatViNum(sim.distressPct - pinned.distressPct, 1)}pp</span>
                </div>
              </div>`
            : ""
        }

        <div class="m-card">
          <div class="m-card-head">
            <span class="m-card-title">Chi tiết doanh nghiệp chịu tác động</span>
            <div style="display:flex;gap:4px;">
              <button type="button" class="m-pill" data-action="stress-tab" data-tab="TOP" aria-pressed="${tab === "TOP"}" style="min-height:28px;padding:0 8px;font-size:10.5px;">Top PD</button>
              <button type="button" class="m-pill" data-action="stress-tab" data-tab="NEWLY" aria-pressed="${tab === "NEWLY"}" style="min-height:28px;padding:0 8px;font-size:10.5px;">ICR mỏng</button>
            </div>
          </div>
          ${tableRows
            .map(
              (i) => `
            <button type="button" class="m-row-btn" data-action="open-company" data-ticker="${i.ticker}" style="min-height:46px;">
              <div style="display:flex;align-items:center;gap:7px;">
                <span style="font-family:var(--m-font-num);font-weight:800;font-size:13px;">${i.ticker}</span>
                <span class="m-badge tone-${i.migrated ? "high" : i.tone}">${i.migrated ? `${i.tier}→${i.nextTier}` : i.tier}</span>
              </div>
              <div class="num" style="font-family:var(--m-font-num);font-size:12px;">
                <span style="font-weight:700;color:${i.stressedPd >= 4 ? "var(--m-high)" : "var(--m-ink)"};">${formatViNum(i.stressedPd, 1)}%</span>
                <span style="margin-left:8px;color:${i.stressedIcr < 1 ? "var(--m-high)" : "var(--m-ink-muted)"};">ICR ${formatViNum(i.stressedIcr, 1)}×</span>
              </div>
            </button>`
            )
            .join("")}
        </div>

        <div class="m-card m-card-pad">
          <div style="font-size:12.5px;font-weight:700;margin-bottom:8px;">Tác động tăng rủi ro theo ngành ICB</div>
          ${SECTORS.slice(0, 4)
            .map((s) => {
              const stressedSec = Math.min(68, +(s.distressPct + Math.abs(rev) * 0.45 + rate / 60).toFixed(1));
              return `
                <div style="margin-bottom:7px;">
                  <div style="display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:3px;">
                    <span>${s.name}</span>
                    <span class="num" style="font-family:var(--m-font-num);font-weight:700;">${formatViNum(stressedSec, 1)}%</span>
                  </div>
                  <div style="height:5px;border-radius:999px;background:var(--m-surface-muted);overflow:hidden;">
                    <div style="width:${stressedSec}%;height:100%;background:var(--m-${s.tone});"></div>
                  </div>
                </div>`;
            })
            .join("")}
        </div>
      </div>
    `;
  }

  /* ========================================================================
     MODULE 8: CHẤM ĐIỂM DN TƯ NHÂN (/private-scoring)
     ======================================================================== */
  function renderPrivateScoring(st) {
    const sample = PRIVATE_SAMPLES.find((x) => x.id === st.privateId) || PRIVATE_SAMPLES[0];
    const scored = st.privateScoredId === sample.id;

    return `
      <div class="m-stack">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <h1 class="m-page-h1" style="font-size:17px;">Chấm điểm DN tư nhân</h1>
          <span class="m-badge tone-low">Ẩn danh cục bộ</span>
        </div>

        <div class="m-card m-card-pad" style="background:var(--m-accent-soft);font-size:11.5px;line-height:1.45;">
          Hồ sơ BCTC Excel/CSV của DN chưa niêm yết đi qua Cổng kiểm định cân bằng <strong>QG1 (Tổng TS = Nợ + VCSH)</strong> và chấm điểm cục bộ tuân thủ Luật PDPL 91/2025/QH15.
        </div>

        <div class="m-seg">
          ${PRIVATE_SAMPLES.map(
            (s, i) => `<button type="button" class="m-seg-btn" data-action="private-select" data-id="${s.id}" aria-pressed="${sample.id === s.id}">Hồ sơ mẫu ${i + 1}</button>`
          ).join("")}
        </div>

        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
            <div>
              <div style="font-size:13.5px;font-weight:700;">${sample.name}</div>
              <div class="num" style="font-size:11px;color:var(--m-ink-muted);margin-top:2px;">MST ${sample.taxCode} · ${sample.sector} · ${sample.taxonomy}</div>
            </div>
            <span class="m-badge tone-low">QG1 Đạt</span>
          </div>

          <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:7px;margin-top:10px;font-size:11.5px;">
            <div style="padding:7px;border-radius:7px;background:var(--m-surface-muted);">
              <div style="font-size:10px;color:var(--m-ink-muted);">Tổng TS</div>
              <div class="num" style="font-family:var(--m-font-num);font-weight:700;">${sample.assets} tỷ</div>
            </div>
            <div style="padding:7px;border-radius:7px;background:var(--m-surface-muted);">
              <div style="font-size:10px;color:var(--m-ink-muted);">Nợ / VCSH</div>
              <div class="num" style="font-family:var(--m-font-num);font-weight:700;">${formatViNum(sample.liabilities / sample.equity, 2)}×</div>
            </div>
            <div style="padding:7px;border-radius:7px;background:var(--m-surface-muted);">
              <div style="font-size:10px;color:var(--m-ink-muted);">CFO TTM</div>
              <div class="num" style="font-family:var(--m-font-num);font-weight:700;color:${sample.cfo < 0 ? "var(--m-high)" : "var(--m-low)"};">${sample.cfo} tỷ</div>
            </div>
          </div>

          <button type="button" class="m-btn-primary" data-action="private-run" data-id="${sample.id}" style="width:100%;margin-top:12px;">
            ${icon("upload", 15)}<span>${scored ? "Đã hoàn tất chấm điểm cục bộ" : "Chạy chấm điểm rủi ro & Stress-Test"}</span>
          </button>
        </div>

        ${
          scored
            ? `
          <div class="m-card m-card-pad">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
              <span style="font-size:13px;font-weight:700;">Kết quả định lượng cục bộ</span>
              <span class="m-badge tone-${sample.tone}">${sample.tier} · Z″ ${formatViNum(sample.altmanZ, 2)}</span>
            </div>
            <div style="font-size:12px;margin-bottom:8px;">Khả năng trả lãi ICR: <strong class="num" style="color:${sample.icr < 1 ? "var(--m-high)" : "var(--m-low)"};">${formatViNum(sample.icr, 2)}×</strong></div>
            <div style="display:flex;flex-direction:column;gap:5px;">
              ${sample.redFlags
                .map((rf) => `<div style="padding:7px 9px;border-radius:7px;background:var(--m-surface-muted);font-size:11.5px;">${rf}</div>`)
                .join("")}
            </div>
            <div style="margin-top:9px;font-size:10.5px;color:var(--m-ink-muted);">
              Lưu ý: Không áp dụng biến thị trường (Merton DTD, biến động giá CP) do DN chưa niêm yết.
            </div>
          </div>`
            : ""
        }
      </div>
    `;
  }

  /* ========================================================================
     MODULE 9: DỮ LIỆU & PHƯƠNG PHÁP (/methodology)
     ======================================================================== */
  function renderMethodology(st) {
    const tab = st.methodTab || "dictionary";
    const q = (st.methodSearch || "").trim().toLowerCase();
    const ratios = RATIO_DICTIONARY.filter(
      (r) => !q || r.name.toLowerCase().includes(q) || r.cat.toLowerCase().includes(q) || r.formula.toLowerCase().includes(q)
    );

    return `
      <div class="m-stack">
        <h1 class="m-page-h1" style="font-size:17px;">Dữ liệu &amp; Phương pháp</h1>
        <div class="m-seg">
          <button type="button" class="m-seg-btn" data-action="method-tab" data-tab="dictionary" aria-pressed="${tab === "dictionary"}">Từ điển (38)</button>
          <button type="button" class="m-seg-btn" data-action="method-tab" data-tab="models" aria-pressed="${tab === "models"}">Model Card</button>
          <button type="button" class="m-seg-btn" data-action="method-tab" data-tab="quality" aria-pressed="${tab === "quality"}">Cổng TT99</button>
        </div>

        ${
          tab === "dictionary"
            ? `
          <input type="search" class="m-input" data-action="method-search" value="${st.methodSearch || ""}" placeholder="Tìm công thức ROE, Altman Z″, M-Score..." />
          <div class="m-card">
            ${ratios
              .map(
                (r) => `
              <div class="m-row-btn" style="flex-direction:column;align-items:flex-start;gap:3px;">
                <div style="display:flex;justify-content:space-between;width:100%;align-items:center;">
                  <span style="font-size:12.5px;font-weight:700;">${r.name}</span>
                  <span class="m-badge tone-neutral">${r.cat}</span>
                </div>
                <div style="font-family:var(--m-font-num);font-size:11px;color:var(--m-accent);">${r.formula}</div>
                <div style="font-size:10.5px;color:var(--m-ink-muted);">${r.dir}</div>
              </div>`
              )
              .join("")}
          </div>`
            : tab === "models"
              ? `
          <div class="m-card m-card-pad">
            <div style="font-size:12.5px;font-weight:700;margin-bottom:4px;">Kiểm định Walk-Forward ngoài mẫu (2021–2025)</div>
            <div style="font-size:11px;color:var(--m-ink-muted);">Mục tiêu: Biến cố kiểm soát, hạn chế/đình chỉ GD, hủy niêm yết hoặc kiểm toán ngoại trừ nặng (12 tháng).</div>
          </div>
          <div class="m-card">
            <div class="m-pinned-wrap">
              <table class="m-pinned-table">
                <thead><tr><th>Mô hình</th><th>ROC-AUC</th><th>PR-AUC</th><th>Brier</th></tr></thead>
                <tbody>
                  ${MODEL_BENCHMARKS.map(
                    (m) => `
                    <tr>
                      <td style="font-weight:700;">${m.model}</td>
                      <td style="color:var(--m-low);font-weight:700;">${m.rocAuc}</td>
                      <td>${m.prAuc}</td>
                      <td>${m.brier}</td>
                    </tr>`
                  ).join("")}
                </tbody>
              </table>
            </div>
          </div>`
              : `
          <div class="m-card m-card-pad">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
              <span style="font-size:13px;font-weight:700;">Cổng MRM chuyển chuẩn TT99/2025</span>
              <span class="m-badge tone-mid">Shadow Monitoring</span>
            </div>
            <p style="margin:0 0 10px;font-size:12px;color:var(--m-ink-muted);line-height:1.5;">
              Đã thu thập 74/150 mẫu chuẩn TT99 với max PSI = 0,11 (&lt; ngưỡng 0,25) và độ tăng thiếu dữ liệu +2,1pp. Tiếp tục theo dõi song song trước khi nâng cấp GA.
            </p>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <div style="padding:8px;border-radius:8px;background:var(--m-surface-muted);">
                <div style="font-size:10.5px;color:var(--m-ink-muted);">Số mẫu TT99</div>
                <div class="num" style="font-family:var(--m-font-num);font-size:15px;font-weight:800;">74 / 150</div>
              </div>
              <div style="padding:8px;border-radius:8px;background:var(--m-surface-muted);">
                <div style="font-size:10.5px;color:var(--m-ink-muted);">Max PSI Drift</div>
                <div class="num" style="font-family:var(--m-font-num);font-size:15px;font-weight:800;color:var(--m-low);">0,11</div>
              </div>
            </div>
          </div>`
        }
      </div>
    `;
  }

  /* ========================================================================
     MODULE 10: DEVELOPERS OPEN API (/developers)
     ======================================================================== */
  function renderDevelopers(st) {
    const lang = st.devLang || "python";
    const snippet =
      lang === "python"
        ? `from finintel_sdk import FinIntelClient\nwith FinIntelClient(api_key="fi_res_****") as c:\n    risk = c.get_company_risk("DGC")\n    screen = c.screen_market(risk_tier="R4")`
        : `curl -sS -H "X-API-Key: fi_res_****" \\\n  "https://api.finintel.vn/api/v3/open/companies/DGC/risk"`;

    return `
      <div class="m-stack">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <h1 class="m-page-h1" style="font-size:17px;">Developers Open API</h1>
          <button type="button" class="m-btn-primary" data-action="dev-create-key" style="min-height:34px;padding:0 11px;font-size:11.5px;">+ Tạo khóa</button>
        </div>

        <div class="m-kpi-2x2">
          <div class="m-kpi-tile"><span style="font-size:10.5px;color:var(--m-ink-muted);">Yêu cầu 7 ngày</span><span class="num" style="font-family:var(--m-font-num);font-size:18px;font-weight:800;">1.482</span></div>
          <div class="m-kpi-tile"><span style="font-size:10.5px;color:var(--m-ink-muted);">Tỷ lệ Cache Hit</span><span class="num" style="font-family:var(--m-font-num);font-size:18px;font-weight:800;color:var(--m-low);">94,2%</span></div>
        </div>

        <div class="m-card">
          <div class="m-card-head"><span class="m-card-title">API Keys đang hoạt động (${st.apiKeys.length})</span></div>
          ${st.apiKeys
            .map(
              (k) => `
            <div class="m-row-btn" style="padding:9px 12px;">
              <div>
                <div style="font-size:12.5px;font-weight:700;">${k.name}</div>
                <div class="num" style="font-family:var(--m-font-num);font-size:11px;color:var(--m-ink-muted);">${k.prefix} · Tạo ${k.created}</div>
              </div>
              <button type="button" class="m-pill" data-action="dev-revoke-key" data-id="${k.id}" style="min-height:30px;padding:0 9px;color:var(--m-high);">Thu hồi</button>
            </div>`
            )
            .join("")}
        </div>

        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <span style="font-size:12.5px;font-weight:700;">Mã mẫu tích hợp SDK</span>
            <div class="m-seg" style="width:auto;">
              <button type="button" class="m-seg-btn" data-action="dev-lang" data-val="python" aria-pressed="${lang === "python"}" style="min-height:26px;padding:0 9px;font-size:10.5px;">Python</button>
              <button type="button" class="m-seg-btn" data-action="dev-lang" data-val="curl" aria-pressed="${lang === "curl"}" style="min-height:26px;padding:0 9px;font-size:10.5px;">cURL</button>
            </div>
          </div>
          <pre style="margin:0;padding:10px;border-radius:8px;background:var(--m-surface-muted);font-family:var(--m-font-num);font-size:10.5px;overflow-x:auto;line-height:1.45;color:var(--m-ink);">${snippet}</pre>
        </div>
      </div>
    `;
  }

  /* ========================================================================
     MODULE 11: HỒ SƠ CÁ NHÂN, PDPL & OPS QA (/profile · /ops/qa)
     ======================================================================== */
  function renderProfileAndOps(st) {
    const tab = st.profileTab || "profile";
    return `
      <div class="m-stack">
        <h1 class="m-page-h1" style="font-size:17px;">Tài khoản, PDPL &amp; Ops QA</h1>
        <div class="m-seg">
          <button type="button" class="m-seg-btn" data-action="profile-tab" data-tab="profile" aria-pressed="${tab === "profile"}">Hồ sơ &amp; PDPL</button>
          <button type="button" class="m-seg-btn" data-action="profile-tab" data-tab="ops" aria-pressed="${tab === "ops"}">Ops QA (${OPS_TICKETS.length})</button>
        </div>

        ${
          tab === "profile"
            ? `
          <div class="m-card m-card-pad">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <div>
                <div style="font-size:14px;font-weight:800;">Nguyễn Minh Đạt</div>
                <div style="font-size:11.5px;color:var(--m-ink-muted);">analyst@finintel.vn · Vai trò: INTERNAL_OPS</div>
              </div>
              <span class="m-badge tone-accent">142 / 500 lượt</span>
            </div>
            <div style="margin-top:10px;padding-top:9px;border-top:1px solid var(--m-border);font-size:11.5px;color:var(--m-ink-muted);">
              Phiên đang hoạt động: <strong style="color:var(--m-ink);">Desktop Chrome (Windows)</strong> · <strong style="color:var(--m-ink);">Mobile iOS</strong>
            </div>
          </div>

          <div class="m-card">
            <div class="m-card-head"><span class="m-card-title">Quyền đồng ý dữ liệu (Luật 91/2025/QH15)</span></div>
            ${[
              { k: "pdplCore", title: "Dữ liệu tài khoản cốt lõi", desc: "Lưu danh mục theo dõi, phiên đăng nhập và ghi chú." },
              { k: "pdplAlerts", title: "Thông báo cảnh báo rủi ro", desc: "Gửi tóm tắt biến động qua Email / Telegram." },
              { k: "desktopSync", title: "Tiếp nối phiên Desktop ↔ Mobile", desc: "Đồng bộ mã đang xem và bộ lọc Screener." },
            ]
              .map(
                (p) => `
              <div style="padding:11px 12px;border-bottom:1px solid var(--m-border);display:flex;justify-content:space-between;align-items:center;gap:10px;">
                <div>
                  <div style="font-size:12.5px;font-weight:700;">${p.title}</div>
                  <div style="font-size:11px;color:var(--m-ink-muted);">${p.desc}</div>
                </div>
                <button type="button" role="switch" class="m-switch" aria-checked="${st.pdpl[p.k]}" aria-label="${p.title}" data-action="toggle-pdpl" data-key="${p.k}">
                  <span class="m-switch-thumb"></span>
                </button>
              </div>`
              )
              .join("")}
          </div>`
            : `
          <div class="m-card">
            <div class="m-card-head">
              <span class="m-card-title">Hàng đợi kiểm duyệt BCTC (/ops/qa)</span>
              <span class="m-badge tone-mid">INTERNAL_OPS</span>
            </div>
            ${OPS_TICKETS.map((tk) => {
              const status = st.opsStatuses[tk.id] || tk.status;
              const tone = status === "RESOLVED" ? "low" : status === "IN_REVIEW" ? "mid" : "high";
              return `
                <div class="m-row-btn" style="flex-direction:column;align-items:stretch;gap:5px;">
                  <div style="display:flex;justify-content:space-between;align-items:center;">
                    <span style="font-family:var(--m-font-num);font-weight:800;font-size:12.5px;">${tk.id} · ${tk.ticker}</span>
                    <span class="m-badge tone-${tone}">${status}</span>
                  </div>
                  <div style="font-family:var(--m-font-num);font-size:10.5px;color:var(--m-accent);">${tk.rule}</div>
                  <div style="font-size:11.5px;color:var(--m-ink-muted);">${tk.detail}</div>
                  ${
                    status !== "RESOLVED"
                      ? `<button type="button" class="m-btn-outline" data-action="ops-advance" data-id="${tk.id}" style="min-height:34px;font-size:11.5px;margin-top:3px;">
                          ${status === "OPEN" ? "Nhận xử lý phiếu" : "Duyệt & Xuất bản (Publish)"}
                        </button>`
                      : ""
                  }
                </div>`;
            }).join("")}
          </div>`
        }
      </div>
    `;
  }

  return {
    renderCompare,
    renderStressTest,
    renderPrivateScoring,
    renderMethodology,
    renderDevelopers,
    renderProfileAndOps,
  };
})();
