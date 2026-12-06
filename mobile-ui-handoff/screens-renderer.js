/**
 * FinIntel Continuity Mobile — Deterministic Renderer for All 34 Artboards & Interactive Prototype
 * Renders inside a realistic 390×844 / 375×812 phone viewport using 100% Design Tokens.
 */

window.FININTEL_SCREENS = (() => {
  const D = window.FININTEL_HANDOFF_DATA;
  const { ICONS, fmtNum, fmtInt, getCompany } = D;

  function badgeClass(tone) {
    if (tone === "low") return "fi-badge fi-badge-low";
    if (tone === "mid") return "fi-badge fi-badge-mid";
    if (tone === "high") return "fi-badge fi-badge-high";
    return "fi-badge fi-badge-neutral";
  }

  function renderStatusBar(platform = "ios") {
    if (platform === "android") {
      return `
        <div class="fi-statusbar" style="height:28px;font-size:11px;">
          <span>09:41</span>
          <div class="fi-status-icons"><span>5G</span><span>Wi-Fi</span><span>94%</span></div>
        </div>
      `;
    }
    return `
      <div class="fi-statusbar">
        <span>9:41</span>
        <div class="fi-island" aria-hidden="true"></div>
        <div class="fi-status-icons"><span>5G</span><span>94%</span></div>
      </div>
    `;
  }

  function renderRootTopBar(state) {
    const scopeShort = state.scope === "parent" ? "CTM" : "HN";
    const periodShort = state.period.replace("20", "");
    const unreadCount = state.alertsRead ? 0 : D.ALERTS.filter((a) => a.unread).length;
    return `
      <div class="fi-topbar">
        <div class="fi-brand-lockup">
          <div class="fi-brand-sq">${ICONS.brand}</div>
          <span class="fi-brand-name">FinIntel</span>
        </div>
        <div class="fi-top-right">
          <button type="button" class="fi-context-pill" data-act="open-context" aria-label="Bối cảnh báo cáo ${scopeShort} ${periodShort}">
            <span>${scopeShort} · ${periodShort}</span>
            <span style="width:12px;height:12px;display:inline-flex;">${ICONS.chevronDown}</span>
          </button>
          <button type="button" class="fi-icon-btn" data-act="open-search" aria-label="Tìm kiếm nhanh">${ICONS.search}</button>
          <button type="button" class="fi-icon-btn" data-act="nav" data-screen="S17" aria-label="Cảnh báo">
            ${ICONS.bell}
            ${unreadCount > 0 ? `<span class="fi-bell-dot">${unreadCount}</span>` : ""}
          </button>
        </div>
      </div>
    `;
  }

  function renderDetailTopBar(title, backScreen, rightHtml = "") {
    return `
      <div class="fi-topbar">
        <div class="fi-brand-lockup">
          <button type="button" class="fi-icon-btn" style="margin-left:-6px;" data-act="nav" data-screen="${backScreen}" aria-label="Quay lại">${ICONS.chevronLeft}</button>
          <span class="fi-brand-name" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${title}</span>
        </div>
        <div class="fi-top-right">${rightHtml}</div>
      </div>
    `;
  }

  function renderTabBar(activeTab) {
    const tabs = [
      { id: "S05", key: "overview", label: "Tổng quan", ico: ICONS.dashboard },
      { id: "S06", key: "screener", label: "Sàng lọc", ico: ICONS.filter },
      { id: "S08", key: "company", label: "Hồ sơ", ico: ICONS.building },
      { id: "S16", key: "watchlist", label: "Theo dõi", ico: ICONS.bookmark },
      { id: "S26", key: "more", label: "Thêm", ico: ICONS.menu },
    ];
    return `
      <nav class="fi-tabbar" aria-label="Điều hướng chính 5 tab">
        ${tabs
          .map(
            (t) => `
          <button type="button" class="fi-tab-item ${activeTab === t.key ? "is-active" : ""}" data-act="nav" data-screen="${t.id}">
            ${t.ico}
            <span>${t.label}</span>
          </button>`
          )
          .join("")}
        <div class="fi-home-ind" aria-hidden="true"></div>
      </nav>
    `;
  }

  function renderSparkline(values, colorVar) {
    const w = 136;
    const h = 38;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const range = max - min || 1;
    const pts = values
      .map((v, i) => {
        const x = (i / (values.length - 1)) * (w - 8) + 4;
        const y = h - 5 - ((v - min) / range) * (h - 10);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
    const last = pts.split(" ").pop().split(",");
    return `
      <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:38px;display:block;" aria-hidden="true">
        <polyline fill="none" stroke="var(${colorVar})" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="${pts}" />
        <circle cx="${last[0]}" cy="${last[1]}" r="3" fill="var(${colorVar})" />
      </svg>
    `;
  }

  function renderPentagon(seriesList, size = 192) {
    const w = size + 76;
    const h = size;
    const cx = w / 2;
    const cy = h / 2 + 5;
    const r = size * 0.31;
    const keys = [
      { k: "profit", lbl: "Sinh lời" },
      { k: "liquidity", lbl: "Thanh khoản" },
      { k: "leverage", lbl: "Đòn bẩy" },
      { k: "cashflow", lbl: "Dòng tiền" },
      { k: "forensic", lbl: "Pháp y" },
    ];
    const pointAt = (idx, pct) => {
      const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / 5;
      const rad = (pct / 100) * r;
      return [cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad];
    };
    const rings = [25, 50, 75, 100]
      .map((lv) => {
        const pts = keys.map((_, i) => pointAt(i, lv).map((n) => n.toFixed(1)).join(",")).join(" ");
        return `<polygon points="${pts}" fill="none" stroke="var(--chart-split-line)" stroke-width="1" />`;
      })
      .join("");
    const axes = keys
      .map((item, i) => {
        const [x, y] = pointAt(i, 100);
        const [lx, ly] = pointAt(i, 128);
        const anchor = i === 1 ? "start" : i === 4 ? "end" : "middle";
        const dx = i === 1 ? -6 : i === 4 ? 6 : 0;
        return `
          <line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--chart-split-line)" stroke-width="1" />
          <text x="${(lx + dx).toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="${anchor}" dominant-baseline="middle" fill="var(--ink-muted)" font-size="9.5" font-weight="600">${item.lbl}</text>
        `;
      })
      .join("");
    const polys = seriesList
      .map((s) => {
        const pts = keys.map((item, i) => pointAt(i, s.data[item.k] || 50).map((n) => n.toFixed(1)).join(",")).join(" ");
        return `<polygon points="${pts}" fill="${s.fill}" stroke="${s.stroke}" stroke-width="${s.dashed ? 1.5 : 2}" ${s.dashed ? 'stroke-dasharray="4 3"' : ""} />`;
      })
      .join("");
    return `<svg viewBox="0 0 ${w} ${h}" style="width:100%;max-width:${w}px;height:auto;margin:0 auto;display:block;" role="img" aria-label="Biểu đồ ngũ giác 5 trụ cột tài chính">${rings}${axes}${polys}</svg>`;
  }

  function renderScatterSvg(companies) {
    const w = 326;
    const h = 176;
    const padL = 34;
    const padB = 24;
    const padT = 12;
    const padR = 12;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    const dots = companies
      .map((c) => {
        const xNorm = Math.max(0, Math.min(1, (c.roe + 10) / 45));
        const yNorm = Math.max(0, Math.min(1, c.pd / 16));
        const cx = padL + xNorm * plotW;
        const cy = padT + (1 - yNorm) * plotH;
        const fill = c.tone === "high" ? "var(--risk-high)" : c.tone === "mid" ? "var(--risk-mid)" : "var(--risk-low)";
        return `
          <g>
            <circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="6" fill="${fill}" opacity="0.88" />
            <text x="${(cx + 8).toFixed(1)}" y="${(cy + 3).toFixed(1)}" fill="var(--ink)" font-size="9.5" font-family="var(--font-mono)" font-weight="700">${c.ticker}</text>
          </g>
        `;
      })
      .join("");
    return `
      <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;display:block;" role="img" aria-label="Biểu đồ phân tán 1Y PD theo ROE">
        <line x1="${padL}" y1="${padT}" x2="${padL}" y2="${h - padB}" stroke="var(--border-strong-color)" stroke-width="1" />
        <line x1="${padL}" y1="${h - padB}" x2="${w - padR}" y2="${h - padB}" stroke="var(--border-strong-color)" stroke-width="1" />
        <line x1="${padL}" y1="${padT + plotH * 0.5}" x2="${w - padR}" y2="${padT + plotH * 0.5}" stroke="var(--chart-split-line)" stroke-dasharray="3 3" />
        <text x="4" y="${padT + 8}" fill="var(--ink-subtle)" font-size="9" font-family="var(--font-mono)">16%</text>
        <text x="4" y="${h - padB}" fill="var(--ink-subtle)" font-size="9" font-family="var(--font-mono)">0%</text>
        <text x="${padL}" y="${h - 6}" fill="var(--ink-subtle)" font-size="9" font-family="var(--font-mono)">ROE −10%</text>
        <text x="${w - 48}" y="${h - 6}" fill="var(--ink-subtle)" font-size="9" font-family="var(--font-mono)">+35%</text>
        ${dots}
      </svg>
    `;
  }

  /* ========================================================================
     GROUP A: AUTH SCREENS (S01–S04)
     ======================================================================== */

  function renderS01() {
    return `
      <div class="fi-scroll" style="justify-content:space-between;padding:34px 20px 26px 20px;text-align:center;">
        <div></div>
        <div style="display:flex;flex-direction:column;align-items:center;gap:12px;">
          <div class="fi-brand-sq" style="width:56px;height:56px;border-radius:12px;">
            <span style="width:30px;height:30px;display:inline-flex;">${ICONS.brand}</span>
          </div>
          <div>
            <div style="font-size:22px;font-weight:700;letter-spacing:-0.02em;color:var(--ink);">FinIntel</div>
            <div style="font-size:12.5px;color:var(--ink-muted);margin-top:4px;">Phân tích tài chính &amp; cảnh báo rủi ro định lượng</div>
          </div>
          <div class="fi-badge fi-badge-accent" style="margin-top:4px;">Continuity Mobile · Đồng bộ phiên Web</div>
        </div>
        <div style="display:flex;flex-direction:column;gap:10px;width:100%;">
          <div class="fi-card" style="display:flex;flex-direction:column;align-items:center;gap:8px;padding:16px;">
            <span style="width:30px;height:30px;color:var(--accent-ink);display:inline-flex;">${ICONS.fingerprint}</span>
            <div style="font-size:13px;font-weight:700;">Mở khóa nhanh bằng Face ID / Vân tay</div>
            <div style="font-size:11.5px;color:var(--ink-muted);">Phiên của minhtuan@finintel.vn còn hiệu lực</div>
            <button type="button" class="fi-btn fi-btn-primary fi-btn-lg" data-act="nav" data-screen="S05">Xác thực sinh trắc học</button>
            <button type="button" class="fi-btn fi-btn-sm" style="width:100%;" data-act="nav" data-screen="S02">Đăng nhập bằng mật khẩu</button>
          </div>
          <div style="font-size:10.5px;color:var(--ink-subtle);">Phiên bản v2.4 · Tuân thủ NĐ 88/2014 &amp; Luật PDPL 91/2025</div>
        </div>
      </div>
    `;
  }

  function renderS02(state) {
    const showErr = state.loginErr;
    return `
      <div class="fi-scroll" style="padding:20px 16px;justify-content:center;">
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">
          <div class="fi-brand-sq" style="width:32px;height:32px;">${ICONS.brand}</div>
          <div>
            <div style="font-size:16px;font-weight:700;color:var(--ink);">Đăng nhập FinIntel</div>
            <div style="font-size:11.5px;color:var(--ink-muted);">Đồng bộ tức thì danh mục &amp; bộ lọc với FinIntel Web</div>
          </div>
        </div>

        <div class="fi-card" style="padding:16px;display:flex;flex-direction:column;gap:12px;">
          ${showErr ? `<div style="padding:9px 10px;border-radius:6px;background:var(--risk-high-soft);color:var(--risk-high);font-size:12px;font-weight:600;">Email hoặc mật khẩu chưa đúng. Vui lòng kiểm tra lại (còn 4 lần thử).</div>` : ""}
          <div class="fi-field">
            <label class="fi-label">Email công việc</label>
            <input class="fi-input ${showErr ? "is-error" : ""}" type="email" value="${state.loginEmail || "minhtuan@finintel.vn"}" data-input="loginEmail" />
          </div>
          <div class="fi-field">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <label class="fi-label">Mật khẩu</label>
              <button type="button" style="border:0;background:none;color:var(--accent-ink);font-size:11.5px;font-weight:600;padding:0;" data-act="nav" data-screen="S04">Quên mật khẩu?</button>
            </div>
            <div style="position:relative;">
              <input class="fi-input ${showErr ? "is-error" : ""}" type="${state.showPass ? "text" : "password"}" value="FinIntel@2026" style="padding-right:42px;" />
              <button type="button" class="fi-icon-btn" style="position:absolute;right:3px;top:3px;" data-act="toggle-pass" aria-label="Hiện ẩn mật khẩu">${ICONS.eye}</button>
            </div>
            ${showErr ? `<span class="fi-err-msg">Mật khẩu tối thiểu 8 ký tự gồm chữ hoa và số.</span>` : ""}
          </div>
          <button type="button" class="fi-btn fi-btn-primary fi-btn-lg" data-act="submit-login">Đăng nhập</button>
          <button type="button" class="fi-btn fi-btn-soft fi-btn-lg" data-act="nav" data-screen="S05">
            <span style="width:16px;height:16px;display:inline-flex;">${ICONS.fingerprint}</span>
            <span>Đăng nhập bằng sinh trắc học</span>
          </button>
          <div style="display:flex;justify-content:space-between;align-items:center;padding-top:4px;font-size:12px;color:var(--ink-muted);">
            <span>Chưa có tài khoản?</span>
            <button type="button" style="border:0;background:none;color:var(--accent-ink);font-weight:700;" data-act="nav" data-screen="S03">Tạo tài khoản mới</button>
          </div>
        </div>
        <div class="fi-legal">${D.COMPLIANCE_DISCLAIMER}</div>
      </div>
    `;
  }

  function renderS03(state) {
    const ok = !!state.pdplChecked;
    return `
      ${renderDetailTopBar("Đăng ký Tài khoản", "S02")}
      <div class="fi-scroll" style="padding:14px 16px;">
        <div class="fi-card" style="padding:14px;display:flex;flex-direction:column;gap:10px;">
          <div class="fi-field">
            <label class="fi-label">Họ và tên</label>
            <input class="fi-input" value="Nguyễn Minh Tuấn" />
          </div>
          <div class="fi-field">
            <label class="fi-label">Email công việc</label>
            <input class="fi-input" value="minhtuan@finintel.vn" />
          </div>
          <div class="fi-field">
            <label class="fi-label">Mật khẩu</label>
            <input class="fi-input" type="password" value="FinIntel@2026" />
            <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:4px;margin-top:3px;">
              <div style="height:4px;border-radius:2px;background:var(--risk-low);"></div>
              <div style="height:4px;border-radius:2px;background:var(--risk-low);"></div>
              <div style="height:4px;border-radius:2px;background:var(--risk-low);"></div>
              <div style="height:4px;border-radius:2px;background:var(--surface-muted);"></div>
            </div>
            <span style="font-size:11px;color:var(--risk-low);font-weight:600;">Độ mạnh: Tốt (đạt chuẩn ký tự)</span>
          </div>
          <div class="fi-field">
            <label class="fi-label">Vai trò phân tích</label>
            <div class="fi-seg">
              <button type="button" class="fi-seg-btn is-active">Phân tích</button>
              <button type="button" class="fi-seg-btn">Quản trị RR</button>
              <button type="button" class="fi-seg-btn">Cá nhân</button>
            </div>
          </div>
          <label style="display:flex;align-items:flex-start;gap:8px;padding:10px;border-radius:6px;background:var(--surface-muted);cursor:pointer;font-size:11.5px;color:var(--ink-muted);" data-act="toggle-pdpl">
            <input type="checkbox" ${ok ? "checked" : ""} style="margin-top:2px;width:16px;height:16px;accent-color:var(--primary);" />
            <span>Tôi đồng ý cho FinIntel xử lý dữ liệu cá nhân theo <strong style="color:var(--ink);">Luật PDPL 91/2025/QH15</strong>. Có thể xuất dữ liệu hoặc rút đồng ý bất cứ lúc nào.</span>
          </label>
          <button type="button" class="fi-btn fi-btn-primary fi-btn-lg ${ok ? "" : "is-disabled"}" ${ok ? 'data-act="nav" data-screen="S05"' : ""}>
            ${ok ? "Hoàn tất đăng ký" : "Tick đồng ý PDPL để tiếp tục"}
          </button>
        </div>
      </div>
    `;
  }

  function renderS04() {
    const digits = ["4", "8", "2", "9", "1", ""];
    return `
      ${renderDetailTopBar("Khôi phục Mật khẩu", "S02")}
      <div class="fi-scroll" style="padding:16px;">
        <div class="fi-card" style="padding:16px;display:flex;flex-direction:column;gap:12px;">
          <div>
            <div style="font-size:15px;font-weight:700;">Nhập mã xác thực 6 chữ số</div>
            <div style="font-size:12px;color:var(--ink-muted);margin-top:3px;">Đã gửi tới <span class="num" style="color:var(--ink);font-weight:600;">minhtuan@finintel.vn</span></div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(6,1fr);gap:6px;">
            ${digits
              .map(
                (d, idx) => `
              <div style="height:46px;border-radius:6px;border:${idx === 5 ? "2px solid var(--accent-ink)" : "1px solid var(--border-strong-color)"};background:var(--surface-muted);display:grid;place-items:center;font-family:var(--font-mono);font-size:18px;font-weight:700;">${d || "·"}</div>
            `
              )
              .join("")}
          </div>
          <div style="display:flex;justify-content:space-between;font-size:11.5px;color:var(--ink-muted);">
            <span>Hỗ trợ tự điền SMS / Email OTP</span>
            <span class="num" style="color:var(--accent-ink);font-weight:600;">Gửi lại sau 54s</span>
          </div>
          <div class="fi-field">
            <label class="fi-label">Mật khẩu mới</label>
            <input class="fi-input" type="password" value="FinIntel#2026" />
          </div>
          <button type="button" class="fi-btn fi-btn-primary fi-btn-lg" data-act="toast-nav" data-screen="S02" data-msg="Đã cập nhật mật khẩu thành công">Xác nhận đặt lại mật khẩu</button>
        </div>
      </div>
    `;
  }

  /* ========================================================================
     GROUP B: CORE 5 TABS + GLOBAL SHEETS
     ======================================================================== */

  function renderS05(state) {
    const m = D.MARKET_SUMMARY;
    const flashCls = state.flashDelta ? (state.flashDelta === "up" ? "fi-flash-up" : "fi-flash-down") : "";
    const safeW = (m.safeCount / m.totalIssuers) * 100;
    const greyW = (m.greyCount / m.totalIssuers) * 100;
    const distW = (m.distressCount / m.totalIssuers) * 100;
    const deteriorating = [D.COMPANIES[0], D.COMPANIES[3], D.COMPANIES[5]];
    return `
      ${renderRootTopBar(state)}
      ${state.offline ? `<div class="fi-offline-strip">${ICONS.wifiOff}<span>Ngoại tuyến · Dữ liệu lưu đệm lúc 14:15</span></div>` : ""}
      <div class="fi-scroll">
        ${
          !state.handoffDismissed
            ? `
          <div class="fi-handoff-strip">
            <div class="fi-handoff-left">
              ${ICONS.laptop}
              <div>
                <div class="fi-handoff-title">Tiếp tục từ Desktop · DGC</div>
                <div class="fi-handoff-meta">Tab Chất lượng LN · 2 phút trước</div>
              </div>
            </div>
            <div style="display:flex;align-items:center;gap:4px;">
              <button type="button" class="fi-btn fi-btn-primary fi-btn-sm" data-act="open-company" data-ticker="DGC" data-screen="S11">Mở tiếp</button>
              <button type="button" class="fi-icon-btn" style="width:28px;height:28px;" data-act="dismiss-handoff" aria-label="Ẩn">${ICONS.close}</button>
            </div>
          </div>`
            : ""
        }

        <div class="fi-kpi-grid">
          <button type="button" class="fi-kpi ${flashCls}" data-act="open-source" data-metric="Quy mô toàn thị trường">
            <span class="fi-kpi-label">DN phi tài chính</span>
            <span class="fi-kpi-val">${m.totalIssuers}</span>
            <span class="fi-kpi-sub">${state.period} · ${state.scope === "parent" ? "CT mẹ" : "Hợp nhất"}</span>
          </button>
          <button type="button" class="fi-kpi ${flashCls}" data-act="open-source" data-metric="Nhóm cảnh báo thấp R1–R2">
            <span class="fi-kpi-label">An toàn (R1–R2)</span>
            <span class="fi-kpi-val tone-low">${m.safeCount}</span>
            <span class="fi-kpi-sub">57,5% thị trường</span>
          </button>
          <button type="button" class="fi-kpi ${flashCls}" data-act="open-source" data-metric="Vùng xám Altman Z″">
            <span class="fi-kpi-label">Vùng xám (R3)</span>
            <span class="fi-kpi-val tone-mid">${m.greyCount}</span>
            <span class="fi-kpi-sub">23,6% · Cần theo dõi</span>
          </button>
          <button type="button" class="fi-kpi ${flashCls}" data-act="open-source" data-metric="Nhóm cảnh báo cao R4–R5">
            <span class="fi-kpi-label">Cảnh báo cao (R4–R5)</span>
            <span class="fi-kpi-val tone-high">${m.distressCount}</span>
            <span class="fi-kpi-sub">15,9% · ${m.highRedFlagCount} cờ đỏ</span>
          </button>
        </div>

        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">Phân bổ Vùng Altman Z″</h3>
            <span class="fi-card-sub num">665 có điểm · 20 N/A</span>
          </div>
          <div style="display:flex;height:10px;border-radius:4px;overflow:hidden;gap:2px;">
            <div style="width:${safeW.toFixed(1)}%;background:var(--risk-low);"></div>
            <div style="width:${greyW.toFixed(1)}%;background:var(--risk-mid);"></div>
            <div style="width:${distW.toFixed(1)}%;background:var(--risk-high);"></div>
          </div>
          <div style="display:flex;justify-content:space-between;margin-top:7px;font-size:11px;color:var(--ink-muted);">
            <span>An toàn <strong class="num tone-low">57,5%</strong></span>
            <span>Vùng xám <strong class="num tone-mid">23,6%</strong></span>
            <span>Kiệt quệ <strong class="num tone-high">15,9%</strong></span>
          </div>
        </div>

        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">Bản đồ Nhiệt Rủi ro theo Ngành</h3>
            <span class="fi-card-sub">Chạm ngành để lọc</span>
          </div>
          <div class="fi-treemap">
            ${D.SECTORS.slice(0, 6)
              .map(
                (s) => `
              <button type="button" class="fi-sector-tile t-${s.tone}" data-act="filter-sector" data-sector="${s.code}">
                <span style="font-size:12px;font-weight:700;color:var(--ink);">${s.name}</span>
                <div style="display:flex;justify-content:space-between;align-items:baseline;">
                  <span style="font-size:10.5px;color:var(--ink-muted);">${s.count} DN</span>
                  <span class="num tone-${s.tone}" style="font-size:12px;font-weight:700;">${fmtNum(s.distressPct)}% R4–R5</span>
                </div>
              </button>
            `
              )
              .join("")}
          </div>
        </div>

        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">Doanh nghiệp suy giảm cảnh báo</h3>
            <button type="button" style="border:0;background:none;color:var(--accent-ink);font-size:11.5px;font-weight:600;padding:0;" data-act="nav" data-screen="S06">Xem tất cả</button>
          </div>
          ${deteriorating
            .map(
              (c) => `
            <div class="fi-list-row" style="cursor:pointer;" data-act="open-company" data-ticker="${c.ticker}" data-screen="S08">
              <div style="min-width:0;">
                <div style="display:flex;align-items:center;gap:6px;">
                  <span class="num" style="font-weight:700;font-size:13px;">${c.ticker}</span>
                  <span class="${badgeClass(c.tone)}">${c.prevTier} → ${c.tier}</span>
                  ${c.tt99Bridge ? `<span class="fi-badge fi-badge-mid">TT99</span>` : ""}
                </div>
                <div style="font-size:11.5px;color:var(--ink-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:210px;">${c.name}</div>
              </div>
              <div style="text-align:right;flex-shrink:0;">
                <div class="num tone-${c.tone}" style="font-size:13px;font-weight:700;">${fmtNum(c.pd)}%</div>
                <div class="num" style="font-size:10.5px;color:var(--ink-subtle);">+${fmtNum(c.pdDelta)}đ%</div>
              </div>
            </div>
          `
            )
            .join("")}
        </div>

        <div class="fi-legal">${D.COMPLIANCE_DISCLAIMER}</div>
      </div>
      ${renderTabBar("overview")}
    `;
  }

  function renderS06(state) {
    const view = state.screenerView || "cards";
    const chip = state.screenerChip || "all";
    const selected = state.compareTickers || ["DGC", "FPT"];
    let rows = D.COMPANIES.slice();
    if (chip === "high") rows = rows.filter((c) => c.tier === "R4" || c.tier === "R5");
    if (chip === "mscore") rows = rows.filter((c) => c.mScore > -1.78);
    if (chip === "tt99") rows = rows.filter((c) => c.tt99Bridge);
    if (state.sectorFilter) rows = rows.filter((c) => c.sectorCode === state.sectorFilter);

    let bodyHtml = "";
    if (view === "table") {
      bodyHtml = `
        <div class="fi-table-wrap">
          <table class="fi-table">
            <thead>
              <tr>
                <th>Mã · Ngành</th>
                <th>Nhóm</th>
                <th>1Y PD</th>
                <th>Altman Z″</th>
                <th>M-Score</th>
                <th>F-Score</th>
                <th>ROE</th>
              </tr>
            </thead>
            <tbody>
              ${rows
                .map(
                  (c) => `
                <tr style="cursor:pointer;" data-act="open-company" data-ticker="${c.ticker}" data-screen="S08">
                  <td><strong>${c.ticker}</strong><div style="font-size:10px;color:var(--ink-subtle);">${c.sector}</div></td>
                  <td><span class="${badgeClass(c.tone)}">${c.tier}</span></td>
                  <td class="tone-${c.tone}" style="font-weight:700;">${fmtNum(c.pd)}%</td>
                  <td>${fmtNum(c.altmanZ, 2)}</td>
                  <td class="${c.mScore > -1.78 ? "tone-high" : ""}">${fmtNum(c.mScore, 2)}</td>
                  <td>${c.fScore}/9</td>
                  <td>${fmtNum(c.roe)}%</td>
                </tr>
              `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;
    } else if (view === "scatter") {
      bodyHtml = `
        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">Phân tán: 1Y PD (%) vs ROE (%)</h3>
            <span class="fi-card-sub">Góc dưới phải = Ổn định</span>
          </div>
          ${renderScatterSvg(rows)}
          <div style="display:flex;gap:10px;margin-top:8px;font-size:11px;color:var(--ink-muted);">
            <span><strong class="tone-low">●</strong> R1–R2</span>
            <span><strong class="tone-mid">●</strong> R3</span>
            <span><strong class="tone-high">●</strong> R4–R5</span>
          </div>
        </div>
      `;
    } else {
      bodyHtml = rows
        .map((c) => {
          const isSel = selected.includes(c.ticker);
          return `
          <div class="fi-card" style="padding:11px;${isSel ? "border-color:var(--accent-ink);" : ""}">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
              <div style="display:flex;align-items:flex-start;gap:8px;min-width:0;cursor:pointer;" data-act="open-company" data-ticker="${c.ticker}" data-screen="S08">
                <button type="button" class="fi-icon-btn" style="width:24px;height:24px;border:1px solid ${isSel ? "var(--primary)" : "var(--border-strong-color)"};background:${isSel ? "var(--primary)" : "var(--surface)"};color:#fff;border-radius:4px;" data-act="toggle-compare" data-ticker="${c.ticker}" aria-label="Chọn so sánh ${c.ticker}">
                  ${isSel ? `<span style="width:14px;height:14px;display:inline-flex;">${ICONS.check}</span>` : ""}
                </button>
                <div style="min-width:0;">
                  <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
                    <span class="num" style="font-size:13.5px;font-weight:700;">${c.ticker}</span>
                    <span class="${badgeClass(c.tone)}">${c.tier}</span>
                    <span style="font-size:10.5px;color:var(--ink-subtle);">${c.exchange} · ${c.sector}</span>
                  </div>
                  <div style="font-size:11.5px;color:var(--ink-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:195px;">${c.name}</div>
                </div>
              </div>
              <div style="text-align:right;cursor:pointer;" data-act="open-company" data-ticker="${c.ticker}" data-screen="S08">
                <div class="num tone-${c.tone}" style="font-size:14px;font-weight:700;">${fmtNum(c.pd)}%</div>
                <div style="font-size:10px;color:var(--ink-subtle);">1Y PD</div>
              </div>
            </div>
            <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:9px;padding-top:8px;border-top:1px solid var(--border-color);font-size:11px;">
              <div><span style="color:var(--ink-subtle);display:block;font-size:10px;">Z″</span><strong class="num">${fmtNum(c.altmanZ, 2)}</strong></div>
              <div><span style="color:var(--ink-subtle);display:block;font-size:10px;">M-Score</span><strong class="num ${c.mScore > -1.78 ? "tone-high" : ""}">${fmtNum(c.mScore, 2)}</strong></div>
              <div><span style="color:var(--ink-subtle);display:block;font-size:10px;">F-Score</span><strong class="num">${c.fScore}/9</strong></div>
              <div><span style="color:var(--ink-subtle);display:block;font-size:10px;">ROE</span><strong class="num">${fmtNum(c.roe)}%</strong></div>
            </div>
          </div>
        `;
        })
        .join("");
    }

    return `
      ${renderRootTopBar(state)}
      <div class="fi-scroll" style="padding-bottom:${selected.length >= 2 ? "62px" : "16px"};">
        <div style="display:flex;gap:6px;">
          <button type="button" class="fi-input" style="text-align:left;color:var(--ink-subtle);display:flex;align-items:center;gap:6px;height:38px;" data-act="open-search">
            <span style="width:15px;height:15px;display:inline-flex;">${ICONS.search}</span>
            <span>Tìm trong 685 mã DN...</span>
          </button>
          <button type="button" class="fi-btn fi-btn-sm" style="height:38px;flex-shrink:0;" data-act="nav" data-screen="S07">
            <span style="width:14px;height:14px;display:inline-flex;">${ICONS.sliders}</span>
            <span>Lọc (3)</span>
          </button>
        </div>

        <div class="fi-pill-scroll">
          <button type="button" class="fi-pill ${chip === "all" && !state.sectorFilter ? "is-active" : ""}" data-act="screener-chip" data-chip="all">Tất cả</button>
          <button type="button" class="fi-pill ${chip === "high" ? "is-active" : ""}" data-act="screener-chip" data-chip="high">R4–R5 cao</button>
          <button type="button" class="fi-pill ${chip === "mscore" ? "is-active" : ""}" data-act="screener-chip" data-chip="mscore">M-Score &gt; −1,78</button>
          <button type="button" class="fi-pill ${chip === "tt99" ? "is-active" : ""}" data-act="screener-chip" data-chip="tt99">Cầu nối TT99</button>
        </div>

        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
          <span style="font-size:11.5px;color:var(--ink-muted);"><strong class="num" style="color:var(--ink);">${rows.length}</strong> / 685 DN · Sắp 1Y PD ↓</span>
          <div class="fi-seg" style="width:176px;">
            <button type="button" class="fi-seg-btn ${view === "cards" ? "is-active" : ""}" data-act="screener-view" data-view="cards">Thẻ</button>
            <button type="button" class="fi-seg-btn ${view === "table" ? "is-active" : ""}" data-act="screener-view" data-view="table">Bảng</button>
            <button type="button" class="fi-seg-btn ${view === "scatter" ? "is-active" : ""}" data-act="screener-view" data-view="scatter">Scatter</button>
          </div>
        </div>

        ${bodyHtml}
      </div>

      ${
        selected.length >= 2
          ? `
        <div class="fi-compare-bar">
          <span style="font-size:12px;font-weight:600;">Đã chọn <span class="num">${selected.length}/5</span> (${selected.join(", ")})</span>
          <button type="button" class="fi-btn fi-btn-sm" style="background:#fff;color:#163a5f;border-color:#fff;" data-act="nav" data-screen="S19">So sánh ngay</button>
        </div>`
          : ""
      }
      ${renderTabBar("screener")}
    `;
  }

  function renderS07(state) {
    return `
      ${renderS06(state)}
      <div class="fi-scrim">
        <div class="fi-sheet" style="max-height:92%;">
          <div class="fi-sheet-handle"></div>
          <div class="fi-sheet-head">
            <strong style="font-size:14px;">Bộ lọc Đa tiêu chí</strong>
            <button type="button" class="fi-icon-btn" style="width:32px;height:32px;" data-act="nav" data-screen="S06" aria-label="Đóng">${ICONS.close}</button>
          </div>
          <div class="fi-sheet-body">
            <div class="fi-seg">
              <button type="button" class="fi-seg-btn is-active">Tiêu chí lọc</button>
              <button type="button" class="fi-seg-btn">Đã lưu (3)</button>
            </div>
            <div>
              <div class="fi-label" style="margin-bottom:6px;">Sàn giao dịch</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <span class="fi-pill is-active">HOSE</span>
                <span class="fi-pill is-active">HNX</span>
                <span class="fi-pill">UPCOM</span>
              </div>
            </div>
            <div>
              <div class="fi-label" style="margin-bottom:6px;">Nhóm cảnh báo rủi ro định lượng</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <span class="fi-pill">R1</span>
                <span class="fi-pill">R2</span>
                <span class="fi-pill is-active">R3</span>
                <span class="fi-pill is-active">R4</span>
                <span class="fi-pill is-active">R5</span>
              </div>
            </div>
            <div class="fi-card" style="padding:10px;display:flex;flex-direction:column;gap:8px;">
              <div style="display:flex;justify-content:space-between;font-size:12px;">
                <span style="font-weight:600;">Xác suất 1Y PD tối thiểu</span>
                <span class="num" style="font-weight:700;color:var(--accent-ink);">≥ 2,0%</span>
              </div>
              <input type="range" min="0" max="15" step="0.5" value="2" style="width:100%;accent-color:var(--primary);" />
              <div style="display:flex;justify-content:space-between;font-size:12px;">
                <span style="font-weight:600;">Piotroski F-Score</span>
                <span class="num" style="font-weight:700;color:var(--accent-ink);">0 – 6 / 9</span>
              </div>
              <input type="range" min="0" max="9" value="6" style="width:100%;accent-color:var(--primary);" />
            </div>
            <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 10px;border-radius:6px;background:var(--surface-muted);font-size:12px;">
              <span style="font-weight:600;">Chỉ hiện DN có cầu nối TT99/2025</span>
              <span class="fi-badge fi-badge-accent">Bật</span>
            </div>
          </div>
          <div class="fi-sheet-foot">
            <button type="button" class="fi-btn" style="flex:1;" data-act="nav" data-screen="S06">Đặt lại</button>
            <button type="button" class="fi-btn fi-btn-primary" style="flex:2;" data-act="toast-nav" data-screen="S06" data-msg="Đã áp dụng bộ lọc · 142 doanh nghiệp khớp">Áp dụng (142 DN)</button>
          </div>
        </div>
      </div>
    `;
  }

  /* ========================================================================
     GROUP C: COMPANY DOSSIER (6 TABS S08–S13 + TEAR-SHEET S14 + SOURCE S15)
     ======================================================================== */

  function renderCompanyChrome(state, activeTabKey, contentHtml) {
    const c = getCompany(state.ticker);
    const tabs = [
      { id: "S08", k: "overview", lbl: "Tổng quan" },
      { id: "S09", k: "financials", lbl: "BCTC" },
      { id: "S10", k: "ratios", lbl: "Tỷ số" },
      { id: "S11", k: "quality", lbl: "Chất lượng LN" },
      { id: "S12", k: "model", lbl: "Mô hình & SHAP" },
      { id: "S13", k: "sources", lbl: "Nguồn" },
    ];
    const headerRight = `
      <span class="${badgeClass(c.tone)}">${c.tier}</span>
      <button type="button" class="fi-icon-btn" data-act="toast" data-msg="Đã cập nhật ${c.ticker} trong Danh mục theo dõi" aria-label="Theo dõi">${ICONS.star}</button>
      <button type="button" class="fi-icon-btn" data-act="nav" data-screen="S14" aria-label="Xuất Tear-Sheet">${ICONS.fileText}</button>
    `;
    return `
      ${renderDetailTopBar(`${c.ticker} · ${c.exchange}`, "S06", headerRight)}
      <div style="background:var(--surface);border-bottom:1px solid var(--border-color);padding:6px 12px;flex-shrink:0;">
        <div class="fi-pill-scroll">
          ${tabs
            .map(
              (t) => `
            <button type="button" class="fi-pill ${activeTabKey === t.k ? "is-active" : ""}" data-act="nav" data-screen="${t.id}">${t.lbl}</button>
          `
            )
            .join("")}
        </div>
      </div>
      <div class="fi-scroll">
        ${contentHtml}
        <div class="fi-legal">${D.COMPLIANCE_DISCLAIMER}</div>
      </div>
      ${renderTabBar("company")}
    `;
  }

  function renderS08(state) {
    const c = getCompany(state.ticker);
    const body = `
      <div class="fi-card">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
          <div>
            <div style="font-size:13px;font-weight:700;">${c.name}</div>
            <div style="font-size:11px;color:var(--ink-subtle);">${c.sector} · Chuẩn ${c.taxonomy}</div>
          </div>
          <span class="fi-badge fi-badge-neutral num">${fmtInt(c.price)} đ</span>
        </div>
        <div style="display:flex;align-items:baseline;justify-content:space-between;margin-top:10px;padding-top:10px;border-top:1px solid var(--border-color);cursor:pointer;" data-act="open-source" data-metric="Xác suất kiệt quệ 1 năm (1Y PD)">
          <div>
            <div style="font-size:11px;color:var(--ink-muted);">Xác suất kiệt quệ 1 năm (1Y PD)</div>
            <div class="num tone-${c.tone}" style="font-size:26px;font-weight:700;line-height:1.15;">${fmtNum(c.pd)}%</div>
          </div>
          <div style="text-align:right;">
            <span class="${badgeClass(c.tone)}">Nhóm ${c.tier} · Lift ${fmtNum(c.lift)}×</span>
            <div class="num" style="font-size:11px;color:var(--ink-muted);margin-top:4px;">${c.positionLabel}</div>
          </div>
        </div>
      </div>

      <div class="fi-card" style="background:var(--surface-muted);">
        <div class="fi-card-head" style="margin-bottom:4px;">
          <h3 class="fi-card-title">Nhận định định lượng tổng hợp</h3>
          <span class="fi-card-sub">${state.period}</span>
        </div>
        <p style="margin:0;font-size:12px;color:var(--ink-muted);line-height:1.5;">${c.verdict}</p>
      </div>

      <div class="fi-kpi-grid">
        <div class="fi-card" style="padding:10px;">
          <div style="font-size:11px;color:var(--ink-muted);">Xu hướng 1Y PD (7 kỳ)</div>
          <div class="num tone-${c.tone}" style="font-size:14px;font-weight:700;margin-bottom:4px;">${fmtNum(c.pd)}% (${c.pdDelta >= 0 ? "+" : ""}${fmtNum(c.pdDelta)}đ%)</div>
          ${renderSparkline(c.pdHistory, c.tone === "high" ? "--risk-high" : "--risk-low")}
        </div>
        <div class="fi-card" style="padding:10px;">
          <div style="font-size:11px;color:var(--ink-muted);">Xu hướng Altman Z″</div>
          <div class="num tone-${c.altmanTone}" style="font-size:14px;font-weight:700;margin-bottom:4px;">${fmtNum(c.altmanZ, 2)} · ${c.altmanZone}</div>
          ${renderSparkline(c.zHistory, c.altmanTone === "low" ? "--risk-low" : "--risk-mid")}
        </div>
      </div>

      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Lịch đáo hạn Trái phiếu (Bond Wall)</h3>
          <span class="fi-card-sub">Tỷ đồng</span>
        </div>
        ${
          c.bonds.length
            ? c.bonds
                .map(
                  (b) => `
              <div style="margin-bottom:7px;">
                <div style="display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:3px;">
                  <span style="color:var(--ink-muted);">${b.horizon}</span>
                  <strong class="num">${fmtInt(b.amount)} tỷ (${b.share}%)</strong>
                </div>
                <div style="height:6px;border-radius:3px;background:var(--surface-muted);overflow:hidden;">
                  <div style="width:${b.share}%;height:100%;background:${b.horizon.includes("≤ 12") ? "var(--risk-high)" : "var(--accent-ink)"};"></div>
                </div>
              </div>
            `
                )
                .join("")
            : `<div style="font-size:12px;color:var(--ink-muted);">Không ghi nhận dư nợ trái phiếu doanh nghiệp tại ${state.period}.</div>`
        }
      </div>

      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
        <button type="button" class="fi-btn fi-btn-primary" data-act="nav" data-screen="S14">Xuất Tear-Sheet</button>
        <button type="button" class="fi-btn" data-act="nav" data-screen="S19">So sánh cùng ngành</button>
      </div>
    `;
    return renderCompanyChrome(state, "overview", body);
  }

  function renderS09(state) {
    const c = getCompany(state.ticker);
    const stmt = state.bctcStmt || "BS";
    const mode = state.bctcMode || "val";
    const rows = c.statements[stmt] || c.statements.IS;
    const body = `
      <div class="fi-seg">
        <button type="button" class="fi-seg-btn ${stmt === "IS" ? "is-active" : ""}" data-act="bctc-stmt" data-stmt="IS">KQKD</button>
        <button type="button" class="fi-seg-btn ${stmt === "BS" ? "is-active" : ""}" data-act="bctc-stmt" data-stmt="BS">CĐKT</button>
        <button type="button" class="fi-seg-btn ${stmt === "CF" ? "is-active" : ""}" data-act="bctc-stmt" data-stmt="CF">LCTT</button>
      </div>

      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <div class="fi-seg" style="width:170px;">
          <button type="button" class="fi-seg-btn ${mode === "val" ? "is-active" : ""}" data-act="bctc-mode" data-mode="val">Tỷ đồng</button>
          <button type="button" class="fi-seg-btn ${mode === "pct" ? "is-active" : ""}" data-act="bctc-mode" data-mode="pct">Tỷ trọng %</button>
        </div>
        <span class="fi-badge fi-badge-neutral">4 Quý gần nhất</span>
      </div>

      ${
        c.tt99Bridge
          ? `<div style="padding:8px 10px;border-radius:6px;background:var(--risk-mid-soft);color:var(--risk-mid);font-size:11.5px;font-weight:600;">Cầu nối TT99/2025 đang bật · Chạm dòng có nhãn TT99 để xem ánh xạ chỉ tiêu.</div>`
          : ""
      }

      <div class="fi-table-wrap">
        <table class="fi-table">
          <thead>
            <tr>
              <th>Khoản mục (${mode === "pct" ? "%" : "Tỷ đ"})</th>
              <th>Q3/26</th>
              <th>Q2/26</th>
              <th>Q1/26</th>
              <th>Q4/25</th>
            </tr>
          </thead>
          <tbody>
            ${rows
              .map(
                (r) => `
              <tr style="cursor:pointer;" data-act="open-source" data-metric="${r.name} (${stmt})">
                <td style="${r.bold ? "font-weight:700;" : ""}">
                  ${r.name}
                  ${r.tt99 ? `<span class="fi-badge fi-badge-mid" style="margin-left:4px;height:17px;font-size:9.5px;">TT99</span>` : ""}
                </td>
                ${(mode === "pct" ? r.pct : r.v)
                  .map((v) => `<td style="${r.bold ? "font-weight:700;" : ""}">${mode === "pct" ? `${fmtNum(v)}%` : fmtInt(v)}</td>`)
                  .join("")}
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      </div>
      <div style="font-size:11px;color:var(--ink-subtle);">Vuốt ngang vùng số liệu để xem đủ 4 kỳ · Chạm bất kỳ khoản mục nào để truy nguồn công thức &amp; mã chỉ tiêu.</div>
    `;
    return renderCompanyChrome(state, "financials", body);
  }

  function renderS10(state) {
    const c = getCompany(state.ticker);
    const ratios = [
      { lbl: "ROE (TTM)", val: `${fmtNum(c.roe)}%`, peer: "14,2%", pct: 74 },
      { lbl: "Biên EBIT cốt lõi", val: `${fmtNum(c.ebitMargin)}%`, peer: "12,8%", pct: 82 },
      { lbl: "Thanh toán hiện hành", val: `${fmtNum(c.currentRatio, 2)}×`, peer: "1,65×", pct: 76 },
      { lbl: "Nợ vay / VCSH", val: `${fmtNum(c.debtEquity, 2)}×`, peer: "0,68×", pct: 84 },
      { lbl: "CFO / LNST", val: `${fmtNum(c.cfoToNi, 2)}×`, peer: "0,95×", pct: 41 },
    ];
    const body = `
      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Ngũ giác 5 Trụ cột vs Trung vị ngành</h3>
          <span class="fi-card-sub">${c.sector}</span>
        </div>
        ${renderPentagon([
          { data: c.peerMedian, fill: "rgba(148,163,184,0.14)", stroke: "var(--ink-subtle)", dashed: true },
          { data: c.pillars, fill: "rgba(22,58,95,0.22)", stroke: "var(--accent-ink)", dashed: false },
        ])}
        <div style="display:flex;justify-content:center;gap:14px;font-size:11px;color:var(--ink-muted);margin-top:4px;">
          <span><strong style="color:var(--accent-ink);">■</strong> ${c.ticker}</span>
          <span><strong style="color:var(--ink-subtle);">┄</strong> Trung vị ngành</span>
        </div>
      </div>

      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Phân rã DuPont 3 Nhân tố</h3>
          <button type="button" style="border:0;background:none;color:var(--accent-ink);font-size:11px;font-weight:600;padding:0;" data-act="open-source" data-metric="Phân rã ROE DuPont">Truy nguồn</button>
        </div>
        <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;text-align:center;">
          <div style="padding:7px 4px;border-radius:6px;background:var(--surface-muted);"><div style="font-size:10px;color:var(--ink-subtle);">ROS</div><strong class="num" style="font-size:12px;">${c.dupont.ros}</strong></div>
          <div style="padding:7px 4px;border-radius:6px;background:var(--surface-muted);"><div style="font-size:10px;color:var(--ink-subtle);">Vòng TS</div><strong class="num" style="font-size:12px;">${c.dupont.turnover}</strong></div>
          <div style="padding:7px 4px;border-radius:6px;background:var(--surface-muted);"><div style="font-size:10px;color:var(--ink-subtle);">Đòn bẩy</div><strong class="num" style="font-size:12px;">${c.dupont.leverage}</strong></div>
          <div style="padding:7px 4px;border-radius:6px;background:var(--accent-soft);"><div style="font-size:10px;color:var(--accent-ink);">ROE</div><strong class="num" style="font-size:12px;color:var(--accent-ink);">${c.dupont.roe}</strong></div>
        </div>
      </div>

      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Đối chuẩn Tỷ số (Peer Band P25–P75)</h3>
          <span class="fi-card-sub">Chạm để truy nguồn</span>
        </div>
        ${ratios
          .map(
            (r) => `
          <div class="fi-list-row" style="flex-direction:column;align-items:stretch;gap:5px;cursor:pointer;" data-act="open-source" data-metric="${r.lbl}">
            <div style="display:flex;justify-content:space-between;font-size:12px;">
              <span style="font-weight:600;">${r.lbl}</span>
              <span class="num"><strong>${r.val}</strong> <span style="color:var(--ink-subtle);font-size:10.5px;">(Ngành ${r.peer})</span></span>
            </div>
            <div style="height:6px;border-radius:3px;background:var(--surface-muted);position:relative;">
              <div style="position:absolute;left:25%;width:50%;top:0;bottom:0;background:var(--border-strong-color);border-radius:3px;"></div>
              <div style="position:absolute;left:${r.pct}%;top:-2px;width:10px;height:10px;border-radius:9999px;background:var(--accent-ink);transform:translateX(-50%);"></div>
            </div>
          </div>
        `
          )
          .join("")}
      </div>
    `;
    return renderCompanyChrome(state, "ratios", body);
  }

  function renderS11(state) {
    const c = getCompany(state.ticker);
    const body = `
      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Chất lượng Lợi nhuận Cốt lõi (Core Earnings)</h3>
          <span class="num" style="font-weight:700;color:var(--accent-ink);">${fmtNum(c.coreEarningsRatio)}%</span>
        </div>
        <div style="height:8px;border-radius:4px;background:var(--surface-muted);overflow:hidden;display:flex;">
          <div style="width:${c.coreEarningsRatio}%;background:var(--accent-ink);"></div>
          <div style="width:${c.nonCoreDistortion}%;background:var(--risk-mid);"></div>
        </div>
        <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--ink-muted);margin-top:5px;">
          <span>LN cốt lõi: <strong class="num">${fmtNum(c.coreEarningsRatio)}%</strong></span>
          <span>Bóp méo phi cốt lõi: <strong class="num tone-mid">${fmtNum(c.nonCoreDistortion)}%</strong></span>
        </div>
      </div>

      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Beneish M-Score (8 biến dồn tích)</h3>
          <span class="${badgeClass(c.mScore > -1.78 ? "high" : "low")}">${fmtNum(c.mScore, 2)} · ${c.mFlag}</span>
        </div>
        <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;">
          ${c.beneishVars
            .map(
              (b) => `
            <div style="padding:6px;border-radius:5px;text-align:center;background:${b.flag ? "var(--risk-high-soft)" : "var(--surface-muted)"};">
              <div style="font-size:10px;color:var(--ink-subtle);font-family:var(--font-mono);">${b.k}</div>
              <div class="num ${b.flag ? "tone-high" : ""}" style="font-size:12px;font-weight:700;">${b.v}</div>
            </div>
          `
            )
            .join("")}
        </div>
      </div>

      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Piotroski F-Score (${c.fScore}/9 tiêu chí)</h3>
          <span class="${badgeClass(c.fScore >= 7 ? "low" : c.fScore >= 4 ? "mid" : "high")}">${c.fScore >= 7 ? "Mạnh" : c.fScore >= 4 ? "Trung bình" : "Yếu"}</span>
        </div>
        <div style="display:grid;grid-template-columns:repeat(2,1fr);gap:5px;font-size:11px;">
          ${D.PIOTROSKI_LABELS.slice(0, 6)
            .map((lbl, idx) => {
              const pass = c.fCriteria[idx];
              return `<div style="display:flex;align-items:center;gap:5px;color:${pass ? "var(--ink)" : "var(--ink-subtle)"};"><span class="num ${pass ? "tone-low" : "tone-high"}" style="font-weight:700;">${pass ? "✓" : "×"}</span><span>${lbl}</span></div>`;
            })
            .join("")}
        </div>
      </div>

      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Cờ đỏ Pháp y (RF_01–RF_10)</h3>
          <span class="${badgeClass(c.redFlags.length ? "high" : "low")}">${c.redFlags.length} cờ kích hoạt</span>
        </div>
        ${
          c.redFlags.length
            ? c.redFlags
                .map(
                  (rf) => `
              <div class="fi-list-row" style="flex-direction:column;align-items:stretch;gap:4px;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
                  <div style="display:flex;align-items:center;gap:6px;">
                    <span class="${badgeClass(rf.severity === "MEDIUM" ? "mid" : "high")}">${rf.code}</span>
                    <strong style="font-size:12px;">${rf.title}</strong>
                  </div>
                </div>
                <p style="margin:0;font-size:11.5px;color:var(--ink-muted);">${rf.evidence}</p>
                <button type="button" style="align-self:flex-start;border:0;background:none;padding:0;color:var(--accent-ink);font-family:var(--font-mono);font-size:10.5px;font-weight:600;" data-act="open-source" data-metric="${rf.code} · ${rf.title}">Truy nguồn công thức →</button>
              </div>
            `
                )
                .join("")
            : `<div style="padding:10px;border-radius:6px;background:var(--risk-low-soft);color:var(--risk-low);font-size:12px;font-weight:600;">Không ghi nhận cờ đỏ nào trong 10 quy tắc pháp y kỳ ${state.period}.</div>`
        }
      </div>
    `;
    return renderCompanyChrome(state, "quality", body);
  }

  function renderS12(state) {
    const c = getCompany(state.ticker);
    const maxAbs = Math.max(...c.shap.map((s) => Math.abs(s.impact)), 2);
    const body = `
      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Giải trình SHAP (Đóng góp vào 1Y PD)</h3>
          <span class="fi-card-sub">Log-odds</span>
        </div>
        ${c.shap
          .map((s) => {
            const wPct = Math.min(48, (Math.abs(s.impact) / maxAbs) * 46);
            const leftPct = s.dir === "risk" ? 50 : 50 - wPct;
            const col = s.dir === "risk" ? "var(--risk-high)" : "var(--risk-low)";
            return `
            <div class="fi-shap-row">
              <div style="display:flex;justify-content:space-between;font-size:11.5px;">
                <span>${s.label}</span>
                <strong class="num" style="color:${col};">${s.impact > 0 ? "+" : ""}${fmtNum(s.impact, 2)}</strong>
              </div>
              <div class="fi-shap-track">
                <div class="fi-shap-axis"></div>
                <div class="fi-shap-bar" style="left:${leftPct.toFixed(1)}%;width:${wPct.toFixed(1)}%;background:${col};"></div>
              </div>
            </div>
          `;
          })
          .join("")}
      </div>

      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Đối chứng Thị trường · Merton DTD</h3>
          <span class="${badgeClass(c.mertonDtd < 1.5 ? "high" : c.mertonDtd < 2.5 ? "mid" : "low")}">${fmtNum(c.mertonDtd, 2)}σ</span>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">
          <div style="padding:8px;border-radius:6px;background:var(--surface-muted);">
            <div style="font-size:10.5px;color:var(--ink-subtle);">Khoảng cách kiệt quệ</div>
            <div class="num" style="font-size:16px;font-weight:700;">${fmtNum(c.mertonDtd, 2)}σ</div>
          </div>
          <div style="padding:8px;border-radius:6px;background:var(--surface-muted);">
            <div style="font-size:10.5px;color:var(--ink-subtle);">EDF 1 năm (Thị trường)</div>
            <div class="num" style="font-size:16px;font-weight:700;">${fmtNum(c.edf, 2)}%</div>
          </div>
        </div>
        <div style="font-size:11.5px;color:var(--ink-muted);">Kết hợp dữ liệu giá EOD (04/12/2026) và cấu trúc nợ ngắn/dài hạn để đối chứng sớm biến động thị trường.</div>
      </div>

      <div class="fi-card" style="display:flex;justify-content:space-between;align-items:center;">
        <div>
          <div style="font-size:12px;font-weight:700;">XGBoost Đơn điệu + Hiệu chỉnh Platt</div>
          <div style="font-size:11px;color:var(--ink-subtle);">ROC-AUC 0,879 · Kiểm định Out-of-Time PIT</div>
        </div>
        <button type="button" class="fi-btn fi-btn-sm" data-act="nav" data-screen="S22">Model Card</button>
      </div>
    `;
    return renderCompanyChrome(state, "model", body);
  }

  function renderS13(state) {
    const c = getCompany(state.ticker);
    const body = `
      <div class="fi-card">
        <div class="fi-card-head">
          <h3 class="fi-card-title">Lịch sử Hồ sơ BCTC &amp; Kiểm chứng SHA-256</h3>
          <span class="fi-card-sub">${c.filings.length} bản ghi</span>
        </div>
        ${c.filings
          .map(
            (f, idx) => `
          <div class="fi-list-row" style="flex-direction:column;align-items:stretch;gap:5px;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <div style="display:flex;align-items:center;gap:6px;">
                <strong class="num" style="font-size:13px;">${f.period}</strong>
                <span class="fi-badge ${idx === 0 ? "fi-badge-accent" : "fi-badge-neutral"}">${f.status}</span>
              </div>
              <span class="num" style="font-size:11px;color:var(--ink-subtle);">${f.date}</span>
            </div>
            <div style="font-size:11.5px;color:var(--ink-muted);">Ý kiến: <strong style="color:${f.opinion.includes("Ngoại trừ") ? "var(--risk-high)" : "var(--ink)"};">${f.opinion}</strong> · ${f.reason}</div>
            <div style="display:flex;justify-content:space-between;align-items:center;padding:6px 8px;border-radius:5px;background:var(--surface-muted);">
              <span class="num" style="font-size:10.5px;color:var(--ink-subtle);">SHA-256: ${f.sha}</span>
              <button type="button" class="fi-btn fi-btn-sm" style="min-height:26px;padding:0 8px;" data-act="toast" data-msg="Đã sao chép mã băm SHA-256 hồ sơ ${f.period}">Chép</button>
            </div>
          </div>
        `
          )
          .join("")}
      </div>
    `;
    return renderCompanyChrome(state, "sources", body);
  }

  function renderS14(state) {
    const c = getCompany(state.ticker);
    return `
      ${renderDetailTopBar(`Tear-Sheet · ${c.ticker}`, "S08", `<span class="fi-badge fi-badge-neutral">A4 Preview</span>`)}
      <div class="fi-scroll" style="background:#f1f5f9;">
        <div style="background:#ffffff;color:#0f172a;border:1px solid #cbd5e1;border-radius:6px;padding:14px;display:flex;flex-direction:column;gap:10px;">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #163a5f;padding-bottom:8px;">
            <div>
              <div style="font-size:16px;font-weight:700;color:#163a5f;">${c.ticker} · ${c.name}</div>
              <div style="font-size:11px;color:#475569;">${c.exchange} · ${c.sector} · ${state.period} · Hợp nhất</div>
            </div>
            <span style="padding:3px 7px;border-radius:4px;background:${c.tone === "high" ? "#fdecec" : "#eaf7ef"};color:${c.tone === "high" ? "#991b1b" : "#166534"};font-family:var(--font-mono);font-size:11px;font-weight:700;">${c.tier} · ${fmtNum(c.pd)}%</span>
          </div>
          <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;text-align:center;">
            <div style="border:1px solid #e2e8f0;border-radius:4px;padding:6px;"><div style="font-size:9.5px;color:#475569;">1Y PD</div><strong class="num" style="font-size:13px;">${fmtNum(c.pd)}%</strong></div>
            <div style="border:1px solid #e2e8f0;border-radius:4px;padding:6px;"><div style="font-size:9.5px;color:#475569;">Altman Z″</div><strong class="num" style="font-size:13px;">${fmtNum(c.altmanZ, 2)}</strong></div>
            <div style="border:1px solid #e2e8f0;border-radius:4px;padding:6px;"><div style="font-size:9.5px;color:#475569;">M-Score</div><strong class="num" style="font-size:13px;">${fmtNum(c.mScore, 2)}</strong></div>
            <div style="border:1px solid #e2e8f0;border-radius:4px;padding:6px;"><div style="font-size:9.5px;color:#475569;">F-Score</div><strong class="num" style="font-size:13px;">${c.fScore}/9</strong></div>
          </div>
          <div style="font-size:11.5px;line-height:1.45;color:#334155;">${c.verdict}</div>
          <div style="font-size:10px;color:#64748b;border-top:1px solid #e2e8f0;padding-top:6px;">Bản tóm tắt tự động dùng bảng màu sáng chuẩn in A4 · ${D.COMPLIANCE_DISCLAIMER}</div>
        </div>
      </div>
      <div style="padding:10px 12px 18px 12px;background:var(--surface);border-top:1px solid var(--border-color);display:grid;grid-template-columns:1fr 1fr;gap:8px;flex-shrink:0;">
        <button type="button" class="fi-btn fi-btn-primary" data-act="toast" data-msg="Đang tạo file PDF A4 cho ${c.ticker}...">Xuất PDF A4</button>
        <button type="button" class="fi-btn" data-act="toast" data-msg="Đã tải bảng Excel (XLSX) cho ${c.ticker}">Tải Excel</button>
      </div>
    `;
  }

  function renderS15(state) {
    const metric = state.sourceMetric || "ROE (Tỷ suất sinh lời trên VCSH)";
    const c = getCompany(state.ticker);
    return `
      ${renderS10(state)}
      <div class="fi-scrim">
        <div class="fi-sheet">
          <div class="fi-sheet-handle"></div>
          <div class="fi-sheet-head">
            <div>
              <div style="font-size:13.5px;font-weight:700;">Truy nguồn Công thức</div>
              <div style="font-size:11px;color:var(--ink-muted);">${c.ticker} · ${metric}</div>
            </div>
            <button type="button" class="fi-icon-btn" style="width:32px;height:32px;" data-act="close-sheet" aria-label="Đóng">${ICONS.close}</button>
          </div>
          <div class="fi-sheet-body">
            <div style="padding:10px;border-radius:6px;background:var(--surface-muted);font-family:var(--font-mono);font-size:11.5px;color:var(--ink);">
              ROE = LNST CĐ công ty mẹ (TTM) / VCSH bình quân 4 quý
            </div>
            <div class="fi-card" style="padding:10px;">
              <div class="fi-list-row" style="padding-top:0;">
                <span style="font-size:12px;color:var(--ink-muted);">Tử số · Mã 61 (KQKD TTM)</span>
                <strong class="num">2.124 tỷ đ</strong>
              </div>
              <div class="fi-list-row">
                <span style="font-size:12px;color:var(--ink-muted);">Mẫu số · Mã 400 (CĐKT BQ)</span>
                <strong class="num">11.543 tỷ đ</strong>
              </div>
              <div class="fi-list-row" style="padding-bottom:0;">
                <span style="font-size:12px;font-weight:700;">Kết quả kiểm chứng</span>
                <strong class="num" style="color:var(--accent-ink);">18,4%</strong>
              </div>
            </div>
            <div style="padding:9px 10px;border-radius:6px;border:1px solid var(--border-color);font-size:11.5px;color:var(--ink-muted);">
              <div>Hồ sơ: <strong style="color:var(--ink);">BCTC HN Soát xét ${state.period} (${c.taxonomy})</strong></div>
              <div class="num" style="margin-top:4px;font-size:10.5px;">SHA-256: 9f3a8c71e2b4...41d2</div>
            </div>
          </div>
          <div class="fi-sheet-foot">
            <button type="button" class="fi-btn" style="flex:1;" data-act="toast" data-msg="Đã sao chép mã kiểm chứng SHA-256">Sao chép SHA-256</button>
            <button type="button" class="fi-btn fi-btn-primary" style="flex:1;" data-act="close-sheet">Đóng</button>
          </div>
        </div>
      </div>
    `;
  }

  /* ========================================================================
     WATCHLIST (S16), ALERTS (S17–S18), PRO TOOLS (S19–S21), SYSTEM (S22–S26)
     ======================================================================== */

  function renderS16(state) {
    const items = [D.COMPANIES[0], D.COMPANIES[1], D.COMPANIES[2], D.COMPANIES[4]];
    return `
      ${renderRootTopBar(state)}
      <div class="fi-scroll">
        <div class="fi-pill-scroll">
          <span class="fi-pill is-active">Danh mục chính (4)</span>
          <span class="fi-pill">Rủi ro cao (2)</span>
          <span class="fi-pill">Quan sát Q3</span>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:center;padding:7px 10px;border-radius:6px;background:var(--accent-soft);font-size:11.5px;">
          <span style="color:var(--accent-ink);font-weight:600;">Đã đồng bộ đám mây với FinIntel Web · 14:20</span>
          <span class="num" style="font-size:10.5px;color:var(--ink-muted);">Auto</span>
        </div>
        ${items
          .map(
            (c) => `
          <div class="fi-card" style="padding:11px;display:flex;flex-direction:column;gap:7px;">
            <div style="display:flex;justify-content:space-between;align-items:center;cursor:pointer;" data-act="open-company" data-ticker="${c.ticker}" data-screen="S08">
              <div style="display:flex;align-items:center;gap:6px;">
                <strong class="num" style="font-size:14px;">${c.ticker}</strong>
                <span class="${badgeClass(c.tone)}">${c.tier} · ${fmtNum(c.pd)}%</span>
              </div>
              <div style="text-align:right;">
                <strong class="num" style="font-size:12.5px;">${fmtInt(c.price)} đ</strong>
                <span class="num ${c.priceDelta >= 0 ? "tone-up" : "tone-down"}" style="font-size:11px;margin-left:4px;">${c.priceDelta >= 0 ? "+" : ""}${fmtNum(c.priceDelta)}%</span>
              </div>
            </div>
            <div style="padding:7px 9px;border-radius:5px;background:var(--surface-muted);font-size:11.5px;color:var(--ink-muted);">
              <strong style="color:var(--ink);">Ghi chú:</strong> ${c.note}
            </div>
            <div style="display:flex;justify-content:flex-end;gap:6px;">
              <button type="button" class="fi-btn fi-btn-sm" data-act="toast" data-msg="Mở trình sửa ghi chú cho ${c.ticker}">Sửa ghi chú</button>
              <button type="button" class="fi-btn fi-btn-sm" data-act="nav" data-screen="S19">So sánh</button>
            </div>
          </div>
        `
          )
          .join("")}
      </div>
      ${renderTabBar("watchlist")}
    `;
  }

  function renderS17(state) {
    const readAll = !!state.alertsRead;
    return `
      ${renderDetailTopBar("Cảnh báo & Triage", "S05", `<button type="button" class="fi-btn fi-btn-sm" data-act="mark-alerts-read">Đọc hết</button>`)}
      <div class="fi-scroll">
        <div class="fi-seg">
          <button type="button" class="fi-seg-btn is-active" data-act="nav" data-screen="S17">Hộp thư (${readAll ? 0 : 3})</button>
          <button type="button" class="fi-seg-btn" data-act="nav" data-screen="S18">Kênh &amp; Quy tắc</button>
        </div>
        <div class="fi-pill-scroll">
          <span class="fi-pill is-active">Tất cả</span>
          <span class="fi-pill">Trọng yếu</span>
          <span class="fi-pill">TT99</span>
          <span class="fi-pill">Cải thiện</span>
        </div>
        ${D.ALERTS.map((a) => {
          const tone = a.severity === "CRITICAL" || a.severity === "HIGH" ? "high" : a.severity === "MID" ? "mid" : "low";
          const isUnread = a.unread && !readAll;
          return `
            <div class="fi-card" style="padding:11px;cursor:pointer;${isUnread ? "border-color:var(--accent-ink);" : ""}" data-act="open-company" data-ticker="${a.ticker}" data-screen="${a.targetTab === "quality" ? "S11" : a.targetTab === "model" ? "S12" : a.targetTab === "financials" ? "S09" : "S08"}">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
                <div style="display:flex;align-items:center;gap:6px;">
                  ${isUnread ? `<span style="width:7px;height:7px;border-radius:9999px;background:var(--accent-ink);"></span>` : ""}
                  <strong class="num" style="font-size:13px;">${a.ticker}</strong>
                  <span class="${badgeClass(tone)}">${a.badge}</span>
                </div>
                <span style="font-size:10.5px;color:var(--ink-subtle);">${a.time}</span>
              </div>
              <div style="font-size:12.5px;font-weight:700;margin-bottom:3px;">${a.title}</div>
              <div style="font-size:11.5px;color:var(--ink-muted);">${a.summary}</div>
              <div style="font-size:10.5px;color:var(--ink-subtle);margin-top:5px;">Nguồn: ${a.source}</div>
            </div>
          `;
        }).join("")}
      </div>
      ${renderTabBar("overview")}
    `;
  }

  function renderS18(state) {
    const whOk = !!state.webhookTested;
    return `
      ${renderDetailTopBar("Cảnh báo & Triage", "S05")}
      <div class="fi-scroll">
        <div class="fi-seg">
          <button type="button" class="fi-seg-btn" data-act="nav" data-screen="S17">Hộp thư</button>
          <button type="button" class="fi-seg-btn is-active" data-act="nav" data-screen="S18">Kênh &amp; Quy tắc</button>
        </div>
        <div class="fi-card">
          <h3 class="fi-card-title" style="margin-bottom:8px;">Kênh nhận cảnh báo tức thì</h3>
          <div class="fi-list-row"><span>Thông báo đẩy (iOS / Android)</span><span class="fi-badge fi-badge-low">Bật</span></div>
          <div class="fi-list-row"><span>Email tổng hợp 08:00 sáng</span><span class="fi-badge fi-badge-low">Bật</span></div>
          <div class="fi-list-row"><span>Telegram Bot (@finintel_bot)</span><span class="fi-badge fi-badge-accent">Đã nối</span></div>
          <div style="padding-top:9px;display:flex;flex-direction:column;gap:7px;">
            <label class="fi-label">Webhook Endpoint (Nội bộ)</label>
            <input class="fi-input num" style="height:36px;font-size:11.5px;" value="https://risk.desk.vn/hooks/finintel" />
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <button type="button" class="fi-btn fi-btn-sm" data-act="test-webhook">Gửi thử Webhook</button>
              ${whOk ? `<span class="fi-badge fi-badge-low num">200 OK · 142ms</span>` : `<span style="font-size:11px;color:var(--ink-subtle);">Chưa kiểm thử</span>`}
            </div>
          </div>
        </div>
        <div class="fi-card">
          <h3 class="fi-card-title" style="margin-bottom:8px;">Ngưỡng kích hoạt tự động</h3>
          <div class="fi-list-row"><span>Chuyển nhóm cảnh báo (R1–R5)</span><span class="fi-badge fi-badge-low">Bật</span></div>
          <div class="fi-list-row"><span>Xác suất 1Y PD vượt ngưỡng</span><span class="num" style="font-weight:700;">≥ 4,0%</span></div>
          <div class="fi-list-row"><span>Merton DTD dưới ngưỡng thị trường</span><span class="num" style="font-weight:700;">&lt; 1,50σ</span></div>
          <div class="fi-list-row"><span>Ý kiến kiểm toán VSA 705 / Đổi kiểm toán</span><span class="fi-badge fi-badge-high">Tức thì</span></div>
        </div>
        <button type="button" class="fi-btn fi-btn-primary fi-btn-lg" data-act="toast" data-msg="Đã lưu cấu hình kênh &amp; quy tắc cảnh báo">Lưu cấu hình</button>
      </div>
      ${renderTabBar("more")}
    `;
  }

  function renderS19(state) {
    const tickers = state.compareTickers && state.compareTickers.length >= 2 ? state.compareTickers : ["DGC", "FPT", "HPG"];
    const list = tickers.map(getCompany);
    const colors = ["var(--risk-high)", "var(--risk-low)", "var(--accent-ink)", "var(--risk-mid)", "var(--ink-muted)"];
    return `
      ${renderDetailTopBar("So sánh 2–5 Doanh nghiệp", "S26")}
      <div class="fi-scroll">
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          ${list
            .map(
              (c, i) => `
            <span class="fi-pill is-active" style="border-color:${colors[i]};">
              <span style="width:7px;height:7px;border-radius:9999px;background:${colors[i]};"></span>
              <span class="num">${c.ticker}</span>
            </span>
          `
            )
            .join("")}
          <button type="button" class="fi-pill" data-act="open-search">+ Thêm mã (tối đa 5)</button>
        </div>

        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">Chồng Ngũ giác 5 Trụ cột</h3>
            <span class="fi-card-sub">${list.length} doanh nghiệp</span>
          </div>
          ${renderPentagon(
            list.map((c, i) => ({
              data: c.pillars,
              fill: i === 0 ? "rgba(153,27,27,0.12)" : i === 1 ? "rgba(22,101,52,0.12)" : "rgba(22,58,95,0.12)",
              stroke: colors[i],
              dashed: i === 2,
            })),
            188
          )}
        </div>

        <div class="fi-table-wrap">
          <table class="fi-table">
            <thead>
              <tr>
                <th>Chỉ tiêu</th>
                ${list.map((c) => `<th>${c.ticker}</th>`).join("")}
              </tr>
            </thead>
            <tbody>
              <tr><td>Nhóm cảnh báo</td>${list.map((c) => `<td><span class="${badgeClass(c.tone)}">${c.tier}</span></td>`).join("")}</tr>
              <tr><td>1Y PD</td>${list.map((c) => `<td class="tone-${c.tone}" style="font-weight:700;">${fmtNum(c.pd)}%</td>`).join("")}</tr>
              <tr><td>Altman Z″</td>${list.map((c) => `<td>${fmtNum(c.altmanZ, 2)}</td>`).join("")}</tr>
              <tr><td>Beneish M</td>${list.map((c) => `<td class="${c.mScore > -1.78 ? "tone-high" : ""}">${fmtNum(c.mScore, 2)}</td>`).join("")}</tr>
              <tr><td>Piotroski F</td>${list.map((c) => `<td>${c.fScore}/9</td>`).join("")}</tr>
              <tr><td>ROE</td>${list.map((c) => `<td>${fmtNum(c.roe)}%</td>`).join("")}</tr>
              <tr><td>Nợ / VCSH</td>${list.map((c) => `<td>${fmtNum(c.debtEquity, 2)}×</td>`).join("")}</tr>
              <tr><td>CFO / LNST</td>${list.map((c) => `<td>${fmtNum(c.cfoToNi, 2)}×</td>`).join("")}</tr>
            </tbody>
          </table>
        </div>
      </div>
      ${renderTabBar("more")}
    `;
  }

  function renderS20(state) {
    const rateBps = state.stressRate ?? 300;
    const revDrop = state.stressRev ?? -15;
    const c = getCompany(state.ticker);
    const shockedPd = Math.min(28, Math.max(0.2, c.pd + (rateBps / 100) * 0.48 + (Math.abs(revDrop) / 10) * 1.15));
    const shockedIcr = Math.max(0.3, c.icr * (1 - rateBps / 900) * (1 + revDrop / 100));
    const newTier = shockedPd >= 10 ? "R5" : shockedPd >= 4 ? "R4" : shockedPd >= 2 ? "R3" : "R2";
    const pinnedA = state.pinnedStressA;
    return `
      ${renderDetailTopBar("Kịch bản Sốc Stress-Test", "S26")}
      <div class="fi-scroll">
        <div class="fi-seg">
          <button type="button" class="fi-seg-btn is-active">1 DN (${c.ticker})</button>
          <button type="button" class="fi-seg-btn">Danh mục</button>
          <button type="button" class="fi-seg-btn">Thị trường</button>
        </div>
        <div class="fi-pill-scroll">
          <button type="button" class="fi-pill ${rateBps === 300 && revDrop === -15 ? "is-active" : ""}" data-act="stress-preset" data-rate="300" data-rev="-15">Lãi suất +300bps</button>
          <button type="button" class="fi-pill ${revDrop === -25 ? "is-active" : ""}" data-act="stress-preset" data-rate="150" data-rev="-25">Doanh thu −25%</button>
          <button type="button" class="fi-pill ${rateBps === 450 ? "is-active" : ""}" data-act="stress-preset" data-rate="450" data-rev="-30">Sốc kép 2022</button>
        </div>

        <div class="fi-card" style="display:flex;flex-direction:column;gap:10px;">
          <div>
            <div style="display:flex;justify-content:space-between;font-size:12px;">
              <span style="font-weight:600;">Cú sốc lãi suất vay</span>
              <strong class="num tone-high">+${rateBps} bps</strong>
            </div>
            <input type="range" min="0" max="500" step="50" value="${rateBps}" style="width:100%;accent-color:var(--primary);" data-slider="stressRate" />
          </div>
          <div>
            <div style="display:flex;justify-content:space-between;font-size:12px;">
              <span style="font-weight:600;">Suy giảm doanh thu thuần</span>
              <strong class="num tone-high">${revDrop}%</strong>
            </div>
            <input type="range" min="-40" max="0" step="5" value="${revDrop}" style="width:100%;accent-color:var(--primary);" data-slider="stressRev" />
          </div>
        </div>

        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">Tác động Trước vs Sau sốc</h3>
            <button type="button" class="fi-btn fi-btn-sm" data-act="pin-stress">${pinnedA ? "Đã ghim A" : "Ghim Kịch bản A"}</button>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div style="padding:9px;border-radius:6px;background:var(--surface-muted);">
              <div style="font-size:10.5px;color:var(--ink-subtle);">Cơ sở hiện tại</div>
              <div class="num" style="font-size:17px;font-weight:700;">${fmtNum(c.pd)}% · ${c.tier}</div>
              <div class="num" style="font-size:11px;color:var(--ink-muted);">ICR ${fmtNum(c.icr)}×</div>
            </div>
            <div style="padding:9px;border-radius:6px;background:var(--risk-high-soft);">
              <div style="font-size:10.5px;color:var(--risk-high);">Sau kịch bản sốc</div>
              <div class="num tone-high" style="font-size:17px;font-weight:700;">${fmtNum(shockedPd)}% · ${newTier}</div>
              <div class="num tone-high" style="font-size:11px;">ICR ${fmtNum(shockedIcr)}×</div>
            </div>
          </div>
          ${
            pinnedA
              ? `<div style="margin-top:8px;padding:8px;border-radius:6px;background:var(--accent-soft);font-size:11.5px;display:flex;justify-content:space-between;"><span><strong>Kịch bản A đã ghim:</strong> +${pinnedA.rate}bps / ${pinnedA.rev}%</span><strong class="num">${fmtNum(pinnedA.pd)}%</strong></div>`
              : ""
          }
        </div>
      </div>
      ${renderTabBar("more")}
    `;
  }

  function renderS21(state) {
    const sampleIdx = state.privateIdx || 0;
    const s = D.PRIVATE_SAMPLES[sampleIdx];
    return `
      ${renderDetailTopBar("Chấm điểm DN Tư nhân", "S26")}
      <div class="fi-scroll">
        <div class="fi-seg">
          <button type="button" class="fi-seg-btn ${sampleIdx === 0 ? "is-active" : ""}" data-act="private-sample" data-idx="0">Mẫu SME 1 (R2)</button>
          <button type="button" class="fi-seg-btn ${sampleIdx === 1 ? "is-active" : ""}" data-act="private-sample" data-idx="1">Mẫu SME 2 (R4)</button>
        </div>

        <div class="fi-card" style="display:flex;align-items:center;justify-content:space-between;gap:8px;border-style:dashed;">
          <div>
            <div style="font-size:12.5px;font-weight:700;">Tải lên BCTC Excel / CSV</div>
            <div style="font-size:11px;color:var(--ink-muted);">Xử lý riêng tư · Không chia sẻ công khai</div>
          </div>
          <button type="button" class="fi-btn fi-btn-sm fi-btn-primary" data-act="toast" data-msg="Đã mở bộ chọn file BCTC (.xlsx / .csv)">Chọn file</button>
        </div>

        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">Cổng Kiểm định Dữ liệu QG1</h3>
            <span class="fi-badge fi-badge-low">4/4 Đạt</span>
          </div>
          <div style="font-size:11.5px;color:var(--ink-muted);display:flex;flex-direction:column;gap:4px;">
            <div><strong class="tone-low">✓</strong> Cân đối CĐKT: TS (${s.assets} tỷ) = Nợ (${s.liabilities}) + VCSH (${s.equity})</div>
            <div><strong class="tone-low">✓</strong> VCSH dương · Không vi phạm mẫu số = 0</div>
            <div><strong class="tone-low">✓</strong> Chuẩn hạch toán: ${s.taxonomy}</div>
          </div>
        </div>

        <div class="fi-card">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;">
            <div>
              <div style="font-size:13px;font-weight:700;">${s.name}</div>
              <div class="num" style="font-size:11px;color:var(--ink-subtle);">MST ${s.taxCode} · ${s.sector}</div>
            </div>
            <span class="${badgeClass(s.tone)}">${s.tier}</span>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:9px;">
            <div style="padding:8px;border-radius:6px;background:var(--surface-muted);"><div style="font-size:10.5px;color:var(--ink-subtle);">Altman Z″</div><strong class="num" style="font-size:16px;">${fmtNum(s.altmanZ, 2)}</strong></div>
            <div style="padding:8px;border-radius:6px;background:var(--surface-muted);"><div style="font-size:10.5px;color:var(--ink-subtle);">Khả năng trả lãi ICR</div><strong class="num" style="font-size:16px;">${fmtNum(s.icr, 2)}×</strong></div>
          </div>
          <div style="margin-top:8px;display:flex;flex-direction:column;gap:4px;">
            ${s.redFlags.map((rf) => `<div style="font-size:11.5px;color:var(--risk-high);font-weight:500;">• ${rf}</div>`).join("")}
          </div>
        </div>
      </div>
      ${renderTabBar("more")}
    `;
  }

  function renderS22(state) {
    const sub = state.methodTab || "model";
    return `
      ${renderDetailTopBar("Dữ liệu & Phương pháp", "S26")}
      <div class="fi-scroll">
        <div class="fi-seg">
          <button type="button" class="fi-seg-btn ${sub === "dict" ? "is-active" : ""}" data-act="method-tab" data-tab="dict">Từ điển</button>
          <button type="button" class="fi-seg-btn ${sub === "model" ? "is-active" : ""}" data-act="method-tab" data-tab="model">Model Card</button>
          <button type="button" class="fi-seg-btn ${sub === "tt99" ? "is-active" : ""}" data-act="method-tab" data-tab="tt99">Cổng TT99</button>
        </div>
        ${
          sub === "dict"
            ? D.RATIO_DICTIONARY.map(
                (r) => `
              <div class="fi-card" style="padding:11px;">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <strong style="font-size:12.5px;">${r.name}</strong>
                  <span class="fi-badge fi-badge-accent">${r.code}</span>
                </div>
                <div class="num" style="font-size:11px;padding:6px 8px;border-radius:5px;background:var(--surface-muted);margin:6px 0;">${r.formula}</div>
                <div style="font-size:11px;color:var(--ink-muted);">Ngưỡng: ${r.threshold} · ${r.ref}</div>
              </div>
            `
              ).join("")
            : sub === "tt99"
            ? `
              <div class="fi-card">
                <h3 class="fi-card-title" style="margin-bottom:6px;">Cầu nối chuyển đổi TT200/2014 → TT99/2025</h3>
                <p style="margin:0 0 8px 0;font-size:12px;color:var(--ink-muted);">Ánh xạ chuẩn hóa chuỗi dữ liệu liên kỳ tránh sai lệch tỷ số khi doanh nghiệp áp dụng Thông tư 99/2025/TT-BTC từ 01/01/2026.</p>
                <div class="fi-list-row"><span>TK 1388 → Đầu tư hợp tác KD</span><span class="fi-badge fi-badge-mid">Đã ánh xạ</span></div>
                <div class="fi-list-row"><span>TK 217 → BĐS Đầu tư (Fair/Cost)</span><span class="fi-badge fi-badge-low">Tự động</span></div>
                <div class="fi-list-row"><span>Khoản mục tự bổ sung DN</span><span class="fi-badge fi-badge-accent">Hàng đợi QA</span></div>
              </div>
            `
            : `
              <div class="fi-table-wrap">
                <table class="fi-table">
                  <thead><tr><th>Mô hình</th><th>ROC-AUC</th><th>PR-AUC</th><th>Brier</th></tr></thead>
                  <tbody>
                    ${D.MODEL_BENCHMARKS.map(
                      (b) => `
                      <tr>
                        <td style="font-weight:${b.role === "Production" ? "700" : "500"};">${b.model}</td>
                        <td>${b.rocAuc}</td>
                        <td>${b.prAuc}</td>
                        <td>${b.brier}</td>
                      </tr>
                    `
                    ).join("")}
                  </tbody>
                </table>
              </div>
              <div class="fi-card" style="font-size:12px;color:var(--ink-muted);">
                <strong style="color:var(--ink);display:block;margin-bottom:4px;">Cam kết Point-in-Time (Không rò rỉ tương lai)</strong>
                Toàn bộ đặc trưng huấn luyện khóa theo đúng ngày công bố BCTC gốc (filing_date), kiểm định Out-of-Time trên chuỗi 2018–2026.
              </div>
            `
        }
      </div>
      ${renderTabBar("more")}
    `;
  }

  function renderS23() {
    return `
      ${renderDetailTopBar("Developers Open API", "S26")}
      <div class="fi-scroll">
        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">API Keys đang hoạt động</h3>
            <button type="button" class="fi-btn fi-btn-sm fi-btn-primary" data-act="toast" data-msg="Đã tạo API Key mới (hiển thị 1 lần)">+ Tạo khóa</button>
          </div>
          <div class="fi-list-row">
            <div>
              <div style="font-size:12px;font-weight:700;">Production Quant Desk</div>
              <div class="num" style="font-size:11px;color:var(--ink-subtle);">fi_live_9a4e••••••81f2</div>
            </div>
            <button type="button" class="fi-btn fi-btn-sm" style="color:var(--risk-high);border-color:var(--risk-high);" data-act="nav" data-screen="E06">Thu hồi</button>
          </div>
          <div class="fi-list-row">
            <div>
              <div style="font-size:12px;font-weight:700;">Staging Webhook Runner</div>
              <div class="num" style="font-size:11px;color:var(--ink-subtle);">fi_test_3c18••••••04d9</div>
            </div>
            <button type="button" class="fi-btn fi-btn-sm" data-act="toast" data-msg="Đã sao chép tiền tố khóa">Chép</button>
          </div>
        </div>

        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">Hạn mức API tháng 12/2026</h3>
            <span class="num" style="font-size:12px;font-weight:700;">18.420 / 50.000</span>
          </div>
          <div style="height:8px;border-radius:4px;background:var(--surface-muted);overflow:hidden;">
            <div style="width:36.8%;height:100%;background:var(--primary);"></div>
          </div>
          <div style="font-size:11px;color:var(--ink-subtle);margin-top:5px;">Tỷ lệ thành công 99,94% · P95 latency 84ms</div>
        </div>

        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">Mẫu gọi nhanh (cURL)</h3>
            <button type="button" class="fi-btn fi-btn-sm" data-act="toast" data-msg="Đã sao chép lệnh cURL">Sao chép</button>
          </div>
          <pre class="dev-code" style="font-size:10.5px;">curl -H "X-API-Key: fi_live_..." \
  "https://api.finintel.vn/v1/companies/DGC/score?period=2026Q3"</pre>
        </div>
      </div>
      ${renderTabBar("more")}
    `;
  }

  function renderS24(state) {
    return `
      ${renderDetailTopBar("Tài khoản, Phiên & PDPL", "S26")}
      <div class="fi-scroll">
        <div class="fi-card" style="display:flex;justify-content:space-between;align-items:center;">
          <div>
            <div style="font-size:14px;font-weight:700;">Nguyễn Minh Tuấn</div>
            <div style="font-size:11.5px;color:var(--ink-muted);">minhtuan@finintel.vn</div>
          </div>
          <span class="fi-badge fi-badge-accent">${state.role === "INTERNAL_OPS" ? "INTERNAL_OPS" : "RESEARCHER"}</span>
        </div>

        <div class="fi-card">
          <h3 class="fi-card-title" style="margin-bottom:8px;">Phiên đăng nhập đang mở</h3>
          <div class="fi-list-row">
            <div><div style="font-size:12px;font-weight:600;">iPhone 16 Pro · Ứng dụng hiện tại</div><div style="font-size:10.5px;color:var(--ink-subtle);">TP.HCM · Đang hoạt động</div></div>
            <span class="fi-badge fi-badge-low">Hiện tại</span>
          </div>
          <div class="fi-list-row">
            <div><div style="font-size:12px;font-weight:600;">Chrome Desktop · FinIntel Web</div><div style="font-size:10.5px;color:var(--ink-subtle);">TP.HCM · 2 phút trước</div></div>
            <button type="button" class="fi-btn fi-btn-sm" data-act="toast" data-msg="Đã đăng xuất phiên Chrome Desktop">Đăng xuất</button>
          </div>
        </div>

        <div class="fi-card" style="display:flex;flex-direction:column;gap:8px;">
          <h3 class="fi-card-title">Quyền Dữ liệu Cá nhân (PDPL 91/2025)</h3>
          <div style="font-size:11.5px;color:var(--ink-muted);">Đồng ý xử lý dữ liệu đã cấp ngày 14/01/2026 · Có thể tải toàn bộ hồ sơ cá nhân hoặc yêu cầu xóa vĩnh viễn.</div>
          <button type="button" class="fi-btn" data-act="toast" data-msg="Đang tạo gói dữ liệu cá nhân định dạng JSON...">Xuất dữ liệu cá nhân (JSON)</button>
          <button type="button" class="fi-btn" style="color:var(--risk-high);border-color:var(--risk-high);" data-act="nav" data-screen="E06">Xóa tài khoản vĩnh viễn</button>
        </div>
      </div>
      ${renderTabBar("more")}
    `;
  }

  function renderS25(state) {
    if (state.role === "ANALYST") {
      return `
        ${renderDetailTopBar("Hàng đợi Ops QA", "S26")}
        <div class="fi-scroll" style="justify-content:center;">
          <div class="fi-card" style="text-align:center;padding:20px;display:flex;flex-direction:column;align-items:center;gap:8px;">
            <span style="width:32px;height:32px;color:var(--risk-mid);display:inline-flex;">${ICONS.lock}</span>
            <div style="font-size:14px;font-weight:700;">Yêu cầu quyền INTERNAL_OPS</div>
            <div style="font-size:12px;color:var(--ink-muted);">Tài khoản hiện tại có vai trò ANALYST. Phân hệ Hàng đợi QA BCTC chỉ dành cho đội vận hành dữ liệu nội bộ.</div>
            <button type="button" class="fi-btn fi-btn-primary" data-act="nav" data-screen="S05">Quay lại Tổng quan</button>
          </div>
        </div>
        ${renderTabBar("more")}
      `;
    }
    return `
      ${renderDetailTopBar("Ops QA Queue", "S26", `<span class="fi-badge fi-badge-accent">INTERNAL_OPS</span>`)}
      <div class="fi-scroll">
        <div class="fi-pill-scroll">
          <span class="fi-pill is-active">Tất cả (3)</span>
          <span class="fi-pill">OPEN (1)</span>
          <span class="fi-pill">IN_REVIEW (1)</span>
          <span class="fi-pill">RESOLVED (1)</span>
        </div>
        ${D.OPS_TICKETS.map((t) => {
          const tone = t.status === "OPEN" ? "high" : t.status === "IN_REVIEW" ? "mid" : "low";
          return `
            <div class="fi-card" style="padding:11px;display:flex;flex-direction:column;gap:6px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span class="num" style="font-weight:700;font-size:12.5px;">${t.id} · ${t.ticker}</span>
                <span class="${badgeClass(tone)}">${t.status}</span>
              </div>
              <div class="num" style="font-size:11px;color:var(--accent-ink);font-weight:600;">${t.rule}</div>
              <div style="font-size:11.5px;color:var(--ink-muted);">${t.detail}</div>
              ${
                t.status !== "RESOLVED"
                  ? `<div style="display:flex;gap:6px;margin-top:2px;">
                      <button type="button" class="fi-btn fi-btn-sm fi-btn-primary" style="flex:1;" data-act="toast" data-msg="Đã duyệt ticket ${t.id} (Hoàn tác trong 5s)">Duyệt ánh xạ</button>
                      <button type="button" class="fi-btn fi-btn-sm" style="flex:1;" data-act="toast" data-msg="Đã yêu cầu kiểm tra lại ${t.id}">Kiểm lại</button>
                    </div>`
                  : ""
              }
            </div>
          `;
        }).join("")}
      </div>
      ${renderTabBar("more")}
    `;
  }

  function renderS26(state) {
    const groups = [
      {
        title: "Phân tích chuyên sâu",
        items: [
          { s: "S19", ico: ICONS.compare, t: "So sánh 2–5 Doanh nghiệp", sub: "Ngũ giác chồng đa giác & Ma trận ghim cột" },
          { s: "S20", ico: ICONS.activity, t: "Kịch bản Sốc Stress-Test", sub: "Mô phỏng lãi suất, doanh thu & Ghim A vs B" },
          { s: "S21", ico: ICONS.upload, t: "Chấm điểm DN Tư nhân", sub: "Tải BCTC Excel, kiểm định QG1 & chấm điểm tức thì" },
        ],
      },
      {
        title: "Minh bạch & Cảnh báo",
        items: [
          { s: "S17", ico: ICONS.bell, t: "Cảnh báo, Kênh & Webhook", sub: "Hộp thư triage, Telegram, Email, Merton DTD", badge: "3 mới" },
          { s: "S22", ico: ICONS.book, t: "Dữ liệu & Phương pháp", sub: "Từ điển chỉ số, Model Card & Cổng TT99/2025" },
        ],
      },
      {
        title: "Hệ thống & Quản trị",
        items: [
          { s: "S23", ico: ICONS.key, t: "Developers Open API", sub: "Quản lý API Keys, hạn mức & cURL/Python" },
          { s: "S24", ico: ICONS.user, t: "Tài khoản, Phiên & PDPL", sub: "Quota, phiên thiết bị & Luật PDPL 91/2025" },
          { s: "S25", ico: ICONS.shieldCheck, t: "Ops QA Queue & Vòng đời", sub: "Hàng đợi soát lỗi BCTC (INTERNAL_OPS)", badge: "2 mở" },
        ],
      },
    ];
    return `
      ${renderRootTopBar(state)}
      <div class="fi-scroll">
        <div class="fi-card" style="display:flex;justify-content:space-between;align-items:center;">
          <div>
            <div style="font-size:13.5px;font-weight:700;">Nguyễn Minh Tuấn</div>
            <div style="font-size:11px;color:var(--ink-muted);">Gói Researcher · 18/50 Tear-Sheet tháng này</div>
          </div>
          <button type="button" class="fi-btn fi-btn-sm" data-act="toggle-theme">${state.theme === "dark" ? "Chế độ Sáng" : "Chế độ Tối"}</button>
        </div>
        ${groups
          .map(
            (g) => `
          <div class="fi-card" style="padding:10px 12px;">
            <h3 class="fi-card-title" style="margin-bottom:4px;">${g.title}</h3>
            ${g.items
              .map(
                (it) => `
              <button type="button" class="fi-list-row" style="width:100%;border:0;background:transparent;text-align:left;border-bottom:1px solid var(--border-color);padding:10px 0;" data-act="nav" data-screen="${it.s}">
                <div style="display:flex;align-items:center;gap:10px;min-width:0;">
                  <span style="width:20px;height:20px;color:var(--accent-ink);display:inline-flex;">${it.ico}</span>
                  <div style="min-width:0;">
                    <div style="font-size:12.5px;font-weight:600;color:var(--ink);">${it.t}</div>
                    <div style="font-size:11px;color:var(--ink-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:230px;">${it.sub}</div>
                  </div>
                </div>
                <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
                  ${it.badge ? `<span class="fi-badge fi-badge-accent">${it.badge}</span>` : ""}
                  <span style="width:15px;height:15px;color:var(--ink-subtle);display:inline-flex;">${ICONS.chevronRight}</span>
                </div>
              </button>
            `
              )
              .join("")}
          </div>
        `
          )
          .join("")}
        <button type="button" class="fi-btn" data-act="nav" data-screen="S02">Xem luồng Đăng nhập / Xác thực</button>
      </div>
      ${renderTabBar("more")}
    `;
  }

  /* ========================================================================
     GLOBAL OVERLAYS (O01 Context Sheet, O02 Command Search)
     ======================================================================== */

  function renderO01(state) {
    const f = D.MARKET_SUMMARY.freshness;
    return `
      ${renderS05(state)}
      <div class="fi-scrim">
        <div class="fi-sheet">
          <div class="fi-sheet-handle"></div>
          <div class="fi-sheet-head">
            <strong style="font-size:14px;">Bối cảnh Toàn cục &amp; Độ tươi Dữ liệu</strong>
            <button type="button" class="fi-icon-btn" style="width:32px;height:32px;" data-act="close-sheet" aria-label="Đóng">${ICONS.close}</button>
          </div>
          <div class="fi-sheet-body">
            <div>
              <div class="fi-label" style="margin-bottom:6px;">Phạm vi Báo cáo Tài chính</div>
              <div class="fi-seg">
                <button type="button" class="fi-seg-btn ${state.scope !== "parent" ? "is-active" : ""}" data-act="set-scope" data-scope="consolidated">Hợp nhất (HN)</button>
                <button type="button" class="fi-seg-btn ${state.scope === "parent" ? "is-active" : ""}" data-act="set-scope" data-scope="parent">Công ty mẹ (CTM)</button>
              </div>
            </div>
            <div>
              <div class="fi-label" style="margin-bottom:6px;">Kỳ báo cáo phân tích</div>
              <div style="display:grid;grid-template-columns:repeat(2,1fr);gap:6px;">
                ${D.MARKET_SUMMARY.periods.map(
                  (p) => `
                  <button type="button" class="fi-btn fi-btn-sm ${state.period === p ? "fi-btn-primary" : ""}" data-act="set-period" data-period="${p}">${p}</button>
                `
                ).join("")}
              </div>
            </div>
            <div class="fi-card" style="padding:10px;">
              <div class="fi-card-title" style="margin-bottom:6px;">Độ tươi Dữ liệu 3 Tầng (Point-in-Time)</div>
              <div class="fi-list-row" style="padding:6px 0;"><span>BCTC chuẩn hóa (TT99/2025)</span><span class="fi-badge fi-badge-low num">${f.bctc}</span></div>
              <div class="fi-list-row" style="padding:6px 0;"><span>Giá EOD &amp; Merton DTD</span><span class="fi-badge fi-badge-low num">${f.eod}</span></div>
              <div class="fi-list-row" style="padding:6px 0;"><span>Sự kiện kiểm toán &amp; pháp lý</span><span class="fi-badge fi-badge-accent num">${f.regulatory}</span></div>
            </div>
          </div>
          <div class="fi-sheet-foot">
            <button type="button" class="fi-btn fi-btn-primary" style="width:100%;" data-act="close-sheet">Áp dụng toàn hệ thống</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderO02(state) {
    const q = (state.searchQuery || "").trim().toLowerCase();
    const matches = D.COMPANIES.filter(
      (c) => !q || c.ticker.toLowerCase().includes(q) || c.name.toLowerCase().includes(q) || c.sector.toLowerCase().includes(q)
    );
    return `
      ${renderS05(state)}
      <div class="fi-scrim">
        <div class="fi-sheet" style="max-height:92%;">
          <div class="fi-sheet-handle"></div>
          <div class="fi-sheet-head" style="gap:6px;">
            <input class="fi-input" style="height:36px;" placeholder="Gõ mã DN (DGC, FPT...) hoặc phân hệ..." value="${state.searchQuery || ""}" data-input="searchQuery" />
            <button type="button" class="fi-btn fi-btn-sm" data-act="close-sheet">Đóng</button>
          </div>
          <div class="fi-sheet-body">
            <div>
              <div style="font-size:11.5px;font-weight:700;color:var(--ink-muted);margin-bottom:6px;">Lối tắt 11 Phân hệ FinIntel</div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;">
                <button type="button" class="fi-pill" data-act="nav" data-screen="S20">Stress-Test</button>
                <button type="button" class="fi-pill" data-act="nav" data-screen="S19">So sánh DN</button>
                <button type="button" class="fi-pill" data-act="nav" data-screen="S21">DN Tư nhân</button>
                <button type="button" class="fi-pill" data-act="nav" data-screen="S22">Phương pháp</button>
                <button type="button" class="fi-pill" data-act="nav" data-screen="S23">API Keys</button>
              </div>
            </div>
            <div>
              <div style="font-size:11.5px;font-weight:700;color:var(--ink-muted);margin-bottom:6px;">Kết quả Doanh nghiệp (${matches.length})</div>
              <div class="fi-card" style="padding:4px 10px;">
                ${matches
                  .map(
                    (c) => `
                  <button type="button" class="fi-list-row" style="width:100%;border:0;background:transparent;text-align:left;border-bottom:1px solid var(--border-color);" data-act="open-company" data-ticker="${c.ticker}" data-screen="S08">
                    <div>
                      <div style="display:flex;align-items:center;gap:6px;"><strong class="num">${c.ticker}</strong><span style="font-size:11px;color:var(--ink-subtle);">${c.exchange}</span></div>
                      <div style="font-size:11.5px;color:var(--ink-muted);">${c.name}</div>
                    </div>
                    <span class="${badgeClass(c.tone)}">${c.tier} · ${fmtNum(c.pd)}%</span>
                  </button>
                `
                  )
                  .join("")}
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  /* ========================================================================
     GROUP F: SYSTEM & EDGE STATES (E01–E06)
     ======================================================================== */

  function renderE01(state) {
    return `
      ${renderRootTopBar(state)}
      <div class="fi-scroll" aria-busy="true">
        <div class="fi-skel" style="height:48px;border-radius:8px;"></div>
        <div class="fi-kpi-grid">
          <div class="fi-card" style="display:flex;flex-direction:column;gap:8px;"><div class="fi-skel" style="height:11px;width:65%;"></div><div class="fi-skel" style="height:22px;width:50%;"></div><div class="fi-skel" style="height:10px;width:78%;"></div></div>
          <div class="fi-card" style="display:flex;flex-direction:column;gap:8px;"><div class="fi-skel" style="height:11px;width:65%;"></div><div class="fi-skel" style="height:22px;width:50%;"></div><div class="fi-skel" style="height:10px;width:78%;"></div></div>
          <div class="fi-card" style="display:flex;flex-direction:column;gap:8px;"><div class="fi-skel" style="height:11px;width:65%;"></div><div class="fi-skel" style="height:22px;width:50%;"></div><div class="fi-skel" style="height:10px;width:78%;"></div></div>
          <div class="fi-card" style="display:flex;flex-direction:column;gap:8px;"><div class="fi-skel" style="height:11px;width:65%;"></div><div class="fi-skel" style="height:22px;width:50%;"></div><div class="fi-skel" style="height:10px;width:78%;"></div></div>
        </div>
        <div class="fi-card" style="display:flex;flex-direction:column;gap:10px;">
          <div class="fi-skel" style="height:14px;width:55%;"></div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
            <div class="fi-skel" style="height:54px;border-radius:6px;"></div>
            <div class="fi-skel" style="height:54px;border-radius:6px;"></div>
            <div class="fi-skel" style="height:54px;border-radius:6px;"></div>
            <div class="fi-skel" style="height:54px;border-radius:6px;"></div>
          </div>
        </div>
        <div class="fi-card" style="display:flex;flex-direction:column;gap:10px;">
          <div class="fi-skel" style="height:14px;width:48%;"></div>
          <div class="fi-skel" style="height:40px;border-radius:6px;"></div>
          <div class="fi-skel" style="height:40px;border-radius:6px;"></div>
        </div>
      </div>
      ${renderTabBar("overview")}
    `;
  }

  function renderE02(state) {
    return `
      ${renderRootTopBar(state)}
      <div class="fi-scroll" style="justify-content:center;">
        <div class="fi-card" style="padding:24px 18px;text-align:center;display:flex;flex-direction:column;align-items:center;gap:10px;">
          <div style="width:48px;height:48px;border-radius:9999px;background:var(--surface-muted);display:grid;place-items:center;color:var(--ink-muted);">
            <span style="width:24px;height:24px;display:inline-flex;">${ICONS.filter}</span>
          </div>
          <div style="font-size:15px;font-weight:700;">Không tìm thấy doanh nghiệp phù hợp</div>
          <div style="font-size:12.5px;color:var(--ink-muted);">Không có mã nào trong 685 doanh nghiệp đáp ứng đồng thời 5 tiêu chí lọc hiện tại (Nhóm R5 + ROE &gt; 25%).</div>
          <button type="button" class="fi-btn fi-btn-primary" data-act="nav" data-screen="S06">Xóa toàn bộ bộ lọc</button>
        </div>
      </div>
      ${renderTabBar("screener")}
    `;
  }

  function renderE03(state) {
    return `
      ${renderRootTopBar(state)}
      <div class="fi-scroll" style="justify-content:center;">
        <div class="fi-card" style="padding:24px 18px;text-align:center;display:flex;flex-direction:column;align-items:center;gap:10px;" role="alert">
          <div style="width:48px;height:48px;border-radius:9999px;background:var(--risk-high-soft);display:grid;place-items:center;color:var(--risk-high);">
            <span style="width:24px;height:24px;display:inline-flex;">${ICONS.shieldAlert}</span>
          </div>
          <div style="font-size:15px;font-weight:700;">Không thể tải dữ liệu phân tích</div>
          <div style="font-size:12.5px;color:var(--ink-muted);">Máy chủ phân tích phản hồi chậm quá thời gian chờ (HTTP 503). Dữ liệu danh mục của bạn không bị ảnh hưởng.</div>
          <div class="num" style="font-size:11px;padding:5px 9px;border-radius:4px;background:var(--surface-muted);color:var(--ink-subtle);">Trace ID: req_9a41f02e8b</div>
          <div style="display:flex;gap:8px;width:100%;">
            <button type="button" class="fi-btn fi-btn-primary" style="flex:1;" data-act="nav" data-screen="S05">Thử lại</button>
            <button type="button" class="fi-btn" style="flex:1;" data-act="toast" data-msg="Đã sao chép Trace ID: req_9a41f02e8b">Chép Trace ID</button>
          </div>
        </div>
      </div>
      ${renderTabBar("overview")}
    `;
  }

  function renderE04(state) {
    return renderS05({ ...state, offline: true });
  }

  function renderE05(state) {
    return `
      ${renderDetailTopBar("Rào chắn Tài chính & Phân quyền", "S26")}
      <div class="fi-scroll">
        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">1. Rào chắn Pha trộn Chuẩn TT200 / TT99</h3>
            <span class="fi-badge fi-badge-mid">TT99 Bridge</span>
          </div>
          <div style="padding:9px 10px;border-radius:6px;background:var(--risk-mid-soft);color:var(--risk-mid);font-size:12px;">
            Chuỗi phân tích đi qua mốc 01/01/2026 (TT200/2014 → TT99/2025). Hệ thống đã tự động bật ánh xạ Pro-Forma cho khoản mục Tồn kho và BCC.
          </div>
        </div>
        <div class="fi-card">
          <div class="fi-card-head">
            <h3 class="fi-card-title">2. Chặn ROE Giả dương khi VCSH Âm</h3>
            <span class="fi-badge fi-badge-high">NEGATIVE_EQUITY</span>
          </div>
          <div class="fi-list-row">
            <span>HVN · Vốn chủ sở hữu Q3/2026</span>
            <strong class="num tone-high">−11.420 tỷ</strong>
          </div>
          <div class="fi-list-row">
            <span>ROE (chặn chia 2 số âm)</span>
            <span class="fi-badge fi-badge-high">N/A · VCSH âm</span>
          </div>
        </div>
        <div class="fi-card" style="text-align:center;display:flex;flex-direction:column;align-items:center;gap:6px;">
          <span style="width:24px;height:24px;color:var(--ink-muted);display:inline-flex;">${ICONS.lock}</span>
          <div style="font-size:13px;font-weight:700;">3. Cổng Phân quyền INTERNAL_OPS (403)</div>
          <div style="font-size:11.5px;color:var(--ink-muted);">Ẩn hành động ghi vận hành với vai trò Analyst / Researcher và hiển thị hướng dẫn quay về Tổng quan.</div>
        </div>
      </div>
      ${renderTabBar("more")}
    `;
  }

  function renderE06(state) {
    return `
      ${renderS24(state)}
      <div class="fi-modal-wrap">
        <div class="fi-modal" role="dialog" aria-modal="true" aria-label="Xác nhận xóa tài khoản PDPL">
          <div style="display:flex;align-items:center;gap:8px;color:var(--risk-high);">
            <span style="width:22px;height:22px;display:inline-flex;">${ICONS.shieldAlert}</span>
            <strong style="font-size:14.5px;">Xác nhận xóa vĩnh viễn tài khoản</strong>
          </div>
          <div style="font-size:12px;color:var(--ink-muted);line-height:1.5;">
            Theo quyền xóa dữ liệu của <strong>Luật PDPL 91/2025/QH15</strong>, toàn bộ danh mục theo dõi, ghi chú phân tích và API Keys sẽ bị xóa vĩnh viễn và không thể khôi phục.
          </div>
          <div class="fi-field">
            <label class="fi-label">Nhập <span class="num">XOA TAI KHOAN</span> để mở khóa</label>
            <input class="fi-input num" value="XOA TAI KHOAN" />
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:4px;">
            <button type="button" class="fi-btn" data-act="nav" data-screen="S24">Hủy bỏ</button>
            <button type="button" class="fi-btn fi-btn-danger" data-act="toast-nav" data-screen="S02" data-msg="Yêu cầu xóa dữ liệu PDPL đã được ghi nhận">Xóa vĩnh viễn</button>
          </div>
        </div>
      </div>
      <div class="fi-toast" style="bottom:18px;">
        <span>Đã thu hồi API Key · fi_live_9a4e...</span>
        <button type="button" style="border:0;background:none;color:#93c5fd;font-weight:700;" data-act="nav" data-screen="S23">Hoàn tác</button>
      </div>
    `;
  }

  function renderScreen(screenId, state) {
    const map = {
      S01: renderS01,
      S02: renderS02,
      S03: renderS03,
      S04: renderS04,
      S05: renderS05,
      S06: renderS06,
      S07: renderS07,
      S08: renderS08,
      S09: renderS09,
      S10: renderS10,
      S11: renderS11,
      S12: renderS12,
      S13: renderS13,
      S14: renderS14,
      S15: renderS15,
      S16: renderS16,
      S17: renderS17,
      S18: renderS18,
      S19: renderS19,
      S20: renderS20,
      S21: renderS21,
      S22: renderS22,
      S23: renderS23,
      S24: renderS24,
      S25: renderS25,
      S26: renderS26,
      O01: renderO01,
      O02: renderO02,
      E01: renderE01,
      E02: renderE02,
      E03: renderE03,
      E04: renderE04,
      E05: renderE05,
      E06: renderE06,
    };

    // State simulator override for live Prototype mode
    let effectiveId = screenId;
    if (state.simState === "skeleton") effectiveId = "E01";
    else if (state.simState === "empty") effectiveId = "E02";
    else if (state.simState === "error") effectiveId = "E03";

    const fn = map[effectiveId] || renderS05;
    const isDark = state.theme === "dark";
    const redlines = state.redlines ? "show-redlines" : "";
    const toastHtml = state.phoneToast
      ? `<div class="fi-toast" role="status" aria-live="polite"><span>${state.phoneToast}</span><button type="button" style="border:0;background:none;color:#93c5fd;font-weight:700;" data-act="clear-toast">Đóng</button></div>`
      : "";

    return `
      <div class="fi-app ${isDark ? "dark" : ""} ${redlines}" data-theme="${isDark ? "dark" : "light"}">
        ${renderStatusBar(state.platform || "ios")}
        ${fn(state)}
        ${toastHtml}
      </div>
    `;
  }

  return { renderScreen };
})();
