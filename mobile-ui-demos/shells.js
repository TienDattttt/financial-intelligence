/**
 * FinIntel Mobile UI Studio V2 — 5 Distinct Navigation Shells & Global Interactive Sheets
 * Each shell provides 100% access to ALL 11 FinIntel Web modules via its own researched UX pattern:
 * - C1 Continuity:     5-Tab Bottom Bar (Tổng quan · Sàng lọc · Hồ sơ · Theo dõi · Thêm) + Institutional Directory
 * - C2 Command Cockpit: 3-Tab Bottom Bar + Floating Thumb Command Palette (⌘K) launching all 11 modules & search
 * - C3 Editorial Dossier: 4-Tab Editorial Groups + Top Contextual Sub-Ribbon (no hidden menu)
 * - C4 Pro Terminal:    5-Tab Webull-style Center Action Dock ([⚡ Công cụ]) opening Pro Grid Sheet
 * - C5 Adaptive Native: 4-Tab Native Bar (Hôm nay · Thị trường · Phân tích · Hub) + Bento App-Launcher Hub
 */

window.FININTEL_SHELLS = (() => {
  const {
    ALL_MODULES,
    MARKET_SUMMARY,
    SECTORS,
    COMPANIES,
    RATIO_DICTIONARY,
    TRIAGE_ALERTS,
    COMPLIANCE_DISCLAIMER,
    getCompany,
    formatViNum,
  } = window.FININTEL_DEMO;
  const {
    icon,
    renderOverview,
    renderScreener,
    renderCompany,
    renderWatchlist,
    renderAlerts,
  } = window.FININTEL_MODULES_CORE;
  const {
    renderCompare,
    renderStressTest,
    renderPrivateScoring,
    renderMethodology,
    renderDevelopers,
    renderProfileAndOps,
  } = window.FININTEL_MODULES_PRO;

  function renderModuleBody(st, conceptId) {
    switch (st.module) {
      case "overview":
        return renderOverview(st, conceptId);
      case "screener":
        return renderScreener(st);
      case "company":
        return renderCompany(st);
      case "watchlist":
        return renderWatchlist(st);
      case "alerts":
        return renderAlerts(st);
      case "compare":
        return renderCompare(st);
      case "stress":
        return renderStressTest(st);
      case "private":
        return renderPrivateScoring(st);
      case "methodology":
        return renderMethodology(st);
      case "developers":
        return renderDevelopers(st);
      case "profile":
        return renderProfileAndOps(st);
      case "more-directory":
        return renderDirectoryHub(st, conceptId);
      default:
        return renderOverview(st, conceptId);
    }
  }

  /* ========================================================================
     HUB / DIRECTORY VIEW (Used by C1 "Thêm" tab & C5 "Hub" tab)
     ======================================================================== */
  function renderDirectoryHub(st, conceptId) {
    const isBento = conceptId === "c5";
    const groups = ["Cốt lõi", "Phân tích sâu", "Minh bạch", "Hệ thống"];

    if (isBento) {
      return `
        <div class="m-stack">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <h1 class="m-page-h1">Trung tâm phân hệ</h1>
            <span class="m-badge tone-accent">11/11 Web</span>
          </div>
          <div class="m-hub-grid">
            ${ALL_MODULES.map(
              (m) => `
              <button type="button" class="m-hub-tile ${st.lastRealModule === m.id ? "is-current" : ""}" data-action="nav-module" data-module="${m.id}">
                <div style="width:32px;height:32px;border-radius:10px;background:var(--m-accent-soft);color:var(--m-accent);display:inline-flex;align-items:center;justify-content:center;">
                  ${icon(m.ico, 17)}
                </div>
                <div>
                  <div style="font-size:12.5px;font-weight:700;line-height:1.25;">${m.label}</div>
                  <div style="font-size:10px;color:var(--m-ink-muted);margin-top:2px;font-family:var(--m-font-num);">${m.route}</div>
                </div>
              </button>`
            ).join("")}
          </div>
        </div>`;
    }

    return `
      <div class="m-stack">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <h1 class="m-page-h1" style="font-size:17px;">Toàn bộ phân hệ FinIntel (11/11)</h1>
          <span class="m-badge tone-low">Đủ tính năng Web</span>
        </div>
        ${groups
          .map((g) => {
            const items = ALL_MODULES.filter((m) => m.group === g);
            return `
            <div class="m-card">
              <div class="m-card-head"><span class="m-card-title">${g}</span></div>
              ${items
                .map(
                  (m) => `
                <button type="button" class="m-row-btn" data-action="nav-module" data-module="${m.id}" style="min-height:48px;">
                  <div style="display:flex;align-items:center;gap:10px;">
                    <span style="color:var(--m-accent);">${icon(m.ico, 17)}</span>
                    <div>
                      <div style="font-size:12.5px;font-weight:700;">${m.label}</div>
                      <div style="font-size:10.5px;color:var(--m-ink-muted);font-family:var(--m-font-num);">${m.route}</div>
                    </div>
                  </div>
                  ${icon("chevronRight", 15)}
                </button>`
                )
                .join("")}
            </div>`;
          })
          .join("")}
      </div>`;
  }

  /* ========================================================================
     GLOBAL INTERACTIVE BOTTOM SHEETS (Available in ALL 5 concepts)
     ======================================================================== */
  function renderSheet(st) {
    if (!st.sheet) return "";

    if (st.sheet === "context") {
      return `
        <div class="m-sheet-backdrop" data-action="close-sheet">
          <div class="m-sheet" role="dialog" aria-modal="true" aria-label="Thiết lập kỳ dữ liệu và phạm vi báo cáo">
            <div class="m-sheet-handle"></div>
            <div class="m-sheet-header">
              <h3 class="m-sheet-title">Kỳ dữ liệu, Phạm vi &amp; Độ tươi 3 tầng</h3>
              <button type="button" class="m-sheet-close" data-action="close-sheet" aria-label="Đóng">${icon("close", 16)}</button>
            </div>
            <div style="display:flex;flex-direction:column;gap:12px;">
              <div>
                <div style="font-size:11.5px;font-weight:700;color:var(--m-ink-muted);margin-bottom:6px;">Phạm vi BCTC</div>
                <div class="m-seg">
                  ${["Hợp nhất", "Riêng lẻ"]
                    .map((s) => `<button type="button" class="m-seg-btn" data-action="set-scope" data-val="${s}" aria-pressed="${st.scope === s}">${s}</button>`)
                    .join("")}
                </div>
              </div>
              <div>
                <div style="font-size:11.5px;font-weight:700;color:var(--m-ink-muted);margin-bottom:6px;">Loại kỳ</div>
                <div class="m-seg">
                  ${["TTM", "Theo năm"]
                    .map((p) => `<button type="button" class="m-seg-btn" data-action="set-period-type" data-val="${p}" aria-pressed="${st.periodType === p}">${p}</button>`)
                    .join("")}
                </div>
              </div>
              <div>
                <div style="font-size:11.5px;font-weight:700;color:var(--m-ink-muted);margin-bottom:6px;">Kỳ công bố</div>
                <div class="m-hscroll">
                  ${MARKET_SUMMARY.periods
                    .map((pr) => `<button type="button" class="m-pill" data-action="set-period" data-val="${pr}" aria-pressed="${st.period === pr}">${pr}</button>`)
                    .join("")}
                </div>
              </div>
              <div style="padding:10px 12px;border-radius:10px;background:var(--m-surface-muted);font-size:11px;color:var(--m-ink-muted);">
                <div style="font-weight:700;color:var(--m-ink);margin-bottom:3px;">Độ tươi dữ liệu ba tầng</div>
                <div class="num">BCTC: ${MARKET_SUMMARY.freshness.bctc} · EOD: ${MARKET_SUMMARY.freshness.eod} · Pháp lý: ${MARKET_SUMMARY.freshness.regulatory}</div>
              </div>
              <button type="button" class="m-btn-primary" data-action="close-sheet">Áp dụng toàn ứng dụng</button>
            </div>
          </div>
        </div>`;
    }

    if (st.sheet === "command" || st.sheet === "pro-dock") {
      const q = (st.cmdQuery || "").trim().toUpperCase();
      const matchedTickers = COMPANIES.filter(
        (c) => !q || c.ticker.includes(q) || c.name.toUpperCase().includes(q) || c.sector.toUpperCase().includes(q)
      ).slice(0, 4);
      const matchedMods = ALL_MODULES.filter(
        (m) => !q || m.label.toUpperCase().includes(q) || m.route.toUpperCase().includes(q)
      );
      return `
        <div class="m-sheet-backdrop" data-action="close-sheet">
          <div class="m-sheet" role="dialog" aria-modal="true" aria-label="Tìm kiếm và chuyển nhanh phân hệ">
            <div class="m-sheet-handle"></div>
            <div class="m-sheet-header">
              <h3 class="m-sheet-title">${st.sheet === "pro-dock" ? "Kho công cụ Pro (11/11 phân hệ)" : "Command Launcher · Tìm mã &amp; Phân hệ"}</h3>
              <button type="button" class="m-sheet-close" data-action="close-sheet" aria-label="Đóng">${icon("close", 16)}</button>
            </div>
            <input type="search" class="m-input" data-action="cmd-input" value="${st.cmdQuery || ""}" placeholder="Gõ mã CK (DGC, FPT...) hoặc tên phân hệ..." style="margin-bottom:12px;" />
            <div style="font-size:11px;font-weight:700;color:var(--m-ink-muted);margin-bottom:6px;">Chuyển nhanh phân hệ (${matchedMods.length})</div>
            <div class="m-hub-grid" style="margin-bottom:12px;">
              ${matchedMods
                .map(
                  (m) => `
                <button type="button" class="m-hub-tile ${st.module === m.id ? "is-current" : ""}" data-action="nav-module" data-module="${m.id}" style="min-height:58px;padding:8px 10px;">
                  <div style="display:flex;align-items:center;gap:7px;">
                    <span style="color:var(--m-accent);">${icon(m.ico, 15)}</span>
                    <span style="font-size:11.5px;font-weight:700;line-height:1.2;">${m.label}</span>
                  </div>
                </button>`
                )
                .join("")}
            </div>
            <div style="font-size:11px;font-weight:700;color:var(--m-ink-muted);margin-bottom:6px;">Mở nhanh hồ sơ doanh nghiệp</div>
            <div class="m-card">
              ${matchedTickers
                .map(
                  (c) => `
                <button type="button" class="m-row-btn" data-action="open-company" data-ticker="${c.ticker}" style="min-height:44px;padding:8px 10px;">
                  <div style="display:flex;align-items:center;gap:7px;">
                    <span style="font-family:var(--m-font-num);font-weight:800;color:var(--m-accent);">${c.ticker}</span>
                    <span class="m-badge tone-${c.tone}">${c.tier}</span>
                    <span style="font-size:11.5px;color:var(--m-ink-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:155px;">${c.name}</span>
                  </div>
                  ${icon("arrowUpRight", 14)}
                </button>`
                )
                .join("")}
            </div>
          </div>
        </div>`;
    }

    if (st.sheet === "scr-filter") {
      return `
        <div class="m-sheet-backdrop" data-action="close-sheet">
          <div class="m-sheet" role="dialog" aria-modal="true" aria-label="Bộ lọc đa tiêu chí Sàng lọc">
            <div class="m-sheet-handle"></div>
            <div class="m-sheet-header">
              <h3 class="m-sheet-title">Bộ lọc ngành ICB &amp; Chuẩn mực</h3>
              <button type="button" class="m-sheet-close" data-action="close-sheet" aria-label="Đóng">${icon("close", 16)}</button>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:7px;margin-bottom:14px;">
              <button type="button" class="m-pill" data-action="scr-sector" data-sector="ALL" aria-pressed="${(st.scrSector || "ALL") === "ALL"}">Tất cả ngành</button>
              ${SECTORS.map(
                (s) => `<button type="button" class="m-pill" data-action="scr-sector" data-sector="${s.code}" aria-pressed="${st.scrSector === s.code}">${s.name}</button>`
              ).join("")}
            </div>
            <button type="button" class="m-btn-primary" data-action="close-sheet" style="width:100%;">Xem kết quả sàng lọc</button>
          </div>
        </div>`;
    }

    if (st.sheet === "tearsheet") {
      const c = getCompany(st.ticker || "DGC");
      return `
        <div class="m-sheet-backdrop" data-action="close-sheet">
          <div class="m-sheet" role="dialog" aria-modal="true" aria-label="Phiếu tóm tắt 1 trang">
            <div class="m-sheet-handle"></div>
            <div class="m-sheet-header">
              <div>
                <h3 class="m-sheet-title">Phiếu tóm tắt Tear-Sheet · ${c.ticker}</h3>
                <div style="font-size:11.5px;color:var(--m-ink-muted);margin-top:2px;">${c.name} · ${st.period} (${st.scope})</div>
              </div>
              <button type="button" class="m-sheet-close" data-action="close-sheet" aria-label="Đóng">${icon("close", 16)}</button>
            </div>
            <div style="padding:11px;border-radius:10px;background:var(--m-surface-muted);font-size:12px;line-height:1.5;margin-bottom:12px;">
              <div><strong>Nhóm cảnh báo:</strong> ${c.tier} (${c.positionLabel}) · 1Y PD ${formatViNum(c.pd, 2)}%</div>
              <div><strong>Pháp y:</strong> Altman Z″ ${formatViNum(c.altmanZ, 2)} · M-Score ${formatViNum(c.mScore, 2)} · F-Score ${c.fScore}/9 · ${c.redFlagCount} cờ đỏ</div>
              <div style="margin-top:6px;">${c.verdict}</div>
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <button type="button" class="m-btn-outline" data-action="close-sheet">${icon("download", 14)}<span>Xuất PDF A4</span></button>
              <button type="button" class="m-btn-primary" data-action="close-sheet">${icon("laptop", 14)}<span>Mở trên Desktop</span></button>
            </div>
          </div>
        </div>`;
    }

    if (st.sheet === "export-toast") {
      return `
        <div class="m-sheet-backdrop" data-action="close-sheet">
          <div class="m-sheet" role="dialog" aria-modal="true" aria-label="Xuất dữ liệu">
            <div class="m-sheet-handle"></div>
            <div class="m-sheet-header">
              <h3 class="m-sheet-title">Xuất bảng sàng lọc</h3>
              <button type="button" class="m-sheet-close" data-action="close-sheet" aria-label="Đóng">${icon("close", 16)}</button>
            </div>
            <div style="display:flex;flex-direction:column;gap:8px;">
              <button type="button" class="m-btn-primary" data-action="close-sheet">${icon("download", 15)}<span>Tải Excel chuẩn (.xlsx) · Kèm công thức</span></button>
              <button type="button" class="m-btn-outline" data-action="close-sheet">${icon("download", 15)}<span>Tải CSV UTF-8</span></button>
            </div>
          </div>
        </div>`;
    }

    if (st.sheet.startsWith("lineage:")) {
      const ratioKey = st.sheet.slice("lineage:".length);
      const meta = RATIO_DICTIONARY.find((r) => r.key === ratioKey) || RATIO_DICTIONARY[0];
      const c = getCompany(st.ticker || "DGC");
      return `
        <div class="m-sheet-backdrop" data-action="close-sheet">
          <div class="m-sheet" role="dialog" aria-modal="true" aria-label="Ngăn kéo truy xuất nguồn gốc công thức">
            <div class="m-sheet-handle"></div>
            <div class="m-sheet-header">
              <div>
                <span class="m-badge tone-accent">Source Lineage · ${c.ticker}</span>
                <h3 class="m-sheet-title" style="margin-top:5px;">${meta.name}</h3>
              </div>
              <button type="button" class="m-sheet-close" data-action="close-sheet" aria-label="Đóng">${icon("close", 16)}</button>
            </div>
            <div style="display:flex;flex-direction:column;gap:9px;font-size:12px;">
              <div style="padding:10px;border-radius:9px;background:var(--m-surface-muted);font-family:var(--m-font-num);font-size:11.5px;">
                <div style="font-family:var(--m-font-body);font-size:10.5px;font-weight:700;color:var(--m-ink-muted);margin-bottom:3px;">Công thức chuẩn DuckDB / Polars</div>
                ${meta.formula}
              </div>
              <div style="padding:10px;border-radius:9px;background:var(--m-surface-muted);font-size:11.5px;">
                <div style="font-size:10.5px;font-weight:700;color:var(--m-ink-muted);margin-bottom:3px;">Hồ sơ gốc &amp; hàm băm kiểm chứng</div>
                BCTC ${st.scope} ${st.period} · Chuẩn ${c.taxonomy} · SHA-256: <span class="num" style="font-family:var(--m-font-num);">${c.filings[0]?.sha || "9f3a8c...41d2"}</span>
              </div>
              <button type="button" class="m-btn-primary" data-action="close-sheet">Đóng ngăn kéo nguồn</button>
            </div>
          </div>
        </div>`;
    }

    if (st.sheet.startsWith("rf:")) {
      const idx = Number(st.sheet.slice(3));
      const c = getCompany(st.ticker || "DGC");
      const rf = c.redFlags[idx];
      if (!rf) return "";
      return `
        <div class="m-sheet-backdrop" data-action="close-sheet">
          <div class="m-sheet" role="dialog" aria-modal="true" aria-label="Bằng chứng cờ đỏ">
            <div class="m-sheet-handle"></div>
            <div class="m-sheet-header">
              <div>
                <span class="m-badge tone-high">${rf.code} · ${c.ticker}</span>
                <h3 class="m-sheet-title" style="margin-top:5px;">${rf.title}</h3>
              </div>
              <button type="button" class="m-sheet-close" data-action="close-sheet" aria-label="Đóng">${icon("close", 16)}</button>
            </div>
            <p style="margin:0 0 10px;font-size:12.5px;line-height:1.5;">${rf.evidence}</p>
            <div style="padding:10px;border-radius:9px;background:var(--m-surface-muted);font-family:var(--m-font-num);font-size:11px;margin-bottom:12px;">
              ${rf.formula}
            </div>
            <button type="button" class="m-btn-primary" data-action="close-sheet" style="width:100%;">Đã hiểu · Quay lại</button>
          </div>
        </div>`;
    }

    return "";
  }

  /* ========================================================================
     5 DISTINCT SHELL RENDERERS
     ======================================================================== */
  function renderShell(conceptId, st) {
    const pendingAlerts = TRIAGE_ALERTS.filter((a) => !st.reviewedAlerts.has(a.id)).length;
    const mod = st.module || "overview";

    // --- CONCEPT 1: CONTINUITY (5-Tab Bottom Bar + Directory) ---
    if (conceptId === "c1") {
      const inMore = !["overview", "screener", "company", "watchlist"].includes(mod);
      return `
        <div class="m-topbar">
          <div style="display:flex;align-items:center;gap:6px;font-weight:700;font-size:14.5px;">
            <span style="width:23px;height:23px;border-radius:5px;background:var(--m-accent);color:var(--m-accent-fg);display:inline-flex;align-items:center;justify-content:center;">${icon("brandMark", 13)}</span>
            <span>FinIntel</span>
          </div>
          <div class="m-topbar-actions">
            <button type="button" class="m-context-btn" data-action="open-sheet" data-sheet="context">
              ${icon("sliders", 12)}<span class="num">${st.scope === "Hợp nhất" ? "HN" : "RL"}·${st.period.replace("20", "")}</span>
            </button>
            <button type="button" class="m-icon-btn" data-action="open-sheet" data-sheet="command" aria-label="Tìm kiếm">${icon("search", 15)}</button>
            <button type="button" class="m-icon-btn" data-action="nav-module" data-module="alerts" aria-label="Cảnh báo">
              ${icon("bell", 15)}
              ${pendingAlerts ? `<span class="m-tab-dot" style="top:-3px;right:-3px;">${pendingAlerts}</span>` : ""}
            </button>
          </div>
        </div>
        <div class="device-scroll">
          ${renderModuleBody(st, "c1")}
          <div class="m-disclaimer">${COMPLIANCE_DISCLAIMER}</div>
        </div>
        <nav class="m-tabbar cols-5" aria-label="Điều hướng FinIntel Continuity">
          ${[
            { id: "overview", lbl: "Tổng quan", ico: "dashboard" },
            { id: "screener", lbl: "Sàng lọc", ico: "filter" },
            { id: "company", lbl: "Hồ sơ", ico: "building" },
            { id: "watchlist", lbl: "Theo dõi", ico: "bookmark" },
            { id: "more-directory", lbl: "Thêm", ico: "menu", active: inMore },
          ]
            .map(
              (t) => `<button type="button" class="m-tab-btn" data-action="nav-module" data-module="${t.id}" aria-current="${(t.active ?? mod === t.id) ? "page" : "false"}">${icon(t.ico, 18)}<span>${t.lbl}</span></button>`
            )
            .join("")}
        </nav>
        ${renderSheet(st)}`;
    }

    // --- CONCEPT 2: COMMAND COCKPIT (3-Tab + Thumb Floating Command Launcher ⌘K) ---
    if (conceptId === "c2") {
      const currentLabel = ALL_MODULES.find((m) => m.id === mod)?.label || "Tổng quan";
      return `
        <div class="m-topbar">
          <div style="display:flex;align-items:center;gap:7px;">
            <span style="font-family:var(--m-font-num);font-weight:800;font-size:13.5px;color:var(--m-accent);">FININTEL</span>
            <span class="m-badge tone-neutral">${currentLabel}</span>
          </div>
          <button type="button" class="m-context-btn" data-action="open-sheet" data-sheet="context">
            ${icon("sliders", 12)}<span class="num">${st.period.replace("20", "")} · ${st.periodType}</span>
          </button>
        </div>
        <div class="device-scroll">
          ${renderModuleBody(st, "c2")}
          <div class="m-disclaimer">${COMPLIANCE_DISCLAIMER}</div>
        </div>
        <div class="c2-cmd-wrap">
          <button type="button" class="c2-cmd-pill" data-action="open-sheet" data-sheet="command">
            <span style="display:inline-flex;align-items:center;gap:8px;">${icon("search", 15)}<span>Chuyển 11 phân hệ · Tìm 685 mã...</span></span>
            <span class="m-badge tone-accent">⌘K</span>
          </button>
        </div>
        <nav class="m-tabbar cols-3" aria-label="Điều hướng Command Cockpit">
          ${[
            { id: "overview", lbl: "Tổng quan", ico: "dashboard" },
            { id: "alerts", lbl: "Triage", ico: "shieldAlert", badge: pendingAlerts },
            { id: "watchlist", lbl: "Theo dõi", ico: "bookmark" },
          ]
            .map(
              (t) => `<button type="button" class="m-tab-btn" data-action="nav-module" data-module="${t.id}" aria-current="${mod === t.id ? "page" : "false"}">${icon(t.ico, 19)}<span>${t.lbl}</span>${t.badge ? `<span class="m-tab-dot">${t.badge}</span>` : ""}</button>`
            )
            .join("")}
        </nav>
        ${renderSheet(st)}`;
    }

    // --- CONCEPT 3: EDITORIAL DOSSIER (4-Tab Topic Groups + Top Contextual Sub-Ribbon) ---
    if (conceptId === "c3") {
      const groupDefs = [
        { id: "market", lbl: "Thị trường", ico: "book", mods: ["overview", "screener"] },
        { id: "dossier", lbl: "Hồ sơ", ico: "fileText", mods: ["company", "compare"] },
        { id: "tools", lbl: "Công cụ", ico: "activity", mods: ["stress", "private", "methodology"] },
        { id: "personal", lbl: "Cá nhân", ico: "user", mods: ["watchlist", "alerts", "developers", "profile"] },
      ];
      const activeGroup = groupDefs.find((g) => g.mods.includes(mod)) || groupDefs[0];
      return `
        <div class="m-topbar">
          <span style="font-family:var(--font-serif);font-size:18px;font-weight:700;letter-spacing:-0.02em;">FinIntel Dossier</span>
          <div class="m-topbar-actions">
            <button type="button" class="m-context-btn" data-action="open-sheet" data-sheet="context">${st.period.replace("20", "")} · ${st.scope === "Hợp nhất" ? "HN" : "RL"}</button>
            <button type="button" class="m-icon-btn" data-action="open-sheet" data-sheet="command" aria-label="Tìm kiếm">${icon("search", 15)}</button>
          </div>
        </div>
        <div class="m-subribbon" aria-label="Phân nhánh trong nhóm ${activeGroup.lbl}">
          ${activeGroup.mods
            .map((mid) => {
              const info = ALL_MODULES.find((x) => x.id === mid);
              return `<button type="button" class="m-pill" data-action="nav-module" data-module="${mid}" aria-pressed="${mod === mid}" style="min-height:32px;font-size:11px;">${info ? info.label : mid}</button>`;
            })
            .join("")}
        </div>
        <div class="device-scroll">
          ${renderModuleBody(st, "c3")}
          <div class="m-disclaimer">${COMPLIANCE_DISCLAIMER}</div>
        </div>
        <nav class="m-tabbar cols-4" aria-label="Điều hướng Editorial Dossier">
          ${groupDefs
            .map(
              (g) => `<button type="button" class="m-tab-btn" data-action="nav-module" data-module="${g.mods[0]}" aria-current="${activeGroup.id === g.id ? "page" : "false"}">${icon(g.ico, 18)}<span>${g.lbl}</span>${g.id === "personal" && pendingAlerts ? `<span class="m-tab-dot">${pendingAlerts}</span>` : ""}</button>`
            )
            .join("")}
        </nav>
        ${renderSheet(st)}`;
    }

    // --- CONCEPT 4: PRO TERMINAL CENTER-DOCK (Webull / TradingView Center Action Dock) ---
    if (conceptId === "c4") {
      return `
        <div class="m-topbar">
          <div style="display:flex;align-items:center;gap:6px;">
            <span style="font-family:var(--m-font-num);font-weight:800;font-size:13.5px;">FinIntel Quant</span>
            <span class="m-badge tone-accent">LIVE PIT</span>
          </div>
          <div class="m-topbar-actions">
            <button type="button" class="m-context-btn" data-action="open-sheet" data-sheet="context">${st.period.replace("20", "")}</button>
            <button type="button" class="m-icon-btn" data-action="open-sheet" data-sheet="command" aria-label="Tìm kiếm">${icon("search", 15)}</button>
          </div>
        </div>
        <div class="device-scroll">
          ${renderModuleBody(st, "c4")}
          <div class="m-disclaimer">${COMPLIANCE_DISCLAIMER}</div>
        </div>
        <nav class="m-tabbar cols-5" aria-label="Điều hướng Pro Terminal Dock">
          <button type="button" class="m-tab-btn" data-action="nav-module" data-module="overview" aria-current="${mod === "overview" ? "page" : "false"}">${icon("dashboard", 18)}<span>Thị trường</span></button>
          <button type="button" class="m-tab-btn" data-action="nav-module" data-module="screener" aria-current="${mod === "screener" ? "page" : "false"}">${icon("table", 18)}<span>Sàng lọc</span></button>
          <button type="button" class="c4-center-btn" data-action="open-sheet" data-sheet="pro-dock" aria-label="Mở kho công cụ Pro (11 phân hệ)">
            <span class="c4-center-orb">${icon("zap", 16)}</span>
            <span>Công cụ</span>
          </button>
          <button type="button" class="m-tab-btn" data-action="nav-module" data-module="company" aria-current="${mod === "company" ? "page" : "false"}">${icon("building", 18)}<span>Hồ sơ</span></button>
          <button type="button" class="m-tab-btn" data-action="nav-module" data-module="watchlist" aria-current="${mod === "watchlist" ? "page" : "false"}">${icon("bookmark", 18)}<span>Theo dõi</span></button>
        </nav>
        ${renderSheet(st)}`;
    }

    // --- CONCEPT 5: ADAPTIVE NATIVE SUPER-APP (4-Tab Hybrid-Shell + Bento Hub) ---
    const isMarket = ["screener", "company"].includes(mod);
    const isAnalyze = ["stress", "compare", "private"].includes(mod);
    const isHub = ["more-directory", "watchlist", "alerts", "methodology", "developers", "profile"].includes(mod);
    return `
      <div class="m-topbar" style="border-bottom:0;padding-bottom:6px;">
        <span style="font-size:19px;font-weight:800;letter-spacing:-0.03em;">FinIntel</span>
        <div class="m-topbar-actions">
          <button type="button" class="m-context-btn" data-action="open-sheet" data-sheet="context" style="border-radius:999px;">${st.period.replace("20", "")} · ${st.scope === "Hợp nhất" ? "HN" : "RL"}</button>
          <button type="button" class="m-icon-btn" data-action="open-sheet" data-sheet="command" aria-label="Tìm kiếm" style="border-radius:999px;">${icon("search", 15)}</button>
          <button type="button" class="m-icon-btn" data-action="nav-module" data-module="alerts" aria-label="Cảnh báo" style="border-radius:999px;">
            ${icon("bell", 15)}
            ${pendingAlerts ? `<span class="m-tab-dot" style="top:-2px;right:-2px;">${pendingAlerts}</span>` : ""}
          </button>
        </div>
      </div>
      ${
        isMarket || isAnalyze
          ? `<div class="m-subribbon" style="border-top:1px solid var(--m-border);">
              ${(isMarket ? ["screener", "company"] : ["stress", "compare", "private"])
                .map((mid) => {
                  const info = ALL_MODULES.find((x) => x.id === mid);
                  return `<button type="button" class="m-pill" data-action="nav-module" data-module="${mid}" aria-pressed="${mod === mid}" style="min-height:32px;font-size:11px;">${info.label}</button>`;
                })
                .join("")}
            </div>`
          : ""
      }
      <div class="device-scroll">
        ${renderModuleBody(st, "c5")}
        <div class="m-disclaimer">${COMPLIANCE_DISCLAIMER}</div>
      </div>
      <nav class="m-tabbar cols-4" aria-label="Điều hướng Adaptive Native Super-App">
        <button type="button" class="m-tab-btn" data-action="nav-module" data-module="overview" aria-current="${mod === "overview" ? "page" : "false"}">${icon("home", 19)}<span>Hôm nay</span></button>
        <button type="button" class="m-tab-btn" data-action="nav-module" data-module="screener" aria-current="${isMarket ? "page" : "false"}">${icon("compass", 19)}<span>Thị trường</span></button>
        <button type="button" class="m-tab-btn" data-action="nav-module" data-module="stress" aria-current="${isAnalyze ? "page" : "false"}">${icon("activity", 19)}<span>Phân tích</span></button>
        <button type="button" class="m-tab-btn" data-action="nav-module" data-module="more-directory" aria-current="${isHub ? "page" : "false"}">${icon("menu", 19)}<span>Hub 11</span></button>
      </nav>
      ${renderSheet(st)}`;
  }

  return { renderShell };
})();
