/**
 * FinIntel Mobile UI Studio V2 — Modules 1–5 (100% Web Parity)
 * 1. overview   (/) — World-specific hero + 4 KPIs + Sector Treemap + Top Deteriorating + Altman Z″ + Quick Watchlist
 * 2. screener   (/screener) — Presets + Multi-Filter Sheet + Card/Pinned Table/Scatter Chart + Multi-Select Compare
 * 3. company    (/companies/[ticker]) — FULL 6 Web Tabs + Tear-Sheet + Formula Lineage Source Drawer
 * 4. watchlist  (/watchlist) — Multi-Watchlist Switcher + Live Analyst Notes + 1-Tap Compare/Stress
 * 5. alerts     (/alerts) — Inbox (Read/Unread/Mark All) + Channels (Email/Telegram/Webhook Test/Merton)
 */

window.FININTEL_MODULES_CORE = (() => {
  const {
    ICONS,
    MARKET_SUMMARY,
    SECTORS,
    COMPANIES,
    PIOTROSKI_LABELS,
    RATIO_DICTIONARY,
    TRIAGE_ALERTS,
    getCompany,
    formatViNum,
    formatInt,
  } = window.FININTEL_DEMO;

  function icon(name, size = 16) {
    return `<span class="ico" style="width:${size}px;height:${size}px">${ICONS[name] || ""}</span>`;
  }

  function renderSparklineSvg(values, colorVar) {
    const w = 58;
    const h = 22;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = max - min || 1;
    const pts = values
      .map((v, i) => {
        const x = (i / (values.length - 1)) * (w - 4) + 2;
        const y = h - 3 - ((v - min) / span) * (h - 6);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">
      <polyline fill="none" stroke="var(${colorVar})" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="${pts}" />
    </svg>`;
  }

  function renderPentagonSvg(company, compareList = null) {
    const axes = [
      { key: "profit", label: "Sinh lời" },
      { key: "liquidity", label: "Thanh khoản" },
      { key: "leverage", label: "An toàn nợ" },
      { key: "cashflow", label: "Dòng tiền" },
      { key: "forensic", label: "Pháp y" },
    ];
    const cx = 148;
    const cy = 108;
    const rMax = 72;

    const polyPoints = (obj) =>
      axes
        .map((a, idx) => {
          const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / axes.length;
          const val = ((obj[a.key] || 50) / 100) * rMax;
          return `${(cx + Math.cos(angle) * val).toFixed(1)},${(cy + Math.sin(angle) * val).toFixed(1)}`;
        })
        .join(" ");

    const rings = [0.33, 0.66, 1]
      .map((s) => {
        const pts = axes
          .map((_, idx) => {
            const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / axes.length;
            return `${(cx + Math.cos(angle) * rMax * s).toFixed(1)},${(cy + Math.sin(angle) * rMax * s).toFixed(1)}`;
          })
          .join(" ");
        return `<polygon points="${pts}" fill="none" stroke="var(--m-border-strong)" stroke-width="1" stroke-dasharray="${s < 1 ? "2,3" : "none"}" />`;
      })
      .join("");

    const spokes = axes
      .map((a, idx) => {
        const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / axes.length;
        const x2 = cx + Math.cos(angle) * rMax;
        const y2 = cy + Math.sin(angle) * rMax;
        const lx = cx + Math.cos(angle) * (rMax + 20);
        const ly = cy + Math.sin(angle) * (rMax + 15);
        const anchor = Math.abs(Math.cos(angle)) < 0.2 ? "middle" : Math.cos(angle) > 0 ? "start" : "end";
        return `
          <line x1="${cx}" y1="${cy}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="var(--m-border)" stroke-width="1" />
          <text x="${lx.toFixed(1)}" y="${(ly + 3).toFixed(1)}" text-anchor="${anchor}" fill="var(--m-ink-muted)" font-size="10.5" font-weight="600">${a.label}</text>`;
      })
      .join("");

    let polys = "";
    if (compareList && compareList.length > 0) {
      const colors = ["var(--m-accent)", "var(--m-mid)", "var(--m-high)"];
      polys = compareList
        .slice(0, 3)
        .map(
          (c, i) =>
            `<polygon points="${polyPoints(c.pillars)}" fill="${colors[i]}" fill-opacity="0.14" stroke="${colors[i]}" stroke-width="2.1" />`
        )
        .join("");
    } else {
      const toneColor =
        company.tone === "high" ? "var(--m-high)" : company.tone === "mid" ? "var(--m-mid)" : "var(--m-accent)";
      polys = `
        <polygon points="${polyPoints(company.peerMedian)}" fill="rgba(120,113,108,0.14)" stroke="var(--m-ink-muted)" stroke-width="1.3" stroke-dasharray="4,3" />
        <polygon points="${polyPoints(company.pillars)}" fill="${toneColor}" fill-opacity="0.18" stroke="${toneColor}" stroke-width="2.2" />`;
    }

    return `<svg viewBox="0 0 296 212" width="100%" height="196" role="img" aria-label="Biểu đồ ngũ giác 5 trụ cột tài chính">${rings}${spokes}${polys}</svg>`;
  }

  function renderScatterSvg(list) {
    const w = 330;
    const h = 196;
    const padL = 34;
    const padR = 14;
    const padT = 14;
    const padB = 28;
    const xPos = (z) => padL + (Math.min(6, Math.max(0, z)) / 6) * (w - padL - padR);
    const yPos = (pd) => h - padB - (Math.min(16, Math.max(0, pd)) / 16) * (h - padT - padB);

    const z110 = xPos(1.1);
    const z260 = xPos(2.6);
    const dots = list
      .map((c) => {
        const cx = xPos(c.altmanZ);
        const cy = yPos(c.pd);
        const col = c.tone === "high" ? "var(--m-high)" : c.tone === "mid" ? "var(--m-mid)" : "var(--m-low)";
        return `
          <g data-action="open-company" data-ticker="${c.ticker}" style="cursor:pointer;">
            <circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="7" fill="${col}" fill-opacity="0.88" stroke="var(--m-surface)" stroke-width="1.5" />
            <text x="${cx.toFixed(1)}" y="${(cy - 9).toFixed(1)}" text-anchor="middle" fill="var(--m-ink)" font-size="9.5" font-weight="700" font-family="var(--m-font-num)">${c.ticker}</text>
          </g>`;
      })
      .join("");

    return `
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="196" role="img" aria-label="Biểu đồ phân tán Altman Z và Xác suất rủi ro 1 năm">
        <rect x="${padL}" y="${padT}" width="${(z110 - padL).toFixed(1)}" height="${h - padT - padB}" fill="var(--m-high)" fill-opacity="0.08" />
        <rect x="${z110.toFixed(1)}" y="${padT}" width="${(z260 - z110).toFixed(1)}" height="${h - padT - padB}" fill="var(--m-mid)" fill-opacity="0.06" />
        <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="var(--m-border-strong)" />
        <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${h - padB}" stroke="var(--m-border-strong)" />
        <line x1="${z110.toFixed(1)}" y1="${padT}" x2="${z110.toFixed(1)}" y2="${h - padB}" stroke="var(--m-high)" stroke-dasharray="3,3" stroke-opacity="0.7" />
        <line x1="${z260.toFixed(1)}" y1="${padT}" x2="${z260.toFixed(1)}" y2="${h - padB}" stroke="var(--m-low)" stroke-dasharray="3,3" stroke-opacity="0.7" />
        <text x="${padL + 4}" y="${padT + 10}" fill="var(--m-ink-muted)" font-size="9">1Y PD (%)</text>
        <text x="${w - padR}" y="${h - 6}" text-anchor="end" fill="var(--m-ink-muted)" font-size="9">Altman Z″ (1,10 · 2,60) →</text>
        ${dots}
      </svg>`;
  }

  function renderHistorySvg(values, labels, colorVar, unit = "%", selectedIdx = 6) {
    const w = 330;
    const h = 148;
    const padL = 32;
    const padR = 14;
    const padT = 14;
    const padB = 24;
    const maxV = Math.max(...values, 3) * 1.15;
    const pts = values.map((v, i) => ({
      x: padL + (i / (values.length - 1)) * (w - padL - padR),
      y: h - padB - (v / maxV) * (h - padT - padB),
      v,
      lbl: labels[i],
    }));
    const lineD = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const areaD = `${lineD} L${pts[pts.length - 1].x.toFixed(1)},${h - padB} L${pts[0].x.toFixed(1)},${h - padB} Z`;
    return `
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="148" role="img" aria-label="Biểu đồ lịch sử 7 quý">
        ${[0, 0.5, 1]
          .map((t) => {
            const y = h - padB - t * (h - padT - padB);
            return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${w - padR}" y2="${y.toFixed(1)}" stroke="var(--m-border)" stroke-dasharray="3,3" />
                    <text x="${padL - 4}" y="${(y + 3).toFixed(1)}" text-anchor="end" fill="var(--m-ink-muted)" font-size="9" font-family="var(--m-font-num)">${(maxV * t).toFixed(1)}${unit}</text>`;
          })
          .join("")}
        <path d="${areaD}" fill="var(${colorVar})" fill-opacity="0.14" />
        <path d="${lineD}" fill="none" stroke="var(${colorVar})" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" />
        ${pts
          .map(
            (p, idx) => `
          <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${idx === selectedIdx ? 4.6 : 2.8}" fill="var(${colorVar})" stroke="var(--m-surface)" stroke-width="1.2" />
          ${idx % 2 === 0 || idx === pts.length - 1 ? `<text x="${p.x.toFixed(1)}" y="${h - 6}" text-anchor="middle" fill="var(--m-ink-muted)" font-size="9" font-family="var(--m-font-num)">${p.lbl}</text>` : ""}`
          )
          .join("")}
      </svg>`;
  }

  /* ========================================================================
     MODULE 1: TỔNG QUAN THỊ TRƯỜNG (/) — WORLD-ADAPTIVE FIRST VIEWPORT
     ======================================================================== */
  function renderOverview(st, conceptId) {
    const deteriorating = COMPANIES.filter((c) => c.pdDelta > 0 || c.redFlagCount >= 2);
    const pendingAlerts = TRIAGE_ALERTS.filter((a) => !st.reviewedAlerts.has(a.id)).length;

    let heroBlock = "";
    if (conceptId === "c1") {
      heroBlock = `
        <button type="button" class="m-card m-card-pad" data-action="open-company" data-ticker="DGC" style="width:100%;background:var(--m-accent-soft);border-color:var(--m-border-strong);display:flex;align-items:center;justify-content:space-between;gap:10px;text-align:left;min-height:48px;">
          <div style="display:flex;align-items:center;gap:9px;min-width:0;">
            <span style="width:32px;height:32px;border-radius:7px;background:var(--m-surface);border:1px solid var(--m-border);display:inline-flex;align-items:center;justify-content:center;color:var(--m-accent);flex-shrink:0;">${icon("laptop", 16)}</span>
            <div style="min-width:0;">
              <div style="font-size:12px;font-weight:700;color:var(--m-ink);">Tiếp tục từ Desktop · DGC</div>
              <div style="font-size:11px;color:var(--m-ink-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">Đang xem Chất lượng LN &amp; 3 cờ đỏ · BCTC TT99</div>
            </div>
          </div>
          ${icon("arrowUpRight", 16)}
        </button>`;
    } else if (conceptId === "c2") {
      heroBlock = `
        <div class="m-card m-card-pad" style="border-color:rgba(248,113,113,0.45);">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div>
              <h1 class="m-page-h1" style="font-size:17px;">Triage rủi ro hôm nay</h1>
              <div style="font-size:11.5px;color:var(--m-ink-muted);margin-top:2px;">${pendingAlerts} biến động trọng yếu cần xác nhận</div>
            </div>
            <button type="button" class="m-btn-primary" data-action="nav-module" data-module="alerts" style="min-height:36px;padding:0 11px;font-size:11.5px;">Mở hàng đợi →</button>
          </div>
          <div style="margin-top:10px;display:flex;flex-direction:column;gap:6px;">
            ${TRIAGE_ALERTS.slice(0, 2)
              .map(
                (a) => `
              <button type="button" data-action="open-company" data-ticker="${a.ticker}" style="width:100%;padding:9px 10px;border-radius:8px;border:1px solid var(--m-border);background:var(--m-surface-muted);color:var(--m-ink);display:flex;align-items:center;justify-content:space-between;gap:8px;text-align:left;">
                <div style="min-width:0;">
                  <div style="display:flex;align-items:center;gap:6px;">
                    <span style="font-family:var(--m-font-num);font-weight:800;font-size:12.5px;">${a.ticker}</span>
                    <span class="m-badge tone-high">${a.badge}</span>
                  </div>
                  <div style="font-size:11px;color:var(--m-ink-muted);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${a.title}</div>
                </div>
                ${icon("chevronRight", 14)}
              </button>`
              )
              .join("")}
          </div>
        </div>`;
    } else if (conceptId === "c3") {
      heroBlock = `
        <div style="padding:2px 2px 4px;">
          <h1 class="m-page-h1">Bức tranh rủi ro 685 doanh nghiệp niêm yết kỳ ${st.period}</h1>
          <p style="margin:6px 0 0;font-size:12.5px;line-height:1.55;color:var(--m-ink-muted);">
            Tỷ lệ doanh nghiệp trong vùng nguy cơ kiệt quệ (Z″ &lt; 1,10) ở mức 15,9%, tập trung cao ở nhóm Bất động sản và Xây dựng, trong khi nhóm Công nghệ duy trì dòng tiền thực chất.
          </p>
        </div>`;
    } else if (conceptId === "c4") {
      heroBlock = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <div>
            <h1 class="m-page-h1" style="font-size:16.5px;">Tổng quan Định lượng · ${st.period}</h1>
            <div class="num" style="font-size:11px;color:var(--m-ink-muted);">${st.scope} · ${st.periodType} · Nền PD 1,65%</div>
          </div>
          <button type="button" class="m-btn-primary" data-action="nav-module" data-module="stress" style="min-height:36px;padding:0 11px;font-size:11.5px;">
            ${icon("activity", 14)}<span>Stress-Test</span>
          </button>
        </div>`;
    } else {
      heroBlock = `
        <button type="button" class="m-card m-card-pad" data-action="nav-module" data-module="watchlist" style="width:100%;text-align:left;color:var(--m-ink);">
          <div style="display:flex;align-items:center;justify-content:space-between;width:100%;">
            <div>
              <div style="font-size:14px;font-weight:800;">Sức khỏe Watchlist (${st.watchlists[st.activeWatchlist].length} mã)</div>
              <div style="font-size:11.5px;color:var(--m-ink-muted);margin-top:2px;">4 An toàn · 1 Cảnh báo · 1 Rủi ro cao</div>
              <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:8px;">
                <span class="m-badge tone-low">FPT · R1</span>
                <span class="m-badge tone-low">HPG · R2</span>
                <span class="m-badge tone-high">DGC · R4↑</span>
              </div>
            </div>
            <svg width="56" height="56" viewBox="0 0 56 56" aria-hidden="true">
              <circle cx="28" cy="28" r="21" fill="none" stroke="var(--m-surface-muted)" stroke-width="6.5" />
              <circle cx="28" cy="28" r="21" fill="none" stroke="var(--m-low)" stroke-width="6.5" stroke-dasharray="88 132" transform="rotate(-90 28 28)" stroke-linecap="round" />
              <circle cx="28" cy="28" r="21" fill="none" stroke="var(--m-high)" stroke-width="6.5" stroke-dasharray="22 132" stroke-dashoffset="-96" transform="rotate(-90 28 28)" stroke-linecap="round" />
              <text x="28" y="32" text-anchor="middle" fill="var(--m-ink)" font-family="var(--m-font-num)" font-size="13" font-weight="800">4/6</text>
            </svg>
          </div>
        </button>`;
    }

    return `
      <div class="m-stack">
        ${heroBlock}

        <div class="m-hscroll" aria-label="Mở nhanh hồ sơ doanh nghiệp">
          ${["DGC", "FPT", "HPG", "NVL", "VHM", "MWG", "VNM"]
            .map((t) => {
              const c = getCompany(t);
              return `<button type="button" class="m-pill" data-action="open-company" data-ticker="${t}">
                <span style="font-family:var(--m-font-num);font-weight:700;color:var(--m-ink);">${t}</span>
                <span class="m-badge tone-${c.tone}" style="padding:1px 5px;font-size:9.5px;">${c.tier}</span>
              </button>`;
            })
            .join("")}
        </div>

        <div class="m-kpi-2x2" role="region" aria-label="4 chỉ số tổng hợp rủi ro">
          <button type="button" class="m-kpi-tile" data-action="goto-screener-preset" data-preset="ALL">
            <span style="font-size:11px;color:var(--m-ink-muted);">DN được đánh giá</span>
            <span class="num" style="font-family:var(--m-font-num);font-size:20px;font-weight:800;">${MARKET_SUMMARY.totalIssuers}</span>
            <span style="font-size:10.5px;color:var(--m-ink-muted);">394 An toàn · 162 Xám</span>
          </button>
          <button type="button" class="m-kpi-tile" data-action="goto-screener-preset" data-preset="DISTRESS">
            <span style="font-size:11px;color:var(--m-ink-muted);">Nguy cơ Z″ &lt; 1,10</span>
            <span class="num" style="font-family:var(--m-font-num);font-size:20px;font-weight:800;color:var(--m-high);">${MARKET_SUMMARY.distressCount}</span>
            <span class="num" style="font-size:10.5px;color:var(--m-high);">+6 DN so kỳ trước</span>
          </button>
          <button type="button" class="m-kpi-tile" data-action="goto-screener-preset" data-preset="BENEISH">
            <span style="font-size:11px;color:var(--m-ink-muted);">Nghi vấn M-Score</span>
            <span class="num" style="font-family:var(--m-font-num);font-size:20px;font-weight:800;color:var(--m-mid);">${MARKET_SUMMARY.beneishFlagged}</span>
            <span class="num" style="font-size:10.5px;color:var(--m-ink-muted);">13,7% vượt −1,78</span>
          </button>
          <button type="button" class="m-kpi-tile" data-action="goto-screener-preset" data-preset="REDFLAGS">
            <span style="font-size:11px;color:var(--m-ink-muted);">Cảnh báo ≥ 2 cờ đỏ</span>
            <span class="num" style="font-family:var(--m-font-num);font-size:20px;font-weight:800;color:var(--m-high);">${MARKET_SUMMARY.highRedFlagCount}</span>
            <span class="num" style="font-size:10.5px;color:var(--m-ink-muted);">18,4% lát cắt kỳ</span>
          </button>
        </div>

        <section class="m-card">
          <div class="m-card-head">
            <h2 class="m-card-title">Bản đồ rủi ro ngành ICB (Treemap)</h2>
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Chạm ngành để lọc</span>
          </div>
          <div class="m-sector-grid">
            ${SECTORS.map(
              (s) => `
              <button type="button" class="m-sector-tile tone-${s.tone}" data-action="goto-screener-sector" data-sector="${s.code}">
                <span style="font-size:11.5px;font-weight:700;line-height:1.25;">${s.name}</span>
                <div style="display:flex;justify-content:space-between;align-items:baseline;width:100%;">
                  <span class="num" style="font-family:var(--m-font-num);font-size:13px;font-weight:800;">${formatViNum(s.distressPct, 1)}%</span>
                  <span class="num" style="font-size:10px;opacity:0.85;">${s.count} DN</span>
                </div>
              </button>`
            ).join("")}
          </div>
        </section>

        <section class="m-card">
          <div class="m-card-head">
            <h2 class="m-card-title">Cần chú ý trong kỳ ${st.period}</h2>
            <button type="button" data-action="nav-module" data-module="screener" style="border:0;background:transparent;color:var(--m-accent);font-size:11.5px;font-weight:700;padding:4px 0;">Sàng lọc →</button>
          </div>
          ${deteriorating
            .map(
              (c) => `
            <button type="button" class="m-row-btn" data-action="open-company" data-ticker="${c.ticker}">
              <div style="min-width:0;">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span style="font-family:var(--m-font-num);font-weight:800;font-size:13.5px;color:var(--m-accent);">${c.ticker}</span>
                  <span class="m-badge tone-${c.tone}">${c.prevTier !== c.tier ? `${c.prevTier}→${c.tier}` : c.tier}</span>
                  ${c.tt99Bridge ? `<span class="m-badge tone-accent">TT99</span>` : ""}
                </div>
                <div style="font-size:11px;color:var(--m-ink-muted);margin-top:2px;">${c.sector} · ${c.altmanPrev}→${c.altmanZone}</div>
              </div>
              <div style="text-align:right;flex-shrink:0;">
                <div class="num" style="font-family:var(--m-font-num);font-size:13px;font-weight:700;color:${c.pdDelta > 0.5 ? "var(--m-high)" : "var(--m-ink)"};">${formatViNum(c.pd, 2)}%</div>
                <div class="num" style="font-size:10.5px;color:var(--m-ink-muted);">${c.redFlagCount} cờ đỏ · ${formatViNum(c.lift, 1)}× nền</div>
              </div>
            </button>`
            )
            .join("")}
        </section>

        <section class="m-card">
          <div class="m-card-head">
            <h2 class="m-card-title">Phân bố vùng sức khỏe Altman Z″</h2>
          </div>
          <div class="m-card-pad" style="display:flex;flex-direction:column;gap:9px;font-size:11.5px;">
            ${[
              { lbl: "Vùng an toàn (Z″ > 2,60)", n: 394, pct: 57.5, col: "var(--m-low)", preset: "SAFE" },
              { lbl: "Vùng xám (1,10 – 2,60)", n: 162, pct: 23.6, col: "var(--m-mid)", preset: "ALL" },
              { lbl: "Vùng nguy cơ (Z″ < 1,10)", n: 109, pct: 15.9, col: "var(--m-high)", preset: "DISTRESS" },
            ]
              .map(
                (b) => `
              <button type="button" data-action="goto-screener-preset" data-preset="${b.preset}" style="border:0;background:transparent;padding:0;text-align:left;color:var(--m-ink);width:100%;">
                <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
                  <span style="font-weight:600;">${b.lbl}</span>
                  <span class="num" style="font-weight:700;color:${b.col};">${b.n} DN (${formatViNum(b.pct, 1)}%)</span>
                </div>
                <div style="height:5px;border-radius:999px;background:var(--m-surface-muted);overflow:hidden;">
                  <div style="width:${b.pct}%;height:100%;background:${b.col};border-radius:999px;"></div>
                </div>
              </button>`
              )
              .join("")}
          </div>
        </section>
      </div>
    `;
  }

  /* ========================================================================
     MODULE 2: SÀNG LỌC DOANH NGHIỆP (/screener)
     ======================================================================== */
  function renderScreener(st) {
    const preset = st.scrPreset || "ALL";
    const view = st.scrView || "cards"; // cards | table | scatter
    const sectorFilter = st.scrSector || "ALL";
    const comparePick = st.compareTickers || ["HPG", "HSG"];

    const list = COMPANIES.filter((c) => {
      if (sectorFilter !== "ALL" && c.sectorCode !== sectorFilter) return false;
      if (preset === "R4R5") return c.tier === "R4" || c.tier === "R5";
      if (preset === "DISTRESS") return c.altmanZ < 1.8;
      if (preset === "BENEISH") return c.mScore > -1.78;
      if (preset === "REDFLAGS") return c.redFlagCount >= 2;
      if (preset === "SAFE") return c.fScore >= 7 && c.redFlagCount === 0;
      return true;
    }).sort((a, b) => b.pd - a.pd);

    let mainContent = "";
    if (view === "scatter") {
      mainContent = `
        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <span style="font-size:12.5px;font-weight:700;">Phân tán Rủi ro (Altman Z″ vs 1Y PD)</span>
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Chạm chấm để mở DN</span>
          </div>
          ${renderScatterSvg(list)}
        </div>`;
    } else if (view === "table") {
      mainContent = `
        <div class="m-card">
          <div class="m-card-head">
            <span style="font-size:12px;font-weight:700;">Bảng sàng lọc (${list.length} DN) · Ghim cột trái</span>
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Vuốt ngang →</span>
          </div>
          <div class="m-pinned-wrap">
            <table class="m-pinned-table">
              <thead>
                <tr><th>Mã · Bậc</th><th>1Y PD</th><th>Z″</th><th>M-Score</th><th>F-Score</th><th>ROE</th><th>ICR</th><th>Cờ đỏ</th></tr>
              </thead>
              <tbody>
                ${list
                  .map(
                    (c) => `
                  <tr>
                    <td>
                      <button type="button" data-action="open-company" data-ticker="${c.ticker}" style="border:0;background:transparent;padding:0;color:var(--m-ink);display:inline-flex;align-items:center;gap:5px;font-family:var(--m-font-num);font-weight:700;">
                        <span>${c.ticker}</span>
                        <span class="m-badge tone-${c.tone}" style="padding:1px 5px;font-size:9.5px;">${c.tier}</span>
                      </button>
                    </td>
                    <td style="font-weight:700;color:${c.pd >= 4 ? "var(--m-high)" : "var(--m-ink)"};">${formatViNum(c.pd, 2)}%</td>
                    <td style="color:var(--m-${c.altmanTone});">${formatViNum(c.altmanZ, 2)}</td>
                    <td style="color:${c.mScore > -1.78 ? "var(--m-high)" : "var(--m-ink-muted)"};">${formatViNum(c.mScore, 2)}</td>
                    <td>${c.fScore}/9</td>
                    <td>${formatViNum(c.roe, 1)}%</td>
                    <td>${formatViNum(c.icr, 1)}×</td>
                    <td style="color:${c.redFlagCount > 0 ? "var(--m-high)" : "var(--m-low)"};font-weight:700;">${c.redFlagCount}</td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>`;
    } else {
      mainContent = `
        <div class="m-card">
          <div class="m-card-head">
            <h2 class="m-card-title">Kết quả (${list.length} DN)</h2>
            <button type="button" data-action="nav-module" data-module="compare" style="border:0;background:transparent;color:var(--m-accent);font-size:11.5px;font-weight:700;">So sánh (${comparePick.length}) →</button>
          </div>
          ${list
            .map((c) => {
              const inCmp = comparePick.includes(c.ticker);
              return `
              <div class="m-row-btn" style="padding:9px 12px;">
                <button type="button" data-action="open-company" data-ticker="${c.ticker}" style="flex:1;min-width:0;border:0;background:transparent;padding:0;text-align:left;color:var(--m-ink);">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <span style="font-family:var(--m-font-num);font-weight:800;font-size:13.5px;color:var(--m-accent);">${c.ticker}</span>
                    <span class="m-badge tone-${c.tone}">${c.tier}</span>
                    <span class="num" style="font-size:11px;color:var(--m-ink-muted);">Z″ ${formatViNum(c.altmanZ, 2)} · F ${c.fScore}/9</span>
                  </div>
                  <div style="font-size:11px;color:var(--m-ink-muted);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${c.name}</div>
                </button>
                <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
                  <div style="text-align:right;">
                    <div class="num" style="font-family:var(--m-font-num);font-size:12.5px;font-weight:700;">${formatViNum(c.pd, 2)}%</div>
                    <div class="num" style="font-size:10px;color:${c.redFlagCount > 0 ? "var(--m-high)" : "var(--m-low)"};">${c.redFlagCount} cờ đỏ</div>
                  </div>
                  <button type="button" data-action="toggle-compare-ticker" data-ticker="${c.ticker}" aria-label="Chọn ${c.ticker} để so sánh" style="width:32px;height:32px;border-radius:7px;border:1px solid ${inCmp ? "var(--m-accent)" : "var(--m-border-strong)"};background:${inCmp ? "var(--m-accent-soft)" : "var(--m-surface)"};color:${inCmp ? "var(--m-accent)" : "var(--m-ink-muted)"};display:inline-flex;align-items:center;justify-content:center;">
                    ${icon(inCmp ? "check" : "compare", 14)}
                  </button>
                </div>
              </div>`;
            })
            .join("")}
        </div>`;
    }

    return `
      <div class="m-stack">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <h1 class="m-page-h1" style="font-size:17px;">Sàng lọc doanh nghiệp</h1>
          <div style="display:flex;gap:6px;">
            <button type="button" class="m-btn-outline" data-action="open-sheet" data-sheet="scr-filter" style="min-height:34px;padding:0 10px;font-size:11.5px;">
              ${icon("sliders", 13)}<span>Bộ lọc${sectorFilter !== "ALL" ? " (1)" : ""}</span>
            </button>
            <button type="button" class="m-btn-outline" data-action="open-sheet" data-sheet="export-toast" style="min-height:34px;padding:0 9px;font-size:11.5px;" aria-label="Xuất CSV / Excel">
              ${icon("download", 13)}
            </button>
          </div>
        </div>

        <div class="m-hscroll" aria-label="Bộ lọc mẫu lưu sẵn">
          ${[
            { id: "ALL", lbl: "Tất cả" },
            { id: "R4R5", lbl: "Rủi ro R4–R5" },
            { id: "DISTRESS", lbl: "Z″ < 1,80" },
            { id: "BENEISH", lbl: "M-Score > −1,78" },
            { id: "REDFLAGS", lbl: "≥ 2 cờ đỏ" },
            { id: "SAFE", lbl: "F-Score ≥ 7" },
          ]
            .map((p) => `<button type="button" class="m-pill" data-action="scr-preset" data-preset="${p.id}" aria-pressed="${preset === p.id}">${p.lbl}</button>`)
            .join("")}
        </div>

        <div class="m-seg" role="group" aria-label="Chế độ xem sàng lọc">
          <button type="button" class="m-seg-btn" data-action="scr-view" data-view="cards" aria-pressed="${view === "cards"}">Thẻ DN</button>
          <button type="button" class="m-seg-btn" data-action="scr-view" data-view="table" aria-pressed="${view === "table"}">Bảng ghim cột</button>
          <button type="button" class="m-seg-btn" data-action="scr-view" data-view="scatter" aria-pressed="${view === "scatter"}">Phân tán Z″/PD</button>
        </div>

        ${mainContent}
      </div>
    `;
  }

  /* ========================================================================
     MODULE 3: HỒ SƠ DOANH NGHIỆP (/companies/[ticker]) — FULL 6 WEB TABS
     ======================================================================== */
  function renderCompany(st) {
    const c = getCompany(st.ticker || "DGC");
    const tab = st.companyTab || "overview";
    const stmtType = st.stmtType || "IS";
    const stmtMode = st.stmtMode || "VND";
    const isWatched = (st.watchlists[st.activeWatchlist] || []).includes(c.ticker);
    const tabs = [
      { id: "overview", lbl: "Tổng quan" },
      { id: "statements", lbl: "BCTC (3 bảng)" },
      { id: "ratios", lbl: "Tỷ số & Ngành" },
      { id: "quality", lbl: "Chất lượng LN" },
      { id: "model", lbl: "Mô hình & SHAP" },
      { id: "lineage", lbl: "Nguồn dữ liệu" },
    ];

    let tabHtml = "";

    if (tab === "overview") {
      tabHtml = `
        <div class="m-card m-card-pad">
          <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;">
            <div>
              <div style="font-size:10.5px;color:var(--m-ink-muted);">XS rủi ro 1 năm</div>
              <div class="num" style="font-family:var(--m-font-num);font-size:16px;font-weight:800;color:${c.tone === "high" ? "var(--m-high)" : "var(--m-ink)"};">${formatViNum(c.pd, 2)}%</div>
              <div class="num" style="font-size:10px;color:var(--m-ink-muted);">${formatViNum(c.lift, 1)}× nền</div>
            </div>
            <div>
              <div style="font-size:10.5px;color:var(--m-ink-muted);">Altman Z″</div>
              <div class="num" style="font-family:var(--m-font-num);font-size:16px;font-weight:800;">${formatViNum(c.altmanZ, 2)}</div>
              <div style="font-size:10px;color:var(--m-${c.altmanTone});font-weight:700;">${c.altmanZone}</div>
            </div>
            <div>
              <div style="font-size:10.5px;color:var(--m-ink-muted);">Merton DTD</div>
              <div class="num" style="font-family:var(--m-font-num);font-size:16px;font-weight:800;">${formatViNum(c.mertonDtd, 2)}σ</div>
              <div class="num" style="font-size:10px;color:var(--m-ink-muted);">P/B ${formatViNum(c.pb, 2)}×</div>
            </div>
          </div>
          <p style="margin:11px 0 0;padding-top:10px;border-top:1px solid var(--m-border);font-size:12px;line-height:1.5;color:var(--m-ink);">${c.verdict}</p>
        </div>

        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <span style="font-size:12.5px;font-weight:700;">Biến động rủi ro 1Y PD &amp; Giá EOD</span>
            <span class="num" style="font-family:var(--m-font-num);font-size:11.5px;font-weight:700;color:${c.priceDelta >= 0 ? "var(--m-low)" : "var(--m-high)"};">${formatInt(c.price)} đ (${c.priceDelta > 0 ? "+" : ""}${formatViNum(c.priceDelta, 1)}%)</span>
          </div>
          ${renderHistorySvg(c.pdHistory, ["Q1/25", "Q2/25", "Q3/25", "Q4/25", "Q1/26", "Q2/26", "Q3/26"], c.tone === "high" ? "--m-high" : "--m-accent", "%")}
        </div>

        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <span style="font-size:12.5px;font-weight:700;">Tường đáo hạn trái phiếu (Bond Wall)</span>
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Đơn vị: tỷ đồng</span>
          </div>
          ${c.bonds
            .map(
              (b) => `
            <div style="margin-bottom:7px;">
              <div style="display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:3px;">
                <span>${b.horizon}</span>
                <span class="num" style="font-family:var(--m-font-num);font-weight:700;">${formatInt(b.amount)} tỷ (${b.share}%)</span>
              </div>
              <div style="height:5px;border-radius:999px;background:var(--m-surface-muted);overflow:hidden;">
                <div style="width:${b.share}%;height:100%;background:${b.horizon.includes("12") && b.share >= 40 ? "var(--m-high)" : "var(--m-accent)"};"></div>
              </div>
            </div>`
            )
            .join("")}
        </div>`;
    } else if (tab === "statements") {
      const rows = c.statements[stmtType] || [];
      tabHtml = `
        <div class="m-seg" role="group" aria-label="Loại báo cáo tài chính">
          <button type="button" class="m-seg-btn" data-action="stmt-type" data-val="IS" aria-pressed="${stmtType === "IS"}">KQKD</button>
          <button type="button" class="m-seg-btn" data-action="stmt-type" data-val="BS" aria-pressed="${stmtType === "BS"}">CĐKT</button>
          <button type="button" class="m-seg-btn" data-action="stmt-type" data-val="CF" aria-pressed="${stmtType === "CF"}">LCTT</button>
        </div>

        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <span style="font-size:11px;color:var(--m-ink-muted);">Ghim cột chỉ tiêu · Chuẩn ${c.taxonomy}</span>
          <div class="m-seg" style="width:auto;">
            <button type="button" class="m-seg-btn" data-action="stmt-mode" data-val="VND" aria-pressed="${stmtMode === "VND"}" style="min-height:28px;padding:0 9px;font-size:10.5px;">Tỷ đ</button>
            <button type="button" class="m-seg-btn" data-action="stmt-mode" data-val="PCT" aria-pressed="${stmtMode === "PCT"}" style="min-height:28px;padding:0 9px;font-size:10.5px;">Tỷ trọng %</button>
          </div>
        </div>

        <div class="m-card">
          <div class="m-pinned-wrap">
            <table class="m-pinned-table">
              <thead>
                <tr><th>Khoản mục</th><th>Q3/26</th><th>Q2/26</th><th>Q1/26</th><th>Q4/25</th></tr>
              </thead>
              <tbody>
                ${rows
                  .map(
                    (r) => `
                  <tr style="font-weight:${r.bold ? "700" : "400"};">
                    <td>
                      ${r.name}
                      ${r.tt99 ? `<span class="m-badge tone-accent" style="margin-left:4px;font-size:9px;padding:0 4px;">TT99</span>` : ""}
                    </td>
                    ${(stmtMode === "VND" ? r.v : r.pct)
                      .map((num) => `<td>${stmtMode === "VND" ? formatInt(num) : `${formatViNum(num, 1)}%`}</td>`)
                      .join("")}
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </div>`;
    } else if (tab === "ratios") {
      tabHtml = `
        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
            <span style="font-size:13px;font-weight:700;">Ngũ giác 5 trụ cột vs Trung vị ngành</span>
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Nét đứt: Ngành</span>
          </div>
          ${renderPentagonSvg(c)}
        </div>

        <div class="m-card m-card-pad">
          <div style="font-size:12.5px;font-weight:700;margin-bottom:8px;">Phân rã cây DuPont (ROE = ${c.dupont.roe})</div>
          <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:7px;text-align:center;">
            <div style="padding:8px 6px;border-radius:8px;background:var(--m-surface-muted);">
              <div style="font-size:10px;color:var(--m-ink-muted);">Biên LN ròng</div>
              <div class="num" style="font-family:var(--m-font-num);font-weight:800;font-size:13.5px;margin-top:3px;">${c.dupont.ros}</div>
            </div>
            <div style="padding:8px 6px;border-radius:8px;background:var(--m-surface-muted);">
              <div style="font-size:10px;color:var(--m-ink-muted);">Vòng quay TS</div>
              <div class="num" style="font-family:var(--m-font-num);font-weight:800;font-size:13.5px;margin-top:3px;">${c.dupont.turnover}</div>
            </div>
            <div style="padding:8px 6px;border-radius:8px;background:var(--m-surface-muted);">
              <div style="font-size:10px;color:var(--m-ink-muted);">Đòn bẩy TS/VCSH</div>
              <div class="num" style="font-family:var(--m-font-num);font-weight:800;font-size:13.5px;margin-top:3px;">${c.dupont.leverage}</div>
            </div>
          </div>
        </div>

        <div class="m-card">
          <div class="m-card-head">
            <span class="m-card-title">Tỷ số &amp; Truy vết công thức</span>
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Chạm để truy nguồn</span>
          </div>
          ${[
            { key: "roe", lbl: "ROE TTM", val: `${formatViNum(c.roe, 1)}%` },
            { key: "roa", lbl: "ROA TTM", val: `${formatViNum(c.roa, 1)}%` },
            { key: "cfoToNi", lbl: "CFO / LNST", val: `${formatViNum(c.cfoToNi, 2)}×` },
            { key: "debtEquity", lbl: "Nợ vay / VCSH", val: `${formatViNum(c.debtEquity, 2)}×` },
            { key: "icr", lbl: "Khả năng trả lãi ICR", val: `${formatViNum(c.icr, 1)}×` },
          ]
            .map(
              (r) => `
            <button type="button" class="m-row-btn" data-action="open-lineage" data-ratio="${r.key}" style="min-height:46px;">
              <span style="font-size:12.5px;font-weight:600;">${r.lbl}</span>
              <span style="display:inline-flex;align-items:center;gap:8px;">
                <span class="num" style="font-family:var(--m-font-num);font-weight:700;">${r.val}</span>
                <span style="color:var(--m-accent);">${icon("link", 14)}</span>
              </span>
            </button>`
            )
            .join("")}
        </div>`;
    } else if (tab === "quality") {
      tabHtml = `
        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span style="font-size:12.5px;font-weight:700;">Lợi nhuận cốt lõi (Core Earnings)</span>
            <span class="m-badge tone-${c.coreEarningsRatio >= 85 ? "low" : "mid"}">${formatViNum(c.coreEarningsRatio, 1)}% EBT</span>
          </div>
          <div style="font-size:11.5px;color:var(--m-ink-muted);margin-top:4px;">Biến dạng phi cốt lõi / Tổng TS: <strong class="num" style="color:var(--m-ink);">${formatViNum(c.nonCoreDistortion, 1)}%</strong></div>
        </div>

        <div class="m-card">
          <div class="m-card-head">
            <span class="m-card-title">Cờ đỏ kế toán (${c.redFlags.length}/10)</span>
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Chạm xem bằng chứng</span>
          </div>
          ${
            c.redFlags.length === 0
              ? `<div class="m-card-pad" style="font-size:12px;color:var(--m-low);display:flex;align-items:center;gap:8px;">${icon("shieldCheck", 16)}<span>Không phát sinh cờ đỏ kế toán kỳ ${st.period}.</span></div>`
              : c.redFlags
                  .map(
                    (rf, idx) => `
              <button type="button" class="m-row-btn" data-action="open-rf" data-rf-idx="${idx}">
                <div style="min-width:0;">
                  <div style="display:flex;align-items:center;gap:6px;">
                    <span class="m-badge tone-${rf.severity === "CRITICAL" || rf.severity === "HIGH" ? "high" : "mid"}">${rf.code}</span>
                    <span style="font-size:12px;font-weight:700;">${rf.title}</span>
                  </div>
                  <div style="font-size:11px;color:var(--m-ink-muted);margin-top:3px;">${rf.evidence}</div>
                </div>
                ${icon("chevronRight", 14)}
              </button>`
                  )
                  .join("")
          }
        </div>

        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <span style="font-size:12.5px;font-weight:700;">Beneish M-Score (8 biến)</span>
            <span class="m-badge tone-${c.mFlag === "Nghi vấn" ? "high" : "low"}">${formatViNum(c.mScore, 2)} · ${c.mFlag}</span>
          </div>
          <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;">
            ${c.beneishVars
              .map(
                (v) => `
              <div style="padding:6px;border-radius:7px;background:${v.flag ? "var(--m-high-soft)" : "var(--m-surface-muted)"};text-align:center;">
                <div style="font-size:9.5px;font-weight:700;color:${v.flag ? "var(--m-high)" : "var(--m-ink-muted)"};">${v.k}</div>
                <div class="num" style="font-family:var(--m-font-num);font-size:11.5px;font-weight:700;color:${v.flag ? "var(--m-high)" : "var(--m-ink)"};margin-top:2px;">${v.v}</div>
              </div>`
              )
              .join("")}
          </div>
        </div>

        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <span style="font-size:12.5px;font-weight:700;">Piotroski F-Score (9 tiêu chí)</span>
            <span class="m-badge tone-${c.fScore >= 7 ? "low" : c.fScore >= 4 ? "mid" : "high"}">${c.fScore}/9 đạt</span>
          </div>
          <div style="display:flex;flex-direction:column;gap:5px;font-size:11.5px;">
            ${PIOTROSKI_LABELS.map(
              (lbl, idx) => `
              <div style="display:flex;justify-content:space-between;align-items:center;padding:4px 0;border-bottom:1px solid var(--m-border);">
                <span style="color:${c.fCriteria[idx] ? "var(--m-ink)" : "var(--m-ink-muted)"};">${lbl}</span>
                <span class="m-badge tone-${c.fCriteria[idx] ? "low" : "high"}" style="font-size:9.5px;">${c.fCriteria[idx] ? "Đạt" : "Không đạt"}</span>
              </div>`
            ).join("")}
          </div>
        </div>`;
    } else if (tab === "model") {
      const maxShap = Math.max(...c.shap.map((s) => Math.abs(s.impact)), 1);
      tabHtml = `
        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <span style="font-size:12.5px;font-weight:700;">Lịch sử Altman Z″ (7 quý)</span>
            <span class="m-badge tone-${c.altmanTone}">Z″ ${formatViNum(c.altmanZ, 2)}</span>
          </div>
          ${renderHistorySvg(c.zHistory, ["Q1/25", "Q2/25", "Q3/25", "Q4/25", "Q1/26", "Q2/26", "Q3/26"], "--m-accent", "")}
        </div>

        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <span style="font-size:12.5px;font-weight:700;">Giải mã XGBoost (SHAP Waterfall)</span>
            <span style="font-size:10.5px;color:var(--m-ink-muted);">Tác động 1Y PD</span>
          </div>
          ${c.shap
            .map((s) => {
              const pct = Math.max(12, Math.round((Math.abs(s.impact) / maxShap) * 100));
              const col = s.dir === "risk" ? "var(--m-high)" : "var(--m-low)";
              return `
                <div style="padding:7px 0;border-bottom:1px solid var(--m-border);">
                  <div style="display:flex;justify-content:space-between;gap:8px;font-size:11.5px;margin-bottom:4px;">
                    <span>${s.label}</span>
                    <span class="num" style="font-family:var(--m-font-num);font-weight:700;color:${col};">${s.impact > 0 ? "+" : ""}${formatViNum(s.impact, 2)}pp</span>
                  </div>
                  <div style="height:6px;border-radius:999px;background:var(--m-surface-muted);overflow:hidden;">
                    <div style="width:${pct}%;height:100%;background:${col};border-radius:999px;"></div>
                  </div>
                </div>`;
            })
            .join("")}
        </div>

        <div class="m-card m-card-pad">
          <div style="font-size:12.5px;font-weight:700;margin-bottom:6px;">Đối chứng cấu trúc thị trường (Merton)</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div style="padding:8px;border-radius:8px;background:var(--m-surface-muted);">
              <div style="font-size:10.5px;color:var(--m-ink-muted);">Merton DTD</div>
              <div class="num" style="font-family:var(--m-font-num);font-size:15px;font-weight:800;">${formatViNum(c.mertonDtd, 2)}σ</div>
            </div>
            <div style="padding:8px;border-radius:8px;background:var(--m-surface-muted);">
              <div style="font-size:10.5px;color:var(--m-ink-muted);">Xác suất vỡ nợ ngụ ý EDF</div>
              <div class="num" style="font-family:var(--m-font-num);font-size:15px;font-weight:800;">${formatViNum(c.edf, 2)}%</div>
            </div>
          </div>
        </div>`;
    } else {
      tabHtml = `
        <div class="m-card">
          <div class="m-card-head">
            <span class="m-card-title">Lịch sử hồ sơ BCTC &amp; Kiểm toán</span>
            <span class="m-badge tone-accent">${c.taxonomy}</span>
          </div>
          ${c.filings
            .map(
              (f) => `
            <div class="m-row-btn" style="flex-direction:column;align-items:flex-start;gap:4px;">
              <div style="display:flex;justify-content:space-between;width:100%;align-items:center;">
                <span style="font-family:var(--m-font-num);font-weight:700;font-size:12.5px;">${f.period} · ${f.status}</span>
                <span style="font-size:10.5px;color:var(--m-ink-muted);">${f.date}</span>
              </div>
              <div style="font-size:11.5px;color:${f.opinion.includes("Ngoại trừ") ? "var(--m-high)" : "var(--m-ink)"};font-weight:600;">Ý kiến: ${f.opinion}</div>
              <div style="font-size:10.5px;color:var(--m-ink-muted);font-family:var(--m-font-num);">Lý do: ${f.reason} · SHA-256: ${f.sha}</div>
            </div>`
            )
            .join("")}
        </div>

        <div class="m-card">
          <div class="m-card-head">
            <span class="m-card-title">Truy xuất nguồn gốc 38 chỉ số</span>
          </div>
          ${RATIO_DICTIONARY.slice(0, 5)
            .map(
              (r) => `
            <button type="button" class="m-row-btn" data-action="open-lineage" data-ratio="${r.key}" style="min-height:46px;">
              <div style="min-width:0;">
                <div style="font-size:12px;font-weight:700;">${r.name}</div>
                <div style="font-size:10.5px;color:var(--m-ink-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:240px;">${r.formula}</div>
              </div>
              <span class="m-badge tone-accent">Truy nguồn</span>
            </button>`
            )
            .join("")}
        </div>`;
    }

    return `
      <div class="m-stack">
        <div class="m-hscroll" aria-label="Đổi nhanh doanh nghiệp">
          ${COMPANIES.map(
            (item) => `<button type="button" class="m-pill" data-action="open-company" data-ticker="${item.ticker}" aria-pressed="${item.ticker === c.ticker}">${item.ticker} · ${item.tier}</button>`
          ).join("")}
        </div>

        <div class="m-card m-card-pad" style="padding-bottom:10px;">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
            <div style="min-width:0;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span style="font-family:var(--m-font-num);font-size:16px;font-weight:800;color:var(--m-accent);">${c.ticker}</span>
                <span class="m-badge tone-${c.tone}">${c.tier} · ${c.positionLabel}</span>
              </div>
              <h1 class="m-page-h1" style="font-size:14.5px;margin-top:4px;">${c.name}</h1>
              <div style="font-size:11px;color:var(--m-ink-muted);margin-top:2px;">${c.exchange} · ${c.sector} · ${c.taxonomy}</div>
            </div>
            <div style="display:flex;gap:5px;flex-shrink:0;">
              <button type="button" class="m-icon-btn" data-action="toggle-watch" data-ticker="${c.ticker}" aria-label="Lưu vào theo dõi" style="color:${isWatched ? "var(--m-mid)" : "var(--m-ink-muted)"};">${icon("star", 16)}</button>
              <button type="button" class="m-icon-btn" data-action="open-sheet" data-sheet="tearsheet" aria-label="Phiếu tóm tắt Tear-Sheet">${icon("fileText", 16)}</button>
            </div>
          </div>

          <div class="m-hscroll" style="margin-top:10px;padding-top:8px;border-top:1px solid var(--m-border);" role="tablist" aria-label="6 tab hồ sơ doanh nghiệp">
            ${tabs
              .map(
                (t) => `<button type="button" role="tab" class="m-pill" data-action="company-tab" data-tab="${t.id}" aria-pressed="${tab === t.id}" style="min-height:34px;font-size:11px;">${t.lbl}</button>`
              )
              .join("")}
          </div>
        </div>

        ${tabHtml}
      </div>
    `;
  }

  /* ========================================================================
     MODULE 4: THEO DÕI & GHI CHÚ (/watchlist)
     ======================================================================== */
  function renderWatchlist(st) {
    const wlNames = Object.keys(st.watchlists);
    const activeName = st.activeWatchlist;
    const tickers = st.watchlists[activeName] || [];
    const noteTicker = st.noteTicker || tickers[0] || "DGC";
    const noteComp = getCompany(noteTicker);
    const noteVal = st.notes[noteTicker] ?? noteComp.note;

    return `
      <div class="m-stack">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <h1 class="m-page-h1" style="font-size:17px;">Danh sách theo dõi</h1>
          <span class="m-badge tone-low">Đồng bộ tài khoản</span>
        </div>

        <div class="m-hscroll" role="group" aria-label="Chọn danh sách theo dõi">
          ${wlNames
            .map(
              (name) => `<button type="button" class="m-pill" data-action="wl-select" data-name="${name}" aria-pressed="${name === activeName}">${name} (${st.watchlists[name].length})</button>`
            )
            .join("")}
        </div>

        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <button type="button" class="m-btn-outline" data-action="wl-to-compare" style="min-height:38px;font-size:11.5px;">${icon("compare", 14)}<span>So sánh nhóm này</span></button>
          <button type="button" class="m-btn-outline" data-action="wl-to-stress" style="min-height:38px;font-size:11.5px;">${icon("activity", 14)}<span>Stress-Test nhóm</span></button>
        </div>

        <div class="m-card">
          ${tickers
            .map((t) => {
              const c = getCompany(t);
              return `
              <div class="m-row-btn" style="padding:9px 12px;">
                <button type="button" data-action="open-company" data-ticker="${t}" style="flex:1;min-width:0;border:0;background:transparent;padding:0;text-align:left;color:var(--m-ink);">
                  <div style="display:flex;align-items:center;gap:6px;">
                    <span style="font-family:var(--m-font-num);font-weight:800;font-size:13.5px;color:var(--m-accent);">${c.ticker}</span>
                    <span class="m-badge tone-${c.tone}">${c.prevTier !== c.tier ? `${c.prevTier}→${c.tier}` : c.tier}</span>
                  </div>
                  <div style="font-size:11px;color:var(--m-ink-muted);margin-top:2px;">${c.positionLabel} · ${c.redFlagCount} cờ đỏ</div>
                </button>
                <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
                  ${renderSparklineSvg(c.pdHistory, c.pdDelta > 0.2 ? "--m-high" : "--m-low")}
                  <button type="button" class="m-pill" data-action="wl-note-ticker" data-ticker="${t}" aria-pressed="${noteTicker === t}" style="min-height:30px;padding:0 8px;font-size:10.5px;">Ghi chú</button>
                </div>
              </div>`;
            })
            .join("")}
        </div>

        <div class="m-card m-card-pad">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <span style="font-size:12.5px;font-weight:700;">Ghi chú phân tích · ${noteTicker}</span>
            <span style="font-size:10.5px;color:var(--m-low);">Tự đồng bộ Cloud</span>
          </div>
          <textarea class="m-input" data-action="wl-note-edit" data-ticker="${noteTicker}" style="min-height:70px;padding:8px 10px;resize:vertical;font-size:12px;">${noteVal}</textarea>
        </div>
      </div>
    `;
  }

  /* ========================================================================
     MODULE 5: CẢNH BÁO & CẤU HÌNH KÊNH (/alerts)
     ======================================================================== */
  function renderAlerts(st) {
    const subTab = st.alertsTab || "inbox";
    const unreadOnly = st.alertsUnreadOnly || false;
    const pendingCount = TRIAGE_ALERTS.filter((a) => !st.reviewedAlerts.has(a.id)).length;
    const items = TRIAGE_ALERTS.filter((a) => !unreadOnly || !st.reviewedAlerts.has(a.id));

    return `
      <div class="m-stack">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <h1 class="m-page-h1" style="font-size:17px;">Trung tâm cảnh báo</h1>
          ${
            subTab === "inbox"
              ? `<button type="button" data-action="alerts-mark-all" style="border:0;background:transparent;color:var(--m-accent);font-size:11.5px;font-weight:700;">Đọc tất cả (${pendingCount})</button>`
              : ""
          }
        </div>

        <div class="m-seg">
          <button type="button" class="m-seg-btn" data-action="alerts-tab" data-tab="inbox" aria-pressed="${subTab === "inbox"}">Hộp thư (${pendingCount})</button>
          <button type="button" class="m-seg-btn" data-action="alerts-tab" data-tab="channels" aria-pressed="${subTab === "channels"}">Kênh &amp; Quy tắc</button>
        </div>

        ${
          subTab === "inbox"
            ? `
          <div style="display:flex;gap:6px;">
            <button type="button" class="m-pill" data-action="alerts-unread" data-val="false" aria-pressed="${!unreadOnly}">Tất cả (${TRIAGE_ALERTS.length})</button>
            <button type="button" class="m-pill" data-action="alerts-unread" data-val="true" aria-pressed="${unreadOnly}">Chưa rà soát (${pendingCount})</button>
          </div>
          <div class="m-card">
            ${
              items.length === 0
                ? `<div class="m-card-pad" style="text-align:center;font-size:12px;color:var(--m-low);">Đã rà soát toàn bộ cảnh báo mới.</div>`
                : items
                    .map((a) => {
                      const done = st.reviewedAlerts.has(a.id);
                      const tone = a.severity === "CRITICAL" || a.severity === "HIGH" ? "high" : a.severity === "POSITIVE" ? "low" : "accent";
                      return `
                      <div class="m-row-btn" style="flex-direction:column;align-items:stretch;gap:6px;opacity:${done ? "0.62" : "1"};">
                        <div style="display:flex;justify-content:space-between;align-items:center;">
                          <div style="display:flex;align-items:center;gap:6px;">
                            <span style="font-family:var(--m-font-num);font-weight:800;font-size:13px;">${a.ticker}</span>
                            <span class="m-badge tone-${tone}">${a.badge}</span>
                            ${done ? `<span class="m-badge tone-low">Đã duyệt</span>` : ""}
                          </div>
                          <span style="font-size:10.5px;color:var(--m-ink-muted);">${a.time}</span>
                        </div>
                        <div style="font-size:12.5px;font-weight:700;">${a.title}</div>
                        <div style="font-size:11.5px;color:var(--m-ink-muted);line-height:1.45;">${a.summary}</div>
                        <div style="display:flex;justify-content:space-between;align-items:center;padding-top:3px;">
                          <button type="button" data-action="toggle-alert-review" data-id="${a.id}" style="border:0;background:transparent;color:var(--m-low);font-size:11px;font-weight:700;padding:4px 0;">${done ? "Đánh dấu chưa đọc" : "Xác nhận đã rà soát"}</button>
                          <button type="button" data-action="open-company" data-ticker="${a.ticker}" style="border:0;background:transparent;color:var(--m-accent);font-size:11px;font-weight:700;padding:4px 0;">Mở hồ sơ ${a.ticker} →</button>
                        </div>
                      </div>`;
                    })
                    .join("")
            }
          </div>`
            : `
          <div class="m-card">
            ${[
              { k: "inApp", title: "Thông báo đẩy trên Mobile & Web", desc: "Nhận ngay khi đổi bậc R1–R5 hoặc nộp BCTC mới." },
              { k: "email", title: "Email Digest hàng ngày (18:00)", desc: "Tổng hợp biến động danh mục theo dõi." },
              { k: "telegram", title: "Telegram Bot (@FinIntelAlerts)", desc: "Chat ID đã liên kết: #84920144." },
              { k: "webhook", title: "Webhook doanh nghiệp (HMAC-SHA256)", desc: "Đẩy sự kiện sang Slack / hệ thống rủi ro nội bộ." },
            ]
              .map(
                (ch) => `
              <div style="padding:11px 12px;border-bottom:1px solid var(--m-border);display:flex;justify-content:space-between;align-items:center;gap:10px;">
                <div style="min-width:0;">
                  <div style="font-size:12.5px;font-weight:700;">${ch.title}</div>
                  <div style="font-size:11px;color:var(--m-ink-muted);margin-top:1px;">${ch.desc}</div>
                </div>
                <button type="button" role="switch" class="m-switch" aria-checked="${st.channels[ch.k]}" aria-label="${ch.title}" data-action="toggle-channel" data-key="${ch.k}">
                  <span class="m-switch-thumb"></span>
                </button>
              </div>`
              )
              .join("")}
            <div class="m-card-pad" style="display:flex;flex-direction:column;gap:8px;">
              <div style="display:flex;justify-content:space-between;font-size:12px;">
                <span style="font-weight:600;">Ngưỡng cảnh báo Merton DTD</span>
                <span class="num" style="font-family:var(--m-font-num);font-weight:700;color:var(--m-accent);">${formatViNum(st.mertonThreshold, 1)}σ</span>
              </div>
              <input type="range" class="m-range" min="1.0" max="3.0" step="0.1" value="${st.mertonThreshold}" data-action="merton-slider" aria-label="Ngưỡng cảnh báo Merton DTD" />
              <button type="button" class="m-btn-outline" data-action="test-webhook">
                ${icon("check", 14)}<span>${st.webhookTested ? "Đã gửi thử Webhook · HTTP 200 OK" : "Gửi thử tín hiệu Webhook"}</span>
              </button>
            </div>
          </div>`
        }
      </div>
    `;
  }

  return {
    icon,
    renderSparklineSvg,
    renderPentagonSvg,
    renderHistorySvg,
    renderOverview,
    renderScreener,
    renderCompany,
    renderWatchlist,
    renderAlerts,
  };
})();
