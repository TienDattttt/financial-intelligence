# FinIntel Continuity Mobile — Developer Handoff Specification (v1.0)

> Self-contained repo copy of the Figma-grade handoff specification.
> **Figma Design File (Live Editable):** https://www.figma.com/design/hjnIDpDzodAee0CYysXvF0
> - Page 1 (`01 · Design System — Cover · Tokens · Components`): https://www.figma.com/design/hjnIDpDzodAee0CYysXvF0?node-id=0-1
> - Page 2 (`02 · Auth, Core & Company 6 Tabs + Dark Parity`): https://www.figma.com/design/hjnIDpDzodAee0CYysXvF0?node-id=4-2
> - Page 3 (`03 · Pro Tools, Edge States & Motion/Dev Spec`): https://www.figma.com/design/hjnIDpDzodAee0CYysXvF0?node-id=4-3
>
> Paired with: `DESIGN.md`, `tokens/tokens.json`, `tokens/tokens.css`, `MOBILE_UI_RESEARCH_REPORT.md`, and interactive Figma Handoff Studio (`index.html`).

---

## 1. Information Architecture & 100% Web Parity Map

FinIntel Continuity Mobile preserves 100% of FinIntel Web's 11 modules + 6 Company Dossier tabs + Auth flows + Tear-Sheet + Source Lineage Drawer + 6 System/Edge states across **34 documented screens & overlays (`S01–S26`, `O01–O02`, `E01–E06`)**:

| Group | IDs | Screens & Web Route Parity |
| --- | --- | --- |
| **A. Auth & Entry** | `S01`–`S04` | Guest-First Entry (`S05`) + Biometric Unlock Gate (`S01`, signed-in users) · Login (`/auth/login`, auto-migrates local Watchlist) · Register + 2-Purpose PDPL Consent (`/auth/register`) · Reset-Token Paste & Universal Link Auto-Fill (`/auth/reset-password`) |
| **B. 5 Core Tabs & Global Sheets** | `S05`–`S07`, `S16`, `S26`, `O01`–`O02` | Overview (`/`) · Paginated Screener 3 Views (`/screener`) · Multi-Filter Sheet · Local Guest / Cloud Watchlist & Notes (`/watchlist`) · Institutional Directory (`/more`) · Global Context Sheet · Server-Search Command `⌘K` |
| **C. Company Dossier (6 Tabs) & Drawers** | `S08`–`S15` | Overview & Bond Wall (`/companies/[ticker]`) · BCTC 3 Statements (`IS/BS/CF` + `%` + metadata `TT99`) · Ratios, Pentagon & DuPont · Earnings Quality (Core, Beneish 8, Piotroski 9, Red Flags) · Model SHAP & Merton DTD · Live Filings (`GET /api/v2/companies/{ticker}/filings`) · 1-Page Tear-Sheet (`/companies/[ticker]/tear-sheet`) · Dual-Source `SourceDrawer` (`GET /api/v1/companies/{ticker}/lineage?ratio_name=...` for 38 catalog ratios + profile/statements/filings provenance) |
| **D. Alerts & Pro Analytics** | `S17`–`S21` | Alerts Inbox (`/alerts`) · Alert Channels, Deferred Push Opt-In, Webhook Test & 5 Live Event Rules + Merton DTD · Compare 2–5 Companies (`/compare`) · Debounced Stress-Test & Pin A vs B (`/stress-test`) · Private SME `.xlsx` Scoring & QG1 (`GET /api/v3/private-credit/template.xlsx`, `RESEARCHER | INTERNAL_OPS` gate, `/private-scoring`) |
| **E. Transparency, API & Admin** | `S22`–`S25` | Data & Methodology 3 Tabs (`/methodology`) · Developers Open API (`RESEARCHER | INTERNAL_OPS` gate, `/developers`) · Account, Quota, Sessions, PDPL Export & `X-Confirm-Password` Delete (`/profile`) · Ops QA Queue (`INTERNAL_OPS`, `/ops/qa`) |
| **F. System & Edge States** | `E01`–`E06` | Skeleton Shimmer · Empty States · Error + Retry · Offline Stale Banner (Public-Only Cache) · Financial/Role Guards (TT99, Negative Equity backend flags, `RESEARCHER`/`INTERNAL_OPS`) · Destructive Confirm & Toast |

---

## 2. Shell Geometry & Responsive Targets

- **Primary Artboard:** `390 × 844pt` (Standard Phone) · **Compact Floor:** `375 × 812pt` (`0px` horizontal overflow mandatory).
- **Sticky Top Bar:** `48px` height + platform status bar (`44pt` iOS / `54pt` Dynamic Island / `28dp` Android). Contains brand mark `FI FinIntel`, global context pill (`HN · Q3/26`), search `⌘K`, and alerts bell with unread badge.
- **Sticky Bottom Tab Bar:** `58px` height + safe area bottom (`34pt` iOS home indicator / `20dp` Android gesture bar). 5 tabs: `Tổng quan` · `Sàng lọc` · `Hồ sơ` · `Theo dõi` · `Thêm`.
- **Touch Targets:** `≥ 44×44pt` (iOS) / `≥ 48×48dp` (Android), `≥ 8px` gap between adjacent controls. Visual compact chips (`32px`) expand touch area via `hitSlop: { top: 6, bottom: 6 }`.

---

## 3. Motion, Haptics & Gesture Rules (Operate Mode)

- **Primary Curve:** `cubic-bezier(0.22, 1, 0.36, 1)` (`--ease-out-expo`), exiting faster with `cubic-bezier(0.4, 0, 1, 1)`.
- **Durations:** Press `120ms` · Routine/Tab `160–180ms` · Sheet Enter `260ms` / Exit `180ms` · Push Enter `280ms` / Exit `220ms` · Value Flash `650ms` · Skeleton Shimmer `1500ms`.
- **GPU-Only Rule:** Animate only `transform` and `opacity` (plus `background-color` for `flash-up/down`).
- **Gesture Conflict Guard:** Keep `20px` left edge free for iOS back-swipe; lock horizontal pan inside pinned financial tables (`S06`, `S09`, `S19`) and sliders (`S20`); allow bottom-sheet drag-to-dismiss only when inner `scrollTop === 0`.
- **Reduced Motion:** Under `prefers-reduced-motion: reduce`, set spatial animations to `0.01ms` and hide shimmer sweeps while keeping color/opacity state feedback intact.

---

## 4. Legal & Quality Non-Negotiables

- **Vietnamese Legal Guardrail (Zero-Match Regex):** Pass FinIntel's automated constraint gate (`scripts/check_constraints.py`) with 0 restricted credit-agency or buy/sell advisory strings across all UI copy, push notifications, tooltips, and docs. Always use `Nhóm cảnh báo rủi ro tài chính định lượng (R1–R5)` and include the Decree 88/2014/ND-CP & Law 56/2024/QH15 disclaimer.
- **PDPL 91/2025/QH15:** Separate consent checkbox at registration (`S03`) aligned to the 2 live `ConsentPurpose` values (`ACCOUNT_CORE`, `ALERT_NOTIFICATIONS`), active session list + remote revoke, full redacted JSON export (`GET /api/v3/auth/me/export`), and two-step destructive confirmation (`X-Confirm-Password` header) for account deletion (`S24` + `E06`), backed by public HTTPS `/privacy` and `/account-deletion` pages.
- **Financial Math Guards (Zero Client Formulas):** Render backend flags exclusively (`roe_total_flag == "NEGATIVE_OR_ZERO_EQUITY"`, `pb_flag`) as `N/A · VCSH âm`; surface `TT99/2025` bridge warning strictly from backend metadata (`periods[].taxonomy_version`, `rows[].comparable_across_taxonomy == false`, `status_flag == "MIXED_TAXONOMY"`).
- **Visual Craft Floor:** Strict Light & Dark token parity from `tokens/tokens.json`, zero eyebrow kickers above headings, zero colored glow shadows on dark surfaces, zero emoji icons (vector SVG only), zero nested cards, `IBM Plex Mono` `tabular-nums` for all numbers.

---

## 5. Interactive Handoff Studio Usage

Serve `mobile-ui-handoff/` over any local static server (e.g. `python -m http.server 8091 --bind 127.0.0.1 --directory mobile-ui-handoff`) to inspect:
1. **Figma Artboards (34 Màn hình & Trạng thái):** All 34 documented mobile screens & overlays (`S01–S26`, `O01–O02`, `E01–E06`) grouped by user flow with Light/Dark toggle, Zoom (`55% / 75% / 100%`), **Redline & Safe-Area Grid Inspector**, and click-to-inspect **Dev Mode Spec Panel** (spacing, tokens, API endpoints, copyable CSS/RN snippets).
2. **Prototype Tương tác:** Live clickable `390×844` / `375×812` FinIntel Continuity app with full Auth flows, 11 Web modules, 6 Company tabs, Tear-Sheet, Source Drawer, plus live **System State Simulator** (`Normal / Skeleton / Empty / Error / Offline / Role Switch`).
3. **Component Library & Tokens:** Live specimen sheet for all 18 components with interactive state switches and click-to-copy design tokens.
4. **Motion & Gesture Lab:** Interactive triggers for Sheet Detent, Push Stack, Press Scale, KPI Flash, Shimmer, Toast, and Pinned Table Gesture-Safe Zone with `1.0× / 0.3× Slow-Mo` and `Reduced Motion` toggle.
5. **User Flows & Dev Checklist:** Interactive flow map, platform iOS/Android comparison, and direct download/copy of `tokens.json` and `tokens.css`.
