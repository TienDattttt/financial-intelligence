/**
 * FinIntel Mobile UI Stakeholder Demo Studio V2 — Master Controller
 * Drives all 5 Full-Parity Mobile Shells (11/11 Web modules + 6/6 Company Tabs)
 * with live cross-module navigation, Focus Mode, Side-by-Side 5-Phone Compare,
 * Shortlist voting, and Markdown decision summary export.
 */

(() => {
  const { ALL_MODULES, CONCEPTS, MATRIX_CRITERIA, TRIAGE_ALERTS, COMPLIANCE_DISCLAIMER } = window.FININTEL_DEMO;
  const { icon } = window.FININTEL_MODULES_CORE;
  const { renderShell } = window.FININTEL_SHELLS;

  const STORAGE_KEY = "finintel_mobile_ui_stakeholder_v2";

  function loadFeedback() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) return JSON.parse(raw);
    } catch {
      // Ignore storage restrictions
    }
    return { picks: [], notes: {} };
  }

  function saveFeedback(fb) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(fb));
    } catch {
      // Ignore storage errors
    }
  }

  function createConceptState(defaultTheme, initialModule = "overview", initialTicker = "DGC") {
    return {
      theme: defaultTheme,
      module: initialModule,
      lastRealModule: initialModule,
      ticker: initialTicker,
      companyTab: "overview",
      stmtType: "IS",
      stmtMode: "VND",
      scope: "Hợp nhất",
      periodType: "TTM",
      period: "Q3/2026",
      sheet: null,
      cmdQuery: "",
      scrPreset: "ALL",
      scrSector: "ALL",
      scrView: "cards",
      compareTickers: ["HPG", "HSG", "DGC"],
      compareMode: "VALUE",
      stressScope: "MARKET",
      stressRev: -15,
      stressRate: 200,
      stressEbit: -200,
      stressTab: "TOP",
      stressPinnedA: null,
      watchlists: {
        "Danh mục cốt lõi": ["DGC", "FPT", "HPG", "VHM", "MWG", "VNM"],
        "Nhóm BĐS & XD": ["VHM", "NVL", "CTD"],
        "Cảnh báo Q3/26": ["DGC", "NVL", "HSG"],
      },
      activeWatchlist: "Danh mục cốt lõi",
      noteTicker: "DGC",
      notes: {},
      alertsTab: "inbox",
      alertsUnreadOnly: false,
      reviewedAlerts: new Set(["al-5"]),
      channels: { inApp: true, email: true, telegram: true, webhook: false },
      mertonThreshold: 1.5,
      webhookTested: false,
      privateId: "sme-1",
      privateScoredId: "sme-1",
      methodTab: "dictionary",
      methodSearch: "",
      devLang: "python",
      apiKeys: [
        { id: "k1", name: "Research Notebook", prefix: "fi_res_91a8…", created: "12/10/2026" },
        { id: "k2", name: "Risk Alert Bot", prefix: "fi_live_4c20…", created: "02/11/2026" },
      ],
      profileTab: "profile",
      pdpl: { pdplCore: true, pdplAlerts: true, desktopSync: true },
      opsStatuses: { "QA-2041": "OPEN", "QA-2038": "IN_REVIEW", "QA-2029": "RESOLVED" },
    };
  }

  const appState = {
    mode: "c1", // c1 | c2 | c3 | c4 | c5 | compare
    compactWidth: false,
    feedback: loadFeedback(),
    copyStatus: "",
    concepts: {
      c1: createConceptState("light", "overview", "DGC"),
      c2: createConceptState("dark", "alerts", "DGC"),
      c3: createConceptState("light", "company", "FPT"),
      c4: createConceptState("dark", "stress", "HPG"),
      c5: createConceptState("light", "overview", "DGC"),
    },
  };
  // Showcase different rich starting tabs in Compare Gallery so stakeholders see breadth immediately
  appState.concepts.c3.companyTab = "ratios";

  function parseInitialHash() {
    const h = (window.location.hash || "").replace(/^#/, "").trim();
    if (["c1", "c2", "c3", "c4", "c5", "compare"].includes(h)) {
      appState.mode = h;
    }
  }

  function buildDeviceFrame(conceptId, isMini = false) {
    const st = appState.concepts[conceptId];
    const themeClass = st.theme === "dark" ? "theme-dark" : "theme-light";
    const compactClass = !isMini && appState.compactWidth ? "is-compact" : "";
    return `
      <div class="device-bezel ${compactClass}">
        <div class="device-screen world-${conceptId} ${themeClass}" data-concept="${conceptId}">
          <div class="device-statusbar" aria-hidden="true">
            <span class="num">9:41</span>
            <span class="device-island"></span>
            <span class="status-indicators">
              <span>5G</span>
              <span class="battery-icon"><span class="battery-fill"></span></span>
            </span>
          </div>
          <div class="device-viewport" data-viewport="${conceptId}">
            ${renderShell(conceptId, st)}
          </div>
          <div class="device-homebar" aria-hidden="true"></div>
        </div>
      </div>
    `;
  }

  function renderHeaderTabs() {
    const nav = document.getElementById("studio-tabs");
    if (!nav) return;
    nav.innerHTML = [
      ...CONCEPTS.map(
        (c) => `<button type="button" role="tab" class="studio-tab" data-studio-mode="${c.id}" aria-selected="${appState.mode === c.id}">${c.shortName}</button>`
      ),
      `<button type="button" role="tab" class="studio-tab studio-tab-compare" data-studio-mode="compare" aria-selected="${appState.mode === "compare"}">
        ${icon("layers", 14)}<span>So sánh 5 phương án</span>
      </button>`,
    ].join("");
  }

  function renderBriefPanel(concept, st) {
    const isPicked = appState.feedback.picks.includes(concept.id);
    const note = appState.feedback.notes[concept.id] || "";
    return `
      <aside class="brief-panel" aria-label="Hồ sơ đánh giá stakeholder">
        <section class="module-jump-box">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <span style="font-size:13px;font-weight:700;color:var(--studio-ink);">Kiểm thử đủ 11/11 phân hệ Web ngay trong điện thoại</span>
            <span style="font-size:11.5px;color:#166534;font-weight:700;">100% Web Parity · Bấm để nhảy tới phân hệ</span>
          </div>
          <div class="module-jump-grid" role="group" aria-label="Chuyển nhanh 11 phân hệ Web">
            ${ALL_MODULES.map(
              (m) => `
              <button type="button" class="stage-screen-chip" data-studio-action="jump-module" data-id="${concept.id}" data-module="${m.id}" aria-pressed="${st.module === m.id}">
                ${icon(m.ico, 13)}<span>${m.label}</span>
              </button>`
            ).join("")}
          </div>
        </section>

        <section class="brief-card">
          <div class="brief-top-row">
            <div>
              <h2 class="brief-title">${concept.title}</h2>
              <p class="brief-subtitle">${concept.subtitle}</p>
            </div>
            <button type="button" class="vote-btn ${isPicked ? "is-picked" : ""}" data-studio-action="toggle-pick" data-id="${concept.id}">
              ${icon(isPicked ? "check" : "star", 15)}
              <span>${isPicked ? "Đã vào Shortlist" : "Chọn vào Shortlist"}</span>
            </button>
          </div>
          <p class="brief-tagline">${concept.tagline}</p>

          <div class="swatch-row" aria-label="Bảng màu đại diện">
            ${concept.palette
              .map(
                (hex) => `<span class="swatch-pill"><span class="swatch-dot" style="background:${hex};"></span><span>${hex}</span></span>`
              )
              .join("")}
          </div>
        </section>

        <div class="brief-grid-2">
          <section class="brief-card">
            <h3 class="brief-section-title">Kiến trúc chứa đủ 11 phân hệ Web</h3>
            <dl class="brief-kv">
              <div class="brief-kv-row">
                <dt class="brief-kv-label">Mô hình điều hướng</dt>
                <dd class="brief-kv-val">${concept.navModel}</dd>
              </div>
              <div class="brief-kv-row">
                <dt class="brief-kv-label">Cách ánh xạ 11 phân hệ</dt>
                <dd class="brief-kv-val">${concept.parityMap}</dd>
              </div>
              <div class="brief-kv-row">
                <dt class="brief-kv-label">Signature Move</dt>
                <dd class="brief-kv-val">${concept.signatureMove}</dd>
              </div>
              <div class="brief-kv-row">
                <dt class="brief-kv-label">Phù hợp nhất cho</dt>
                <dd class="brief-kv-val">${concept.bestFor}</dd>
              </div>
            </dl>
          </section>

          <section class="brief-card">
            <h3 class="brief-section-title">Nguồn nghiên cứu &amp; Đánh đổi</h3>
            <div class="ref-list" style="margin-bottom:10px;">
              ${concept.references
                .map((r) => `<div class="ref-item"><span class="ref-source">${r.source}</span><span class="ref-detail">${r.detail}</span></div>`)
                .join("")}
            </div>
            <ul class="brief-list">
              ${concept.strengths.map((s) => `<li><strong>Ưu:</strong> ${s}</li>`).join("")}
              ${concept.tradeoffs.map((t) => `<li><strong>Đánh đổi:</strong> ${t}</li>`).join("")}
            </ul>
          </section>
        </div>

        <section class="brief-card">
          <h3 class="brief-section-title">Ghi chú phiên họp Stakeholder</h3>
          <textarea class="stakeholder-note-input" data-studio-note="${concept.id}" placeholder="Ghi nhận góp ý của stakeholder cho phương án ${concept.title}...">${note}</textarea>
          <div class="vote-bar">
            <span style="font-size:12px;color:var(--studio-ink-muted);">
              Shortlist: <strong>${appState.feedback.picks.length ? appState.feedback.picks.map((id) => CONCEPTS.find((x) => x.id === id)?.shortName).join(", ") : "Chưa chọn"}</strong>
            </span>
            <button type="button" class="vote-btn" data-studio-action="copy-summary">
              ${icon(appState.copyStatus ? "check" : "copy", 15)}
              <span>${appState.copyStatus || "Sao chép biên bản chốt UI (Markdown)"}</span>
            </button>
          </div>
        </section>
      </aside>
    `;
  }

  function renderFocusMode(conceptId) {
    const concept = CONCEPTS.find((c) => c.id === conceptId) || CONCEPTS[0];
    const st = appState.concepts[concept.id];
    return `
      <div class="focus-grid">
        <div class="phone-stage">
          <div class="stage-toolbar">
            <div class="stage-pill-group" role="group" aria-label="Kích thước màn hình">
              <button type="button" class="stage-btn" data-studio-action="set-width" data-compact="false" aria-pressed="${!appState.compactWidth}">
                ${icon("smartphone", 13)}<span>390px</span>
              </button>
              <button type="button" class="stage-btn" data-studio-action="set-width" data-compact="true" aria-pressed="${appState.compactWidth}">
                <span>375px</span>
              </button>
            </div>
            ${
              concept.supportsThemeToggle
                ? `<div class="stage-pill-group" role="group" aria-label="Sáng Tối">
                    <button type="button" class="stage-btn" data-studio-action="set-theme" data-id="${concept.id}" data-theme="light" aria-pressed="${st.theme === "light"}">${icon("sun", 13)}<span>Sáng</span></button>
                    <button type="button" class="stage-btn" data-studio-action="set-theme" data-id="${concept.id}" data-theme="dark" aria-pressed="${st.theme === "dark"}">${icon("moon", 13)}<span>Tối</span></button>
                  </div>`
                : `<span style="font-size:11px;font-weight:600;color:var(--studio-ink-muted);padding:0 5px;">${st.theme === "dark" ? "Dark-First" : "Warm Paper Light"}</span>`
            }
          </div>
          <div id="active-phone-host">${buildDeviceFrame(concept.id, false)}</div>
        </div>
        ${renderBriefPanel(concept, st)}
      </div>
    `;
  }

  function renderScoreDots(score) {
    return `<span class="score-dots" aria-label="${score} trên 5 điểm">${[1, 2, 3, 4, 5]
      .map((n) => `<span class="score-dot ${n <= score ? "filled" : ""}"></span>`)
      .join("")}</span>`;
  }

  function renderCompareMode() {
    return `
      <div class="compare-section">
        <div class="compare-strip">
          ${CONCEPTS.map(
            (c) => `
            <div class="compare-phone-col">
              <div class="compare-col-head">
                <h2 class="compare-col-title">${c.shortName}</h2>
                <button type="button" class="compare-open-btn" data-studio-mode="${c.id}">Mở đủ 11 mục</button>
              </div>
              <div class="mini-phone-wrap"><div class="mini-phone-scale">${buildDeviceFrame(c.id, true)}</div></div>
              <div style="font-size:11px;color:var(--studio-ink-muted);text-align:center;padding:0 4px;line-height:1.4;">${c.subtitle}</div>
            </div>`
          ).join("")}
        </div>

        <section class="matrix-card">
          <div class="matrix-head">
            <div>
              <h2 style="margin:0;font-size:15.5px;font-weight:800;">Ma trận so sánh 5 kiến trúc Mobile Full Web-Parity</h2>
              <p style="margin:2px 0 0;font-size:12px;color:var(--studio-ink-muted);">Cả 5 phương án đều chứa đủ 11/11 phân hệ Web + 6/6 tab Hồ sơ DN, khác biệt ở kiến trúc điều hướng &amp; thẩm mỹ</p>
            </div>
            <button type="button" class="vote-btn" data-studio-action="copy-summary">
              ${icon(appState.copyStatus ? "check" : "copy", 15)}<span>${appState.copyStatus || "Sao chép biên bản chốt UI"}</span>
            </button>
          </div>
          <div class="matrix-table-wrap">
            <table class="matrix-table">
              <thead>
                <tr>
                  <th>Tiêu chí đánh giá</th>
                  ${CONCEPTS.map((c) => `<th>${c.shortName}</th>`).join("")}
                </tr>
              </thead>
              <tbody>
                ${MATRIX_CRITERIA.map(
                  (cr) => `<tr><td style="font-weight:600;">${cr.label}</td>${CONCEPTS.map((c) => `<td>${renderScoreDots(c.scores[cr.key])}</td>`).join("")}</tr>`
                ).join("")}
                <tr>
                  <td style="font-weight:600;">Phù hợp nhất với</td>
                  ${CONCEPTS.map((c) => `<td style="font-size:11.5px;color:var(--studio-ink-muted);line-height:1.45;">${c.bestFor}</td>`).join("")}
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>
    `;
  }

  function renderAll() {
    renderHeaderTabs();
    const root = document.getElementById("studio-root");
    if (!root) return;
    root.innerHTML = appState.mode === "compare" ? renderCompareMode() : renderFocusMode(appState.mode);
  }

  function updateViewport(conceptId) {
    const st = appState.concepts[conceptId];
    document.querySelectorAll(`[data-viewport="${conceptId}"]`).forEach((vp) => {
      vp.innerHTML = renderShell(conceptId, st);
    });
    if (appState.mode === conceptId) {
      document.querySelectorAll(`[data-studio-action="jump-module"][data-id="${conceptId}"]`).forEach((btn) => {
        btn.setAttribute("aria-pressed", String(btn.dataset.module === st.module));
      });
    }
  }

  function buildMarkdownSummary() {
    const picks = appState.feedback.picks.map((id) => CONCEPTS.find((c) => c.id === id)?.title || id);
    const lines = [
      "# Biên bản chốt UI Mobile (Full Web-Parity) — FinIntel",
      "",
      `- **Phương án Shortlist:** ${picks.length ? picks.join(", ") : "(Chưa đánh dấu)"}`,
      "",
      "## Ghi chú từng phương án",
    ];
    for (const c of CONCEPTS) {
      const mark = appState.feedback.picks.includes(c.id) ? " [SHORTLIST]" : "";
      lines.push(`- **${c.title}${mark}:** ${appState.feedback.notes[c.id] || "(Chưa có ghi chú)"}`);
    }
    return lines.join("\n");
  }

  function handlePhoneAction(conceptId, el) {
    const action = el.dataset.action;
    const st = appState.concepts[conceptId];
    if (!st || !action) return false;

    if (action === "close-sheet") {
      st.sheet = null;
    } else if (action === "open-sheet") {
      st.sheet = el.dataset.sheet;
    } else if (action === "nav-module") {
      st.module = el.dataset.module;
      if (st.module !== "more-directory") st.lastRealModule = st.module;
      st.sheet = null;
    } else if (action === "open-company") {
      st.ticker = el.dataset.ticker;
      st.module = "company";
      st.lastRealModule = "company";
      st.sheet = null;
    } else if (action === "company-tab") {
      st.companyTab = el.dataset.tab;
    } else if (action === "stmt-type") {
      st.stmtType = el.dataset.val;
    } else if (action === "stmt-mode") {
      st.stmtMode = el.dataset.val;
    } else if (action === "open-lineage") {
      st.sheet = `lineage:${el.dataset.ratio}`;
    } else if (action === "open-rf") {
      st.sheet = `rf:${el.dataset.rfIdx}`;
    } else if (action === "set-scope") {
      st.scope = el.dataset.val;
    } else if (action === "set-period-type") {
      st.periodType = el.dataset.val;
    } else if (action === "set-period") {
      st.period = el.dataset.val;
    } else if (action === "goto-screener-preset") {
      st.scrPreset = el.dataset.preset;
      st.scrSector = "ALL";
      st.module = "screener";
    } else if (action === "goto-screener-sector") {
      st.scrSector = el.dataset.sector;
      st.scrPreset = "ALL";
      st.module = "screener";
    } else if (action === "scr-preset") {
      st.scrPreset = el.dataset.preset;
    } else if (action === "scr-sector") {
      st.scrSector = el.dataset.sector;
    } else if (action === "scr-view") {
      st.scrView = el.dataset.view;
    } else if (action === "toggle-compare-ticker") {
      const t = el.dataset.ticker;
      const idx = st.compareTickers.indexOf(t);
      if (idx >= 0 && st.compareTickers.length > 2) st.compareTickers.splice(idx, 1);
      else if (idx < 0 && st.compareTickers.length < 5) st.compareTickers.push(t);
    } else if (action === "compare-mode") {
      st.compareMode = el.dataset.mode;
    } else if (action === "toggle-watch") {
      const t = el.dataset.ticker;
      const list = st.watchlists[st.activeWatchlist];
      const idx = list.indexOf(t);
      if (idx >= 0) list.splice(idx, 1);
      else list.unshift(t);
    } else if (action === "wl-select") {
      st.activeWatchlist = el.dataset.name;
      st.noteTicker = st.watchlists[st.activeWatchlist][0] || "DGC";
    } else if (action === "wl-note-ticker") {
      st.noteTicker = el.dataset.ticker;
    } else if (action === "wl-to-compare") {
      st.compareTickers = (st.watchlists[st.activeWatchlist] || ["HPG", "HSG"]).slice(0, 4);
      st.module = "compare";
    } else if (action === "wl-to-stress") {
      st.stressScope = "WATCHLIST";
      st.module = "stress";
    } else if (action === "alerts-tab") {
      st.alertsTab = el.dataset.tab;
    } else if (action === "alerts-unread") {
      st.alertsUnreadOnly = el.dataset.val === "true";
    } else if (action === "alerts-mark-all") {
      TRIAGE_ALERTS.forEach((a) => st.reviewedAlerts.add(a.id));
    } else if (action === "toggle-alert-review") {
      const id = el.dataset.id;
      if (st.reviewedAlerts.has(id)) st.reviewedAlerts.delete(id);
      else st.reviewedAlerts.add(id);
    } else if (action === "toggle-channel") {
      st.channels[el.dataset.key] = !st.channels[el.dataset.key];
    } else if (action === "test-webhook") {
      st.webhookTested = true;
    } else if (action === "stress-scope") {
      st.stressScope = el.dataset.val;
    } else if (action === "stress-preset") {
      st.stressRev = Number(el.dataset.rev);
      st.stressRate = Number(el.dataset.rate);
      st.stressEbit = Number(el.dataset.ebit);
    } else if (action === "stress-tab") {
      st.stressTab = el.dataset.tab;
    } else if (action === "stress-pin-a") {
      if (st.stressPinnedA) {
        st.stressPinnedA = null;
      } else {
        const factor = Math.abs(st.stressRev) * 0.14 + (st.stressRate / 100) * 0.55 + Math.abs(st.stressEbit / 100) * 0.42;
        st.stressPinnedA = { distressPct: Math.min(46, +(15.9 + factor * 2.1).toFixed(1)) };
      }
    } else if (action === "private-select") {
      st.privateId = el.dataset.id;
    } else if (action === "private-run") {
      st.privateScoredId = el.dataset.id;
    } else if (action === "method-tab") {
      st.methodTab = el.dataset.tab;
    } else if (action === "dev-lang") {
      st.devLang = el.dataset.val;
    } else if (action === "dev-create-key") {
      const num = st.apiKeys.length + 1;
      st.apiKeys.unshift({
        id: `k${Date.now()}`,
        name: `Mobile Sync Key #${num}`,
        prefix: `fi_res_${String(Date.now()).slice(-4)}…`,
        created: "05/12/2026",
      });
    } else if (action === "dev-revoke-key") {
      st.apiKeys = st.apiKeys.filter((k) => k.id !== el.dataset.id);
    } else if (action === "profile-tab") {
      st.profileTab = el.dataset.tab;
    } else if (action === "toggle-pdpl") {
      st.pdpl[el.dataset.key] = !st.pdpl[el.dataset.key];
    } else if (action === "ops-advance") {
      const cur = st.opsStatuses[el.dataset.id] || "OPEN";
      st.opsStatuses[el.dataset.id] = cur === "OPEN" ? "IN_REVIEW" : "RESOLVED";
    } else {
      return false;
    }

    updateViewport(conceptId);
    return true;
  }

  document.addEventListener("click", (ev) => {
    const modeBtn = ev.target.closest("[data-studio-mode]");
    if (modeBtn) {
      appState.mode = modeBtn.dataset.studioMode;
      window.history.replaceState(null, "", `#${appState.mode}`);
      renderAll();
      return;
    }

    const studioAct = ev.target.closest("[data-studio-action]");
    if (studioAct) {
      const act = studioAct.dataset.studioAction;
      if (act === "set-width") {
        appState.compactWidth = studioAct.dataset.compact === "true";
        renderAll();
      } else if (act === "set-theme") {
        appState.concepts[studioAct.dataset.id].theme = studioAct.dataset.theme;
        renderAll();
      } else if (act === "jump-module") {
        const cid = studioAct.dataset.id;
        appState.concepts[cid].module = studioAct.dataset.module;
        appState.concepts[cid].lastRealModule = studioAct.dataset.module;
        appState.concepts[cid].sheet = null;
        updateViewport(cid);
      } else if (act === "toggle-pick") {
        const id = studioAct.dataset.id;
        const idx = appState.feedback.picks.indexOf(id);
        if (idx >= 0) appState.feedback.picks.splice(idx, 1);
        else appState.feedback.picks.push(id);
        saveFeedback(appState.feedback);
        renderAll();
      } else if (act === "copy-summary") {
        const md = buildMarkdownSummary();
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(md).catch(() => {});
        }
        appState.copyStatus = "Đã sao chép Markdown";
        renderAll();
        setTimeout(() => {
          appState.copyStatus = "";
          renderAll();
        }, 2200);
      }
      return;
    }

    if (ev.target.classList && ev.target.classList.contains("m-sheet-backdrop")) {
      const screenEl = ev.target.closest("[data-concept]");
      if (screenEl) handlePhoneAction(screenEl.dataset.concept, ev.target);
      return;
    }

    const phoneBtn = ev.target.closest("[data-action]");
    if (phoneBtn && !phoneBtn.classList.contains("m-sheet-backdrop")) {
      const screenEl = phoneBtn.closest("[data-concept]");
      if (screenEl) handlePhoneAction(screenEl.dataset.concept, phoneBtn);
    }
  });

  document.addEventListener("input", (ev) => {
    const target = ev.target;
    if (target.matches("[data-studio-note]")) {
      appState.feedback.notes[target.dataset.studioNote] = target.value;
      saveFeedback(appState.feedback);
      return;
    }

    const screenEl = target.closest("[data-concept]");
    if (!screenEl) return;
    const cid = screenEl.dataset.concept;
    const st = appState.concepts[cid];

    if (target.matches("[data-action='stress-slider']")) {
      const p = target.dataset.param;
      const v = Number(target.value);
      if (p === "rev") st.stressRev = v;
      if (p === "rate") st.stressRate = v;
      if (p === "ebit") st.stressEbit = v;
      updateViewport(cid);
      const next = document.querySelector(`[data-concept='${cid}'] [data-action='stress-slider'][data-param='${p}']`);
      if (next) next.focus();
    } else if (target.matches("[data-action='merton-slider']")) {
      st.mertonThreshold = Number(target.value);
      updateViewport(cid);
      const next = document.querySelector(`[data-concept='${cid}'] [data-action='merton-slider']`);
      if (next) next.focus();
    } else if (target.matches("[data-action='cmd-input']")) {
      st.cmdQuery = target.value;
      const pos = target.selectionStart || target.value.length;
      updateViewport(cid);
      const next = document.querySelector(`[data-concept='${cid}'] [data-action='cmd-input']`);
      if (next) {
        next.focus();
        next.setSelectionRange(pos, pos);
      }
    } else if (target.matches("[data-action='method-search']")) {
      st.methodSearch = target.value;
      const pos = target.selectionStart || target.value.length;
      updateViewport(cid);
      const next = document.querySelector(`[data-concept='${cid}'] [data-action='method-search']`);
      if (next) {
        next.focus();
        next.setSelectionRange(pos, pos);
      }
    } else if (target.matches("[data-action='wl-note-edit']")) {
      st.notes[target.dataset.ticker] = target.value;
    }
  });

  window.addEventListener("hashchange", () => {
    parseInitialHash();
    renderAll();
  });

  parseInitialHash();
  const footerNote = document.getElementById("footer-disclaimer");
  if (footerNote) footerNote.textContent = COMPLIANCE_DISCLAIMER;
  renderAll();
})();
