/**
 * FinIntel Continuity Mobile — Figma Handoff Studio Interactive Controller
 * Powers all 5 Workspace Modes: Artboards (34), Interactive Prototype, Components & Tokens,
 * Motion & Gesture Lab, and User Flows & Dev Export.
 */

(() => {
  const D = window.FININTEL_HANDOFF_DATA;
  const S = window.FININTEL_SCREENS;
  const { ICONS } = D;

  const state = {
    wsMode: "artboards",
    theme: "light",
    redlines: false,
    // Artboards mode
    groupFilter: "all",
    zoom: "55",
    selectedArtboard: "S05",
    // Prototype mode
    protoScreen: "S05",
    prevScreen: "S05",
    viewport: "390",
    platform: "ios",
    simState: "normal",
    offline: false,
    role: "INTERNAL_OPS",
    // Live Continuity App state
    period: "Q3/2026",
    scope: "consolidated",
    ticker: "DGC",
    handoffDismissed: false,
    screenerView: "cards",
    screenerChip: "all",
    sectorFilter: null,
    compareTickers: ["DGC", "FPT", "HPG"],
    bctcStmt: "BS",
    bctcMode: "val",
    sourceMetric: "ROE (Tỷ suất sinh lời trên VCSH)",
    searchQuery: "",
    alertsRead: false,
    webhookTested: false,
    stressRate: 300,
    stressRev: -15,
    pinnedStressA: null,
    privateIdx: 0,
    methodTab: "model",
    loginEmail: "minhtuan@finintel.vn",
    loginErr: false,
    showPass: false,
    pdplChecked: true,
    flashDelta: null,
    phoneToast: null,
    // Components mode
    compState: "default",
    // Motion mode
    slowMo: false,
    reducedMotion: false,
    motionActive: { sheet: false, push: false, press: false, flash: 0, toast: false },
    // Flows checklist
    checkedItems: { "chk-1": true, "chk-2": true, "chk-3": true },
    globalToast: null,
  };

  let phoneToastTimer = null;
  let globalToastTimer = null;

  function showGlobalToast(msg) {
    state.globalToast = msg;
    renderGlobalToast();
    clearTimeout(globalToastTimer);
    globalToastTimer = setTimeout(() => {
      state.globalToast = null;
      renderGlobalToast();
    }, 2600);
  }

  function showPhoneToast(msg) {
    state.phoneToast = msg;
    clearTimeout(phoneToastTimer);
    phoneToastTimer = setTimeout(() => {
      state.phoneToast = null;
      if (state.wsMode === "prototype") renderProtoPhoneOnly();
    }, 3200);
  }

  function copyText(text, label) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
    showGlobalToast(`Đã sao chép ${label}`);
  }

  function renderGlobalToast() {
    const host = document.getElementById("global-toast-host");
    if (!host) return;
    host.innerHTML = state.globalToast ? `<div class="ws-toast-global" role="status">${state.globalToast}</div>` : "";
  }

  function syncTopChrome() {
    document.querySelectorAll("[data-ws-mode]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.getAttribute("data-ws-mode") === state.wsMode);
    });
    const themeBtn = document.getElementById("btn-global-theme");
    const themeIco = document.getElementById("theme-ico");
    const themeLbl = document.getElementById("theme-lbl");
    if (themeBtn && themeIco && themeLbl) {
      themeBtn.classList.toggle("is-on", state.theme === "dark");
      themeIco.innerHTML = state.theme === "dark" ? ICONS.sun : ICONS.moon;
      themeLbl.textContent = state.theme === "dark" ? "Đang: Tối" : "Đang: Sáng";
    }
    const redBtn = document.getElementById("btn-global-redlines");
    const redIco = document.getElementById("redline-ico");
    if (redBtn && redIco) {
      redBtn.classList.toggle("is-on", state.redlines);
      redIco.innerHTML = ICONS.grid;
    }
  }

  /* ========================================================================
     MODE 1: FIGMA ARTBOARDS (34 SCREENS) + DEV MODE INSPECTOR
     ======================================================================== */

  function buildSpecSnippet(spec) {
    return `// ${spec.id} · ${spec.title}
// Route: ${spec.webRoute} | DeepLink: ${spec.deepLink}
export const ${spec.id}Tokens = {
  theme: "${state.theme}",
  gutter: 14,
  touchMin: { ios: 44, android: 48 },
  tokens: [${spec.tokens.map((t) => `"${t}"`).join(", ")}],
  motion: { duration: 260, easing: [0.22, 1, 0.36, 1] },
};`;
  }

  function renderArtboardsMode() {
    const groupsOrder = [
      { id: "auth", title: "Nhóm A — Xác thực & Khởi tạo (Auth Gate)" },
      { id: "core", title: "Nhóm B — 5 Tab Cốt lõi & Lớp phủ Toàn cục" },
      { id: "company", title: "Nhóm C — Hồ sơ Doanh nghiệp (6 Tab), Tear-Sheet & SourceDrawer" },
      { id: "pro", title: "Nhóm D — Cảnh báo, So sánh, Stress-Test & DN Tư nhân" },
      { id: "system", title: "Nhóm E — Minh bạch, Developers API, PDPL & Ops QA" },
      { id: "edge", title: "Nhóm F — 6 Trạng thái Hệ thống & Biên (System States)" },
    ];
    const visibleGroups = state.groupFilter === "all" ? groupsOrder : groupsOrder.filter((g) => g.id === state.groupFilter);
    const activeSpec = D.SCREEN_SPECS.find((s) => s.id === state.selectedArtboard) || D.SCREEN_SPECS[4];
    const snippet = buildSpecSnippet(activeSpec);

    const artboardState = {
      ...state,
      simState: "normal",
      phoneToast: null,
      flashDelta: null,
      ticker: "DGC",
      offline: false,
      role: "INTERNAL_OPS",
    };

    const groupsHtml = visibleGroups
      .map((g) => {
        const items = D.SCREEN_SPECS.filter((s) => s.group === g.id);
        return `
          <section class="figma-group">
            <div class="figma-group-head">
              <h2>${g.title}</h2>
              <span class="figma-group-meta">${items.length} artboards · 390×844pt</span>
            </div>
            <div class="figma-artboards-grid zoom-${state.zoom}">
              ${items
                .map(
                  (spec) => `
                <div class="artboard-slot ${state.selectedArtboard === spec.id ? "is-selected" : ""}" data-select-artboard="${spec.id}">
                  <div class="artboard-label">
                    <span class="artboard-code">${spec.id}</span>
                    <span class="artboard-name" title="${spec.title}">${spec.title}</span>
                  </div>
                  <div class="artboard-viewport-wrap">
                    <div class="artboard-scaler">
                      ${S.renderScreen(spec.id, artboardState)}
                    </div>
                  </div>
                </div>
              `
                )
                .join("")}
            </div>
          </section>
        `;
      })
      .join("");

    return `
      <div class="ws-subbar">
        <div class="ws-pill-row">
          ${D.SCREEN_GROUPS.map(
            (g) => `<button type="button" class="ws-chip ${state.groupFilter === g.id ? "is-active" : ""}" data-filter-group="${g.id}">${g.label}</button>`
          ).join("")}
        </div>
        <div class="ws-pill-row">
          <span style="font-size:12px;color:#475569;font-weight:600;">Thu phóng Canvas:</span>
          <button type="button" class="ws-chip ${state.zoom === "55" ? "is-active" : ""}" data-zoom="55">55%</button>
          <button type="button" class="ws-chip ${state.zoom === "72" ? "is-active" : ""}" data-zoom="72">72%</button>
          <button type="button" class="ws-chip ${state.zoom === "100" ? "is-active" : ""}" data-zoom="100">100%</button>
        </div>
      </div>

      <div class="canvas-layout">
        <div class="figma-board-area">${groupsHtml}</div>
        <aside class="dev-inspector" aria-label="Bảng thông số Figma Dev Mode">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
            <span class="artboard-code">${activeSpec.id}</span>
            <button type="button" class="ws-btn ws-btn-primary" style="height:30px;font-size:12px;" data-open-proto="${activeSpec.id}">Chạy trong Prototype</button>
          </div>
          <h3>${activeSpec.title}</h3>
          <div class="dev-route-line">Web: ${activeSpec.webRoute} · Deep: ${activeSpec.deepLink}</div>

          <div class="dev-block">
            <div class="dev-block-title">Cấu trúc Bố cục (390×844pt / 375×812pt)</div>
            <p class="dev-kv">${activeSpec.layout}</p>
          </div>

          <div class="dev-block">
            <div class="dev-block-title">API Endpoints Liên kết</div>
            <div class="dev-tag-list">${activeSpec.api.map((a) => `<span class="dev-tag">${a}</span>`).join("")}</div>
          </div>

          <div class="dev-block">
            <div class="dev-block-title">Design Tokens Cốt lõi</div>
            <div class="dev-tag-list">${activeSpec.tokens.map((t) => `<span class="dev-tag">${t}</span>`).join("")}</div>
          </div>

          <div class="dev-block">
            <div class="dev-block-title">Trạng thái Bắt buộc (States)</div>
            <div class="dev-tag-list">${activeSpec.states.map((st) => `<span class="dev-tag">${st}</span>`).join("")}</div>
          </div>

          <div class="dev-block">
            <div class="dev-block-title">Cử chỉ &amp; Tương tác</div>
            <div class="dev-tag-list">${activeSpec.gestures.map((gs) => `<span class="dev-tag">${gs}</span>`).join("")}</div>
          </div>

          <div class="dev-block">
            <div class="dev-block-title">Trợ năng (WCAG 2.2 AA &amp; Screen Reader)</div>
            <p class="dev-kv">${activeSpec.a11y}</p>
          </div>

          <div class="dev-block">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
              <div class="dev-block-title" style="margin:0;">Token Handoff Snippet</div>
              <button type="button" class="ws-btn" style="height:26px;font-size:11px;padding:0 8px;" data-copy-spec="${activeSpec.id}">Sao chép</button>
            </div>
            <pre class="dev-code">${snippet}</pre>
          </div>
        </aside>
      </div>
    `;
  }

  /* ========================================================================
     MODE 2: INTERACTIVE CLICKABLE PROTOTYPE + LIVE STATE SIMULATOR
     ======================================================================== */

  function renderPrototypeMode() {
    const activeSpec = D.SCREEN_SPECS.find((s) => s.id === state.protoScreen) || D.SCREEN_SPECS[4];
    return `
      <div class="proto-layout">
        <aside class="proto-panel">
          <h3>Điều hướng nhanh 34 Màn hình</h3>
          <div class="proto-route-list">
            ${D.SCREEN_SPECS.map(
              (sp) => `
              <button type="button" class="proto-route-btn ${state.protoScreen === sp.id ? "is-active" : ""}" data-proto-jump="${sp.id}">
                <span class="proto-route-code">${sp.id}</span>
                <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${sp.title}</span>
              </button>
            `
            ).join("")}
          </div>
        </aside>

        <section class="proto-stage-center">
          <div class="ws-pill-row" style="justify-content:center;">
            <button type="button" class="ws-chip ${state.viewport === "390" ? "is-active" : ""}" data-vp="390">390×844 (Chuẩn)</button>
            <button type="button" class="ws-chip ${state.viewport === "375" ? "is-active" : ""}" data-vp="375">375×812 (Compact)</button>
            <button type="button" class="ws-chip ${state.platform === "ios" ? "is-active" : ""}" data-plat="ios">iOS HIG</button>
            <button type="button" class="ws-chip ${state.platform === "android" ? "is-active" : ""}" data-plat="android">Android M3</button>
            <button type="button" class="ws-btn" style="height:28px;font-size:11.5px;" data-proto-reset>Đặt lại</button>
          </div>

          <div class="phone-bezel">
            <div class="phone-screen-frame w-${state.viewport}" id="proto-phone-host">
              ${S.renderScreen(state.protoScreen, state)}
            </div>
          </div>

          <div style="font-size:12px;color:#475569;text-align:center;">
            Bấm trực tiếp mọi nút, tab, thanh trượt Stress-Test, BCTC, SourceDrawer và Context Pill trên điện thoại.
          </div>
        </section>

        <aside class="proto-panel" style="display:flex;flex-direction:column;gap:14px;">
          <div>
            <h3>Bộ Giả lập Trạng thái (State Simulator)</h3>
            <div style="display:flex;flex-wrap:wrap;gap:6px;">
              <button type="button" class="ws-chip ${state.simState === "normal" ? "is-active" : ""}" data-sim="normal">Bình thường</button>
              <button type="button" class="ws-chip ${state.simState === "skeleton" ? "is-active" : ""}" data-sim="skeleton">Skeleton</button>
              <button type="button" class="ws-chip ${state.simState === "empty" ? "is-active" : ""}" data-sim="empty">Empty</button>
              <button type="button" class="ws-chip ${state.simState === "error" ? "is-active" : ""}" data-sim="error">Error Retry</button>
            </div>
          </div>

          <div>
            <div class="dev-block-title">Mạng &amp; Phân quyền RBAC</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;">
              <button type="button" class="ws-chip ${state.offline ? "is-active" : ""}" data-sim-offline>Ngoại tuyến (E04)</button>
              <button type="button" class="ws-chip ${state.role === "INTERNAL_OPS" ? "is-active" : ""}" data-sim-role="INTERNAL_OPS">Role: INTERNAL_OPS</button>
              <button type="button" class="ws-chip ${state.role === "ANALYST" ? "is-active" : ""}" data-sim-role="ANALYST">Role: ANALYST</button>
            </div>
          </div>

          <div>
            <div class="dev-block-title">Chuyển nhanh Mã Doanh nghiệp</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;">
              ${D.COMPANIES.map(
                (c) => `<button type="button" class="ws-chip ${state.ticker === c.ticker ? "is-active" : ""}" data-sim-ticker="${c.ticker}">${c.ticker} (${c.tier})</button>`
              ).join("")}
            </div>
          </div>

          <div class="dev-block" style="padding-bottom:0;">
            <div class="dev-block-title">Đang xem: ${activeSpec.id} · ${activeSpec.title}</div>
            <p class="dev-kv"><strong>Web Route:</strong> <span class="num">${activeSpec.webRoute}</span></p>
            <p class="dev-kv"><strong>Bố cục:</strong> ${activeSpec.layout}</p>
            <p class="dev-kv" style="margin-bottom:0;"><strong>Trợ năng:</strong> ${activeSpec.a11y}</p>
          </div>
        </aside>
      </div>
    `;
  }

  function renderProtoPhoneOnly() {
    const host = document.getElementById("proto-phone-host");
    if (!host) return;
    host.innerHTML = S.renderScreen(state.protoScreen, state);
  }

  /* ========================================================================
     MODE 3: COMPONENT LIBRARY (18 PRIMITIVES) & W3C DESIGN TOKENS
     ======================================================================== */

  function renderComponentsMode() {
    const isDark = state.theme === "dark";
    const themeCls = isDark ? "dark" : "";
    const cs = state.compState;
    return `
      <div class="page-wrap">
        <section class="spec-card">
          <h2>1. Hệ thống Màu sắc Light / Dark Parity (1:1 với FinIntel Web)</h2>
          <p class="spec-card-desc">Bấm vào bất kỳ ô token nào để sao chép biến CSS. Tất cả cặp màu đạt chuẩn WCAG 2.2 AA (≥ 4.5:1) và tuyệt đối không dùng đổ bóng phát sáng màu trên nền tối.</p>
          <div class="token-swatch-grid">
            ${D.COLOR_TOKENS_LIST.map(
              (c) => `
              <button type="button" class="swatch-item" data-copy-token="var(${c.token})">
                <div class="swatch-split">
                  <div style="background:${c.light};" title="Light: ${c.light}"></div>
                  <div style="background:${c.dark};" title="Dark: ${c.dark}"></div>
                </div>
                <div>
                  <div class="num" style="font-size:12px;font-weight:700;color:#0f172a;">${c.token}</div>
                  <div style="font-size:11.5px;color:#475569;">${c.role}</div>
                  <div class="num" style="font-size:10.5px;color:#64748b;margin-top:2px;">L ${c.light} · D ${c.dark}</div>
                </div>
              </button>
            `
            ).join("")}
          </div>
        </section>

        <section class="spec-card">
          <h2>2. Thang Chữ &amp; Kỷ luật Số học (IBM Plex Sans + IBM Plex Mono)</h2>
          <p class="spec-card-desc">Mọi con số tài chính dùng bắt buộc <code class="num">font-variant-numeric: tabular-nums lining-nums</code>, dấu phẩy thập phân kiểu Việt Nam và dấu trừ thật (−).</p>
          <table class="doc-table">
            <thead><tr><th>Token</th><th>Thông số</th><th>Mẫu hiển thị thực tế</th></tr></thead>
            <tbody>
              <tr><td class="num">displayKpi</td><td class="num">Mono 26/32 · 700</td><td class="num" style="font-size:26px;font-weight:700;line-height:1.15;color:#991b1b;">4,8%</td></tr>
              <tr><td class="num">screenTitle</td><td class="num">Sans 18/24 · 700</td><td style="font-size:18px;font-weight:700;">Hồ sơ Doanh nghiệp · DGC</td></tr>
              <tr><td class="num">monoKpi</td><td class="num">Mono 18/22 · 700</td><td class="num" style="font-size:18px;font-weight:700;">16.420 tỷ · −1,42</td></tr>
              <tr><td class="num">sectionTitle</td><td class="num">Sans 14/20 · 600</td><td style="font-size:14px;font-weight:600;">Bản đồ Nhiệt Rủi ro theo Ngành</td></tr>
              <tr><td class="num">body</td><td class="num">Sans 14/21 · 400</td><td style="font-size:14px;">Ý kiến kiểm toán ngoại trừ VSA 705 (tồn kho 950,9 tỷ đồng) đẩy mức cảnh báo từ R2 lên R4.</td></tr>
              <tr><td class="num">monoCell</td><td class="num">Mono 12/16 · 500</td><td class="num" style="font-size:12px;">0,24× &nbsp;&nbsp; 18,4% &nbsp;&nbsp; 9f3a8c...41d2</td></tr>
            </tbody>
          </table>
        </section>

        <section class="spec-card">
          <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px;">
            <div>
              <h2>3. Thư viện Thành phần Chuẩn hóa (Live Theme: ${isDark ? "Dark Mode" : "Light Mode"})</h2>
              <p class="spec-card-desc" style="margin-bottom:0;">Chuyển đổi trạng thái thành phần trực tiếp bên phải để kiểm tra mọi biến thể trước khi lập trình.</p>
            </div>
            <div class="ws-pill-row">
              ${["default", "disabled", "error"].map(
                (st) => `<button type="button" class="ws-chip ${cs === st ? "is-active" : ""}" data-comp-state="${st}">${st === "default" ? "Trạng thái Chuẩn" : st === "disabled" ? "Vô hiệu (Disabled)" : "Lỗi (Error)"}</button>`
              ).join("")}
            </div>
          </div>

          <div class="comp-grid ${themeCls}" data-theme="${isDark ? "dark" : "light"}">
            <div class="comp-specimen">
              <div class="comp-specimen-head"><span>Buttons (44pt iOS / 48dp Android)</span><span class="num">radius: 6px</span></div>
              <div style="display:flex;flex-wrap:wrap;gap:8px;">
                <button type="button" class="fi-btn fi-btn-primary ${cs === "disabled" ? "is-disabled" : ""}">Áp dụng (142 DN)</button>
                <button type="button" class="fi-btn ${cs === "disabled" ? "is-disabled" : ""}">Xuất Tear-Sheet</button>
                <button type="button" class="fi-btn fi-btn-soft ${cs === "disabled" ? "is-disabled" : ""}">Truy nguồn</button>
                <button type="button" class="fi-btn fi-btn-danger ${cs === "disabled" ? "is-disabled" : ""}">Thu hồi khóa</button>
              </div>
            </div>

            <div class="comp-specimen">
              <div class="comp-specimen-head"><span>Risk Tier Badges (R1–R5) &amp; Tags</span><span class="num">radius: 4px</span></div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;">
                <span class="fi-badge fi-badge-low">R1 · 0,34%</span>
                <span class="fi-badge fi-badge-low">R2 · 1,45%</span>
                <span class="fi-badge fi-badge-mid">R3 · 3,15%</span>
                <span class="fi-badge fi-badge-high">R4 · 4,80%</span>
                <span class="fi-badge fi-badge-high">R5 · 14,2%</span>
                <span class="fi-badge fi-badge-mid">TT99 Bridge</span>
                <span class="fi-badge fi-badge-accent">INTERNAL_OPS</span>
              </div>
            </div>

            <div class="comp-specimen">
              <div class="comp-specimen-head"><span>Form Input &amp; Inline Validation</span><span class="num">h: 42–48px</span></div>
              <div class="fi-field">
                <label class="fi-label">Webhook URL nội bộ</label>
                <input class="fi-input ${cs === "error" ? "is-error" : ""}" ${cs === "disabled" ? "disabled" : ""} value="${cs === "error" ? "http://invalid-host" : "https://risk.desk.vn/hooks/finintel"}" />
                ${cs === "error" ? `<span class="fi-err-msg">Endpoint bắt buộc sử dụng giao thức HTTPS hợp lệ.</span>` : ""}
              </div>
            </div>

            <div class="comp-specimen">
              <div class="comp-specimen-head"><span>Segmented Control &amp; Filter Pills</span><span class="num">h: 36px</span></div>
              <div class="fi-seg">
                <button type="button" class="fi-seg-btn is-active">KQKD</button>
                <button type="button" class="fi-seg-btn">CĐKT</button>
                <button type="button" class="fi-seg-btn">LCTT</button>
              </div>
              <div class="fi-pill-scroll">
                <span class="fi-pill is-active">HOSE</span>
                <span class="fi-pill is-active">R4–R5</span>
                <span class="fi-pill">Beneish &gt; −1,78</span>
                <span class="fi-pill">Cầu nối TT99</span>
              </div>
            </div>

            <div class="comp-specimen">
              <div class="comp-specimen-head"><span>KPI Tile &amp; Source Lineage Trigger</span><span class="num">grid: 2×2</span></div>
              <div class="fi-kpi-grid">
                <div class="fi-kpi">
                  <span class="fi-kpi-label">Cảnh báo cao (R4–R5)</span>
                  <span class="fi-kpi-val tone-high">109</span>
                  <span class="fi-kpi-sub">15,9% · 126 cờ đỏ</span>
                </div>
                <div class="fi-kpi">
                  <span class="fi-kpi-label">An toàn (R1–R2)</span>
                  <span class="fi-kpi-val tone-low">394</span>
                  <span class="fi-kpi-sub">57,5% thị trường</span>
                </div>
              </div>
            </div>

            <div class="comp-specimen">
              <div class="comp-specimen-head"><span>Pinned-Column Financial Row</span><span class="num">sticky left</span></div>
              <div class="fi-table-wrap">
                <table class="fi-table">
                  <thead><tr><th>Khoản mục</th><th>Q3/26</th><th>Q2/26</th><th>Q1/26</th></tr></thead>
                  <tbody>
                    <tr><td>Hàng tồn kho <span class="fi-badge fi-badge-mid" style="height:16px;font-size:9px;">TT99</span></td><td>4.072</td><td>3.310</td><td>2.980</td></tr>
                    <tr><td style="font-weight:700;">Vốn chủ sở hữu</td><td style="font-weight:700;">13.180</td><td style="font-weight:700;">13.070</td><td style="font-weight:700;">12.770</td></tr>
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </section>
      </div>
    `;
  }

  /* ========================================================================
     MODE 4: MOTION, HAPTICS & GESTURE CHOREOGRAPHY LAB
     ======================================================================== */

  function renderMotionMode() {
    const isDark = state.theme === "dark";
    const labCls = `${isDark ? "dark" : ""} ${state.slowMo ? "motion-slow" : ""} ${state.reducedMotion ? "sim-reduced-motion" : ""}`;
    const ma = state.motionActive;
    return `
      <div class="page-wrap">
        <section class="spec-card">
          <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;">
            <div>
              <h2>Phòng Lab Chuyển động &amp; Cử chỉ (Operate Mode Physics)</h2>
              <p class="spec-card-desc" style="margin-bottom:0;">Đường cong chuẩn <code class="num">cubic-bezier(0.22, 1, 0.36, 1)</code> · Thoát nhanh hơn vào ~30% · Chỉ dùng <code class="num">transform/opacity</code> trên GPU.</p>
            </div>
            <div class="ws-pill-row">
              <button type="button" class="ws-chip ${!state.slowMo ? "is-active" : ""}" data-motion-speed="normal">1.0× Tốc độ thật</button>
              <button type="button" class="ws-chip ${state.slowMo ? "is-active" : ""}" data-motion-speed="slow">0.3× Slow-Mo</button>
              <button type="button" class="ws-chip ${state.reducedMotion ? "is-active" : ""}" data-motion-reduce>Giả lập Reduced Motion</button>
            </div>
          </div>
        </section>

        <div class="motion-grid ${labCls}" data-theme="${isDark ? "dark" : "light"}">
          <div class="spec-card" style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:13.5px;">1. Bottom Sheet Detent Slide</strong>
              <button type="button" class="ws-btn ws-btn-primary" style="height:28px;font-size:11.5px;" data-trig="sheet">${ma.sheet ? "Đóng (180ms)" : "Mở Sheet (260ms)"}</button>
            </div>
            <div class="motion-stage" style="align-items:end;padding:0;">
              <div style="font-size:11.5px;color:var(--ink-subtle);padding:12px;align-self:center;">Bối cảnh phía sau (Scrim opacity)</div>
              <div style="position:absolute;left:12px;right:12px;bottom:0;height:96px;background:var(--surface);border:1px solid var(--border-color);border-radius:14px 14px 0 0;padding:8px 12px;transform:translateY(${ma.sheet ? "0%" : "105%"});transition:transform ${ma.sheet ? "var(--dur-sheet-enter)" : "var(--dur-sheet-exit)"} ${ma.sheet ? "var(--ease-out-expo)" : "var(--ease-exit)"};box-shadow:var(--shadow-sheet-token);">
                <div class="fi-sheet-handle" style="margin-top:2px;"></div>
                <div style="font-size:12px;font-weight:700;">Ngăn kéo Truy nguồn · ROE 18,4%</div>
                <div class="num" style="font-size:11px;color:var(--ink-muted);margin-top:4px;">SHA-256: 9f3a8c...41d2 · Haptic: Light</div>
              </div>
            </div>
            <div class="num" style="font-size:11px;color:#475569;">Enter 260ms expo-out · Exit 180ms ease-exit · scrollTop === 0 mới kéo đóng.</div>
          </div>

          <div class="spec-card" style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:13.5px;">2. Push / Pop Navigation Stack</strong>
              <button type="button" class="ws-btn ws-btn-primary" style="height:28px;font-size:11.5px;" data-trig="push">${ma.push ? "Pop về Sàng lọc" : "Push Hồ sơ DGC"}</button>
            </div>
            <div class="motion-stage" style="padding:0;">
              <div style="position:absolute;inset:12px;border-radius:8px;border:1px solid var(--border-color);background:var(--surface);padding:10px;opacity:${ma.push ? "0.45" : "1"};transform:translateX(${ma.push ? "-16px" : "0"});transition:transform var(--dur-push-enter) var(--ease-out-expo), opacity var(--dur-push-enter);">
                <div style="font-size:12px;font-weight:700;">S06 · Sàng lọc DN</div>
                <div style="font-size:11px;color:var(--ink-muted);margin-top:4px;">DGC · R4 · 1Y PD 4,8%</div>
              </div>
              <div style="position:absolute;inset:12px;border-radius:8px;border:1px solid var(--accent-ink);background:var(--surface);padding:10px;opacity:${ma.push ? "1" : "0"};transform:translateX(${ma.push ? "0" : "36px"});pointer-events:${ma.push ? "auto" : "none"};transition:transform ${ma.push ? "var(--dur-push-enter)" : "var(--dur-push-exit)"} var(--ease-out-expo), opacity var(--dur-push-exit);">
                <div style="font-size:12px;font-weight:700;color:var(--accent-ink);">← S08 · Hồ sơ DN DGC</div>
                <div style="font-size:11px;color:var(--ink-muted);margin-top:4px;">6 Tab phân tích · Nguồn BCTC</div>
              </div>
            </div>
            <div class="num" style="font-size:11px;color:#475569;">Enter 280ms translateX(28px→0) · Exit 220ms · Tắt trượt ngang khi Reduced Motion.</div>
          </div>

          <div class="spec-card" style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:13.5px;">3. KPI Live Delta Flash (Đổi Kỳ)</strong>
              <button type="button" class="ws-btn ws-btn-primary" style="height:28px;font-size:11.5px;" data-trig="flash">Mô phỏng đổi Kỳ</button>
            </div>
            <div class="motion-stage">
              <div class="fi-kpi-grid" style="width:100%;">
                <div class="fi-kpi ${ma.flash > 0 ? "fi-flash-down" : ""}" data-flash-key="${ma.flash}">
                  <span class="fi-kpi-label">1Y PD · DGC</span>
                  <span class="fi-kpi-val tone-high">${ma.flash % 2 === 1 ? "4,8%" : "1,7%"}</span>
                  <span class="fi-kpi-sub">${ma.flash % 2 === 1 ? "Q3/2026 (+3,1đ%)" : "Q2/2026 (R2)"}</span>
                </div>
                <div class="fi-kpi ${ma.flash > 0 ? "fi-flash-up" : ""}" data-flash-key="${ma.flash}">
                  <span class="fi-kpi-label">1Y PD · MWG</span>
                  <span class="fi-kpi-val tone-low">${ma.flash % 2 === 1 ? "1,6%" : "2,6%"}</span>
                  <span class="fi-kpi-sub">${ma.flash % 2 === 1 ? "Cải thiện R3→R2" : "Kỳ trước R3"}</span>
                </div>
              </div>
            </div>
            <div class="num" style="font-size:11px;color:#475569;">650ms background tint · Giữ nguyên dưới Reduced Motion vì không dịch chuyển vị trí.</div>
          </div>

          <div class="spec-card" style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:13.5px;">4. Skeleton Shimmer (CLS = 0)</strong>
              <span class="fi-badge fi-badge-accent">GPU Only</span>
            </div>
            <div class="motion-stage" style="display:flex;flex-direction:column;gap:8px;align-items:stretch;justify-content:center;">
              <div class="fi-skel" style="height:14px;width:55%;"></div>
              <div class="fi-skel" style="height:28px;width:100%;"></div>
              <div class="fi-skel" style="height:28px;width:82%;"></div>
            </div>
            <div class="num" style="font-size:11px;color:#475569;">1500ms ::after translateX · Bật "Reduced Motion" ở trên để thấy dải quét tắt ngay lập tức.</div>
          </div>

          <div class="spec-card" style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:13.5px;">5. Toast / Snackbar Hoàn tác 5s</strong>
              <button type="button" class="ws-btn ws-btn-primary" style="height:28px;font-size:11.5px;" data-trig="toast">${ma.toast ? "Ẩn Toast" : "Hiện Toast"}</button>
            </div>
            <div class="motion-stage">
              <div style="font-size:11.5px;color:var(--ink-subtle);">Nổi cách Tab Bar 12px (z-index: 90)</div>
              ${
                ma.toast
                  ? `<div class="fi-toast" style="bottom:14px;"><span>Đã bỏ DGC khỏi Danh mục theo dõi</span><strong style="color:#93c5fd;">Hoàn tác</strong></div>`
                  : ""
              }
            </div>
            <div class="num" style="font-size:11px;color:#475569;">Enter 220ms expo-out · Exit 160ms · Haptic Notification Success · aria-live="polite".</div>
          </div>

          <div class="spec-card" style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <strong style="font-size:13.5px;">6. Phân giải Xung đột Cử chỉ (iOS Back vs BCTC)</strong>
              <span class="fi-badge fi-badge-mid">20px Safe Edge</span>
            </div>
            <div class="motion-stage" style="padding:8px;">
              <div class="gesture-zone-demo">
                <div class="gesture-edge-band">20px OS BACK</div>
                <div class="gesture-table-zone">
                  <div style="flex-shrink:0;padding:8px 10px;border-radius:5px;background:var(--accent-soft);color:var(--accent-ink);font-size:11px;font-weight:700;">Cột ghim 138px</div>
                  <div style="flex-shrink:0;padding:8px 10px;border-radius:5px;background:var(--surface-muted);font-family:var(--font-mono);font-size:11px;">Q3/26: 16.420</div>
                  <div style="flex-shrink:0;padding:8px 10px;border-radius:5px;background:var(--surface-muted);font-family:var(--font-mono);font-size:11px;">Q2/26: 15.980</div>
                  <div style="flex-shrink:0;padding:8px 10px;border-radius:5px;background:var(--surface-muted);font-family:var(--font-mono);font-size:11px;">Q1/26: 15.610</div>
                </div>
              </div>
            </div>
            <div class="num" style="font-size:11px;color:#475569;">Chừa 20px mép trái cho iOS Edge-Swipe Back; vùng x &gt; 20px khóa pan ngang bảng.</div>
          </div>
        </div>
      </div>
    `;
  }

  /* ========================================================================
     MODE 5: USER FLOWS, iOS/ANDROID PARITY & DEV TOKEN EXPORT
     ======================================================================== */

  function renderFlowsMode() {
    const doneCount = D.DEV_CHECKLIST.filter((c) => state.checkedItems[c.id]).length;
    return `
      <div class="page-wrap">
        <section class="spec-card">
          <h2>1. Chuẩn Tương thích Nền tảng iOS (HIG) vs Android (Material Design 3)</h2>
          <p class="spec-card-desc">Bảng quy ước chi tiết giúp đội Mobile giữ đồng nhất thương hiệu FinIntel Continuity nhưng vẫn cho cảm giác tự nhiên trên từng hệ điều hành.</p>
          <table class="doc-table">
            <thead><tr><th>Hạng mục</th><th>iOS (Apple HIG)</th><th>Android (Material 3)</th><th>Quy tắc chung Continuity</th></tr></thead>
            <tbody>
              <tr><td><strong>Vùng chạm tối thiểu</strong></td><td class="num">44 × 44pt</td><td class="num">48 × 48dp</td><td>Khoảng cách giữa 2 mục chạm ≥ 8px; chip 32px thêm hitSlop dọc.</td></tr>
              <tr><td><strong>Safe Area Đỉnh / Đáy</strong></td><td class="num">44–54pt / 34pt</td><td class="num">28dp / 20dp</td><td>Top Bar 48px và Tab Bar 58px cộng thêm inset động của thiết bị.</td></tr>
              <tr><td><strong>Điều hướng Quay lại</strong></td><td>Edge-Swipe mép trái 20px + nút &lt;</td><td>Predictive Back Gesture + nút ←</td><td>Phím Back hệ thống tự đóng Bottom Sheet / Modal trước khi thoát trang.</td></tr>
              <tr><td><strong>Sinh trắc học (S01/S02)</strong></td><td>Face ID / Touch ID (LAContext)</td><td>BiometricPrompt (Strong)</td><td>Luôn có nút dự phòng đăng nhập mật khẩu không khóa luồng.</td></tr>
              <tr><td><strong>Phản hồi Xúc giác</strong></td><td>UIImpact / UISelection / UINotification</td><td>HapticFeedbackConstants</td><td>Selection cho đổi Tab/Slider · Notification cho Lưu/Cảnh báo/Lỗi.</td></tr>
            </tbody>
          </table>
        </section>

        <section class="spec-card">
          <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;margin-bottom:12px;">
            <div>
              <h2>2. Danh sách Kiểm định Bàn giao Lập trình viên (Pre-Delivery QA Gate)</h2>
              <p class="spec-card-desc" style="margin-bottom:0;">Tiến độ xác nhận tiêu chuẩn bàn giao: <strong class="num">${doneCount}/${D.DEV_CHECKLIST.length}</strong> hạng mục đã rà soát.</p>
            </div>
            <div class="ws-pill-row">
              <a class="ws-btn ws-btn-primary" href="./tokens/tokens.json" download="finintel-continuity-tokens.json" style="text-decoration:none;">Tải tokens.json (W3C)</a>
              <a class="ws-btn" href="./tokens/tokens.css" download="finintel-continuity-tokens.css" style="text-decoration:none;">Tải tokens.css</a>
              <a class="ws-btn" href="./DESIGN.md" download="DESIGN.md" style="text-decoration:none;">Tải DESIGN.md</a>
            </div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(380px,1fr));gap:8px;">
            ${D.DEV_CHECKLIST.map((item) => {
              const checked = !!state.checkedItems[item.id];
              return `
                <label class="checklist-item ${checked ? "is-done" : ""}" data-toggle-chk="${item.id}">
                  <input type="checkbox" ${checked ? "checked" : ""} style="margin-top:2px;width:16px;height:16px;accent-color:#163a5f;" />
                  <div>
                    <span class="artboard-code" style="margin-right:6px;">${item.cat}</span>
                    <span style="font-size:12.5px;color:#0f172a;">${item.text}</span>
                  </div>
                </label>
              `;
            }).join("")}
          </div>
        </section>

        <section class="spec-card">
          <h2>3. Bản đồ Deep Link &amp; Đồng bộ Desktop ↔ Mobile</h2>
          <p class="spec-card-desc">Tất cả 11 phân hệ Web đều có URI tương ứng để khôi phục chính xác bối cảnh làm việc từ Desktop Web sang Mobile trong 1 chạm.</p>
          <table class="doc-table">
            <thead><tr><th>Mã</th><th>Màn hình</th><th>Web Route</th><th>Mobile Deep Link</th></tr></thead>
            <tbody>
              ${D.SCREEN_SPECS.filter((s) => !s.id.startsWith("E")).slice(0, 14)
                .map(
                  (s) => `
                <tr>
                  <td class="num" style="font-weight:700;color:#163a5f;">${s.id}</td>
                  <td><strong>${s.title}</strong></td>
                  <td class="num" style="color:#475569;">${s.webRoute}</td>
                  <td class="num" style="color:#163a5f;">${s.deepLink}</td>
                </tr>
              `
                )
                .join("")}
            </tbody>
          </table>
        </section>
      </div>
    `;
  }

  /* ========================================================================
     MAIN RENDER & EVENT DELEGATION
     ======================================================================== */

  function renderAll() {
    syncTopChrome();
    const root = document.getElementById("workspace-root");
    if (!root) return;
    if (state.wsMode === "artboards") root.innerHTML = renderArtboardsMode();
    else if (state.wsMode === "prototype") root.innerHTML = renderPrototypeMode();
    else if (state.wsMode === "components") root.innerHTML = renderComponentsMode();
    else if (state.wsMode === "motion") root.innerHTML = renderMotionMode();
    else if (state.wsMode === "flows") root.innerHTML = renderFlowsMode();
  }

  function handlePrototypeAction(el) {
    const act = el.getAttribute("data-act");
    if (!act) return false;

    if (act === "nav") {
      const target = el.getAttribute("data-screen");
      if (target) {
        state.prevScreen = state.protoScreen;
        state.protoScreen = target;
        state.simState = "normal";
        renderAll();
      }
      return true;
    }
    if (act === "open-company") {
      const tk = el.getAttribute("data-ticker");
      const target = el.getAttribute("data-screen") || "S08";
      if (tk) state.ticker = tk;
      state.prevScreen = state.protoScreen;
      state.protoScreen = target;
      state.simState = "normal";
      renderAll();
      return true;
    }
    if (act === "open-context") {
      state.prevScreen = state.protoScreen;
      state.protoScreen = "O01";
      renderAll();
      return true;
    }
    if (act === "open-search") {
      state.prevScreen = state.protoScreen;
      state.protoScreen = "O02";
      renderAll();
      return true;
    }
    if (act === "open-source") {
      state.sourceMetric = el.getAttribute("data-metric") || "ROE";
      state.prevScreen = state.protoScreen;
      state.protoScreen = "S15";
      renderAll();
      return true;
    }
    if (act === "close-sheet") {
      state.protoScreen = ["O01", "O02", "S15"].includes(state.prevScreen) ? "S05" : state.prevScreen;
      renderAll();
      return true;
    }
    if (act === "set-scope") {
      state.scope = el.getAttribute("data-scope");
      state.flashDelta = "up";
      showPhoneToast(`Đã chuyển phạm vi: ${state.scope === "parent" ? "Công ty mẹ" : "Hợp nhất"}`);
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "set-period") {
      state.period = el.getAttribute("data-period");
      state.flashDelta = "down";
      showPhoneToast(`Đã đồng bộ kỳ báo cáo ${state.period}`);
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "dismiss-handoff") {
      state.handoffDismissed = true;
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "filter-sector") {
      state.sectorFilter = el.getAttribute("data-sector");
      state.protoScreen = "S06";
      showPhoneToast("Đã lọc Sàng lọc theo ngành đã chọn");
      renderAll();
      return true;
    }
    if (act === "screener-chip") {
      state.screenerChip = el.getAttribute("data-chip");
      state.sectorFilter = null;
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "screener-view") {
      state.screenerView = el.getAttribute("data-view");
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "toggle-compare") {
      const tk = el.getAttribute("data-ticker");
      if (state.compareTickers.includes(tk)) {
        state.compareTickers = state.compareTickers.filter((x) => x !== tk);
      } else if (state.compareTickers.length < 5) {
        state.compareTickers = [...state.compareTickers, tk];
      } else {
        showPhoneToast("Tối đa so sánh 5 doanh nghiệp cùng lúc");
      }
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "bctc-stmt") {
      state.bctcStmt = el.getAttribute("data-stmt");
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "bctc-mode") {
      state.bctcMode = el.getAttribute("data-mode");
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "mark-alerts-read") {
      state.alertsRead = true;
      showPhoneToast("Đã đánh dấu tất cả cảnh báo là đã đọc");
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "test-webhook") {
      state.webhookTested = true;
      showPhoneToast("Webhook phản hồi 200 OK trong 142ms");
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "stress-preset") {
      state.stressRate = Number(el.getAttribute("data-rate"));
      state.stressRev = Number(el.getAttribute("data-rev"));
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "pin-stress") {
      const c = D.getCompany(state.ticker);
      const pd = Math.min(28, Math.max(0.2, c.pd + (state.stressRate / 100) * 0.48 + (Math.abs(state.stressRev) / 10) * 1.15));
      state.pinnedStressA = { rate: state.stressRate, rev: state.stressRev, pd };
      showPhoneToast("Đã ghim Kịch bản A để đối chiếu song song");
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "private-sample") {
      state.privateIdx = Number(el.getAttribute("data-idx"));
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "method-tab") {
      state.methodTab = el.getAttribute("data-tab");
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "toggle-pass") {
      state.showPass = !state.showPass;
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "submit-login") {
      if (!state.loginEmail || !state.loginEmail.includes("@")) {
        state.loginErr = true;
        renderProtoPhoneOnly();
      } else {
        state.loginErr = false;
        state.protoScreen = "S05";
        showPhoneToast("Đăng nhập thành công · Đã đồng bộ phiên Web");
        renderAll();
      }
      return true;
    }
    if (act === "toggle-pdpl") {
      state.pdplChecked = !state.pdplChecked;
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "toggle-theme") {
      state.theme = state.theme === "dark" ? "light" : "dark";
      renderAll();
      return true;
    }
    if (act === "toast") {
      showPhoneToast(el.getAttribute("data-msg") || "Đã thực hiện");
      renderProtoPhoneOnly();
      return true;
    }
    if (act === "toast-nav") {
      state.protoScreen = el.getAttribute("data-screen") || "S05";
      showPhoneToast(el.getAttribute("data-msg") || "Hoàn tất");
      renderAll();
      return true;
    }
    if (act === "clear-toast") {
      state.phoneToast = null;
      renderProtoPhoneOnly();
      return true;
    }
    return false;
  }

  // Global event listeners
  document.addEventListener("click", (e) => {
    const modeBtn = e.target.closest("[data-ws-mode]");
    if (modeBtn) {
      state.wsMode = modeBtn.getAttribute("data-ws-mode");
      renderAll();
      return;
    }
    if (e.target.closest("#btn-global-theme")) {
      state.theme = state.theme === "dark" ? "light" : "dark";
      renderAll();
      return;
    }
    if (e.target.closest("#btn-global-redlines")) {
      state.redlines = !state.redlines;
      renderAll();
      return;
    }

    // Artboard canvas controls
    const grpBtn = e.target.closest("[data-filter-group]");
    if (grpBtn) {
      state.groupFilter = grpBtn.getAttribute("data-filter-group");
      renderAll();
      return;
    }
    const zoomBtn = e.target.closest("[data-zoom]");
    if (zoomBtn) {
      state.zoom = zoomBtn.getAttribute("data-zoom");
      renderAll();
      return;
    }
    const openProto = e.target.closest("[data-open-proto]");
    if (openProto) {
      state.protoScreen = openProto.getAttribute("data-open-proto");
      state.wsMode = "prototype";
      state.simState = "normal";
      renderAll();
      return;
    }
    const copySpecBtn = e.target.closest("[data-copy-spec]");
    if (copySpecBtn) {
      const sp = D.SCREEN_SPECS.find((s) => s.id === copySpecBtn.getAttribute("data-copy-spec"));
      if (sp) copyText(buildSpecSnippet(sp), `Spec Token ${sp.id}`);
      return;
    }
    const abSlot = e.target.closest("[data-select-artboard]");
    if (abSlot) {
      state.selectedArtboard = abSlot.getAttribute("data-select-artboard");
      renderAll();
      return;
    }

    // Prototype shell controls
    const protoJump = e.target.closest("[data-proto-jump]");
    if (protoJump) {
      state.protoScreen = protoJump.getAttribute("data-proto-jump");
      state.simState = "normal";
      renderAll();
      return;
    }
    const vpBtn = e.target.closest("[data-vp]");
    if (vpBtn) {
      state.viewport = vpBtn.getAttribute("data-vp");
      renderAll();
      return;
    }
    const platBtn = e.target.closest("[data-plat]");
    if (platBtn) {
      state.platform = platBtn.getAttribute("data-plat");
      renderAll();
      return;
    }
    if (e.target.closest("[data-proto-reset]")) {
      state.protoScreen = "S05";
      state.simState = "normal";
      state.offline = false;
      state.handoffDismissed = false;
      state.alertsRead = false;
      state.pinnedStressA = null;
      state.sectorFilter = null;
      state.screenerChip = "all";
      showPhoneToast("Đã đặt lại Prototype về trạng thái ban đầu");
      renderAll();
      return;
    }
    const simBtn = e.target.closest("[data-sim]");
    if (simBtn) {
      state.simState = simBtn.getAttribute("data-sim");
      renderAll();
      return;
    }
    if (e.target.closest("[data-sim-offline]")) {
      state.offline = !state.offline;
      renderAll();
      return;
    }
    const roleBtn = e.target.closest("[data-sim-role]");
    if (roleBtn) {
      state.role = roleBtn.getAttribute("data-sim-role");
      renderAll();
      return;
    }
    const tkBtn = e.target.closest("[data-sim-ticker]");
    if (tkBtn) {
      state.ticker = tkBtn.getAttribute("data-sim-ticker");
      renderAll();
      return;
    }

    // Components mode controls
    const copyTok = e.target.closest("[data-copy-token]");
    if (copyTok) {
      copyText(copyTok.getAttribute("data-copy-token"), copyTok.getAttribute("data-copy-token"));
      return;
    }
    const csBtn = e.target.closest("[data-comp-state]");
    if (csBtn) {
      state.compState = csBtn.getAttribute("data-comp-state");
      renderAll();
      return;
    }

    // Motion lab controls
    const spdBtn = e.target.closest("[data-motion-speed]");
    if (spdBtn) {
      state.slowMo = spdBtn.getAttribute("data-motion-speed") === "slow";
      renderAll();
      return;
    }
    if (e.target.closest("[data-motion-reduce]")) {
      state.reducedMotion = !state.reducedMotion;
      renderAll();
      return;
    }
    const trigBtn = e.target.closest("[data-trig]");
    if (trigBtn) {
      const k = trigBtn.getAttribute("data-trig");
      if (k === "flash") state.motionActive.flash += 1;
      else state.motionActive[k] = !state.motionActive[k];
      renderAll();
      return;
    }

    // Flows checklist
    const chk = e.target.closest("[data-toggle-chk]");
    if (chk) {
      const id = chk.getAttribute("data-toggle-chk");
      state.checkedItems[id] = !state.checkedItems[id];
      renderAll();
      return;
    }

    // Interactive Phone inner actions (only when in Prototype mode)
    if (state.wsMode === "prototype") {
      const actEl = e.target.closest("[data-act]");
      if (actEl) {
        e.stopPropagation();
        handlePrototypeAction(actEl);
      }
    }
  });

  // Live range sliders & text inputs inside Prototype phone
  document.addEventListener("input", (e) => {
    const slider = e.target.getAttribute("data-slider");
    if (slider && state.wsMode === "prototype") {
      state[slider] = Number(e.target.value);
      renderProtoPhoneOnly();
      return;
    }
    const inp = e.target.getAttribute("data-input");
    if (inp && state.wsMode === "prototype") {
      state[inp] = e.target.value;
      if (inp === "searchQuery") {
        const pos = e.target.selectionStart;
        renderProtoPhoneOnly();
        const nextInp = document.querySelector('#proto-phone-host [data-input="searchQuery"]');
        if (nextInp) {
          nextInp.focus();
          nextInp.setSelectionRange(pos, pos);
        }
      }
    }
  });

  renderAll();
})();
