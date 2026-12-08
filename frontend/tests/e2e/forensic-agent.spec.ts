import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const FORBIDDEN_TECHNICAL_LEAKS: readonly RegExp[] = [
  /\bREGIME_FALLBACK\b/,
  /\bsnapshot_id\b/,
  /\baudit_quarantine\b/,
  /\bquality_summary\b/,
  /\bBS_TOTAL_EQUITY\b/,
  /\bBS_TOTAL_ASSETS\b/,
  /\bSCREENING_INDICATOR\b/,
  /\bDERIVED_Q4_INPUT\b/,
  /\bBS_IDENTITY_MISMATCH\b/,
  /\bValkey\b/i,
  /look-ahead/i,
  /\bRF_(?:0[1-9]|10)\b/,
  /\.parquet\b/i,
  /\.sqlite\b/i,
  /\bTraceback\b/,
  /[A-Za-z]:\\/,
];

const WCAG_22_AA_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const RUN_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const EVENT_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const ESCALATION_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const STEP_ID = "dddddddd-dddd-dddd-dddd-dddddddddddd";

async function mockOpsForensicRoutes(page: Page) {
  let runStatus: "AWAITING_HUMAN" | "COMPLETED" = "AWAITING_HUMAN";
  let escStatus: "OPEN" | "ACKNOWLEDGED" | "CLOSED" = "OPEN";

  await page.route("**/api/v3/auth/session", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        auth_configured: true,
        user: {
          user_id: "99999999-9999-9999-9999-999999999999",
          email: "ops@finintel.local",
          display_name: "Ops Analyst",
          role: "INTERNAL_OPS",
          consents: [],
          active_sessions_count: 1,
          created_at: "2026-04-01T00:00:00Z",
        },
      }),
    });
  });

  await page.route("**/api/v3/alerts/notifications**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          {
            notification_id: "11111111-1111-1111-1111-111111111111",
            event_id: EVENT_ID,
            ticker: "FPT",
            event_type: "RISK_TIER_UPGRADE",
            severity: "HIGH",
            title_vi: "FPT: Thay đổi nhóm cảnh báo rủi ro định lượng",
            company_url: "/companies/FPT",
            evidence: {},
            is_read: false,
            read_at: null,
            created_at: "2026-04-22T08:00:00Z",
          },
        ],
        total: 1,
        unread_count: 1,
        limit: 50,
        offset: 0,
      }),
    });
  });

  await page.route("**/api/v3/alerts/subscriptions**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        subscription_id: "22222222-2222-2222-2222-222222222222",
        watchlist_id: null,
        event_types: ["RISK_TIER_UPGRADE"],
        in_app_enabled: true,
        email_digest_enabled: false,
        email_frequency: "DAILY_DIGEST",
        telegram_enabled: false,
        telegram_chat_id: null,
        webhook_enabled: false,
        webhook_url: null,
        webhook_secret_configured: false,
        merton_dtd_threshold: 1.5,
        is_active: true,
        has_alert_consent: true,
        updated_at: "2026-04-22T08:00:00Z",
      }),
    });
  });

  await page.route("**/api/v3/workspace/watchlists**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        watchlists: [],
        limits: {
          max_watchlists: 5,
          max_items_per_watchlist: 50,
          max_notes: 100,
          max_saved_screens: 10,
        },
      }),
    });
  });

  await page.route("**/api/v3/ops/qa-queue**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ snapshot_id: "snap_e2e", total: 0, items: [] }),
    });
  });

  await page.route(/\/api\/v4\/agents\/investigations(\?.*)?$/, async (route) => {
    const req = route.request();
    if (req.method() === "POST") {
      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          run_id: RUN_ID,
          ticker: "FPT",
          snapshot_id: "snap_e2e",
          as_of_date: "2026-03-31",
          status: runStatus,
          execution_mode: "LLM_CERTIFIED",
          cached: false,
          trigger_type: "ON_DEMAND",
          created_at: "2026-04-22T08:00:00Z",
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          {
            run_id: RUN_ID,
            ticker: "FPT",
            snapshot_id: "snap_e2e",
            as_of_date: "2026-03-31",
            trigger_type: "ON_DEMAND",
            trigger_event_id: EVENT_ID,
            trigger_event_ids: [EVENT_ID],
            execution_mode: "LLM_CERTIFIED",
            status: runStatus,
            verifier_status: runStatus === "COMPLETED" ? "CERTIFIED" : null,
            compliance_passed: true,
            error_code: null,
            awaiting_human_expires_at: "2026-04-23T08:00:00Z",
            created_at: "2026-04-22T08:00:00Z",
            updated_at: "2026-04-22T08:01:00Z",
            completed_at: runStatus === "COMPLETED" ? "2026-04-22T08:02:00Z" : null,
          },
        ],
        total: 1,
        limit: 5,
        offset: 0,
      }),
    });
  });

  await page.route(`**/api/v4/agents/investigations/${RUN_ID}/resume`, async (route) => {
    runStatus = "COMPLETED";
    await route.fulfill({
      status: 202,
      contentType: "application/json",
      body: JSON.stringify({
        run_id: RUN_ID,
        status: "RESUME_PENDING",
        action: "ADJUST_STRESS",
        idempotent_replay: false,
        updated_at: "2026-04-22T08:01:30Z",
        completed_at: null,
      }),
    });
  });

  await page.route(`**/api/v4/agents/investigations/${RUN_ID}`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        run_id: RUN_ID,
        ticker: "FPT",
        snapshot_id: "snap_e2e",
        as_of_date: "2026-03-31",
        trigger_type: "ON_DEMAND",
        trigger_event_id: EVENT_ID,
        trigger_event_ids: [EVENT_ID],
        include_pdf: true,
        hitl_enabled: true,
        execution_mode: "LLM_CERTIFIED",
        status: runStatus,
        attempt_count: 1,
        max_attempts: 3,
        awaiting_human_expires_at:
          runStatus === "AWAITING_HUMAN" ? "2026-04-23T08:00:00Z" : null,
        interrupt_payload:
          runStatus === "AWAITING_HUMAN"
            ? {
                preliminary_summary_vi:
                  "Tóm tắt sơ bộ đã qua cổng xác minh cho FPT tại kỳ Q1/2026.",
                claims: [],
                abstentions: [],
                proposed_stress_shocks: {
                  scenario_name: "HITL Stress FPT",
                  revenue_shock_pct: -0.15,
                  gross_margin_shock_pp: -0.02,
                  interest_rate_shock_bps: 200,
                  dso_shock_days: 0,
                  dio_shock_days: 0,
                  fx_depreciation_pct: 0,
                },
                proposed_ops_escalation: {
                  category: "TT99_DISTORTION",
                  summary_vi: "Đề xuất rà soát phân loại tiền gửi ngắn hạn kỳ TT99.",
                  evidence_refs: ["T2.current.cash_ratio_gap@2026-03-31"],
                },
                awaiting_human_expires_at: "2026-04-23T08:00:00Z",
                compliance_disclaimer_vi:
                  "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử.",
              }
            : null,
        dossier:
          runStatus === "COMPLETED"
            ? {
                ticker: "FPT",
                snapshot_id: "snap_e2e",
                as_of_date: "2026-03-31",
                execution_mode: "LLM_CERTIFIED",
                verifier_status: "CERTIFIED",
                compliance_passed: true,
                executive_summary_vi:
                  "Hồ sơ điều tra FPT đã được chứng thực hoàn chỉnh sau khi áp dụng kịch bản sốc chuyên viên.",
                tt99_assessment_vi: "Tiền mặt thuần giữ mức ổn định sau đối chiếu TT99.",
                claims: [
                  {
                    claim_id: "C1",
                    category: "NUMERIC_RATIO",
                    statement_vi: "Tỷ lệ tiền mặt thuần đạt 0,52 lần.",
                    metric_key: "pure_cash_ratio",
                    claimed_value: 0.52,
                    unit: "RATIO",
                    evidence_ref: "T1.pure_cash_ratio@2026-03-31",
                    exact_quote_vi: null,
                    filing_ids: ["FIL_FPT_2026Q1"],
                    as_of_date: "2026-03-31",
                    status: "PROPOSED",
                  },
                ],
                abstentions: [],
                recommended_checks_vi: [],
                tt99_bridge: {
                  has_tt99_period: true,
                  reclassification_artifact_suspected: false,
                  current: {
                    pure_cash_ratio: 0.52,
                    canonical_cash_ratio: 0.88,
                    cash_ratio_gap: 0.36,
                    net_debt_pure_cash_vnd: 1_200_000_000_000,
                    canonical_net_debt_vnd: 400_000_000_000,
                  },
                },
                reverse_stress_summary: {
                  breakeven_interest_rate_shock_bps: 450,
                  breakeven_revenue_shock_pct: -0.3,
                },
                human_stress_result: {
                  stressed_interest_coverage: 4.8,
                  stressed_debt_at_risk: false,
                },
                pdf_extract: null,
                proposed_ops_escalation: null,
                compliance_disclaimer_vi:
                  "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử.",
              }
            : null,
        steps: [
          {
            step_id: STEP_ID,
            step_index: 1,
            node_name: "pin_and_gather_node",
            tool_name: "get_forensic_dossier",
            result_sha256: "abcdef0123456789abcdef0123456789",
            result_summary: { keys: ["ratios"] },
            latency_ms: 35,
            created_at: "2026-04-22T08:00:00Z",
          },
        ],
        token_usage: {
          model_id: "gemini-3.1-flash-lite",
          prompt_version: "v4.1",
          input_tokens: 900,
          output_tokens: 240,
          estimated_cost_usd: 0.003,
          elapsed_ms: 600,
        },
        verifier_status: runStatus === "COMPLETED" ? "CERTIFIED" : null,
        compliance_passed: true,
        error_code: null,
        compliance_disclaimer_vi:
          "Thông tin chỉ mang tính tham khảo phân tích định lượng từ dữ liệu lịch sử.",
        created_at: "2026-04-22T08:00:00Z",
        updated_at: "2026-04-22T08:01:00Z",
        completed_at: runStatus === "COMPLETED" ? "2026-04-22T08:02:00Z" : null,
      }),
    });
  });

  await page.route("**/api/v4/agents/escalations**", async (route) => {
    const req = route.request();
    if (req.method() === "PATCH") {
      escStatus = "CLOSED";
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          escalation_id: ESCALATION_ID,
          run_id: RUN_ID,
          ticker: "FPT",
          snapshot_id: "snap_e2e",
          approved_by_user_id: null,
          approved_by_role: "INTERNAL_OPS",
          category: "TT99_DISTORTION",
          summary_vi: "Đề xuất rà soát phân loại tiền gửi ngắn hạn kỳ TT99.",
          evidence_refs: ["T2.current.cash_ratio_gap@2026-03-31"],
          status: escStatus,
          resolution_note: "Đã đối chiếu BCTC Q1/2026.",
          resolved_by_user_id: "99999999-9999-9999-9999-999999999999",
          created_at: "2026-04-22T08:10:00Z",
          updated_at: "2026-04-22T08:20:00Z",
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          {
            escalation_id: ESCALATION_ID,
            run_id: RUN_ID,
            ticker: "FPT",
            snapshot_id: "snap_e2e",
            approved_by_user_id: null,
            approved_by_role: "INTERNAL_OPS",
            category: "TT99_DISTORTION",
            summary_vi: "Đề xuất rà soát phân loại tiền gửi ngắn hạn kỳ TT99.",
            evidence_refs: ["T2.current.cash_ratio_gap@2026-03-31"],
            status: escStatus,
            resolution_note: escStatus === "CLOSED" ? "Đã đối chiếu BCTC Q1/2026." : null,
            resolved_by_user_id: null,
            created_at: "2026-04-22T08:10:00Z",
            updated_at: "2026-04-22T08:10:00Z",
          },
        ],
        total: 1,
        limit: 50,
        offset: 0,
      }),
    });
  });
}

test.describe("FinIntel V4 Forensic Agent Web E2E", () => {
  test("guest on /companies/FPT fires zero V4 403 requests and displays accessible info hint", async ({
    page,
  }) => {
    const v4Requests: string[] = [];
    page.on("request", (req) => {
      if (req.url().includes("/api/v4/agents")) v4Requests.push(req.url());
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/companies/FPT", { waitUntil: "networkidle" });
    await expect(
      page.getByRole("button", { name: "Thông tin quyền sử dụng Điều tra AI" }),
    ).toBeVisible();
    expect(v4Requests).toEqual([]);
  });

  test("launches InvestigationDrawer from /companies/FPT & /alerts, completes HITL resume, manages /ops/qa escalations, and passes Light & Dark WCAG 2.2 AA", async ({
    page,
  }) => {
    test.setTimeout(120_000);
    await mockOpsForensicRoutes(page);

    // 1. Company profile -> open InvestigationDrawer -> HITL resume
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/companies/FPT", { waitUntil: "networkidle" });

    const launchBtn = page.getByRole("button", { name: "Điều tra AI" });
    await expect(launchBtn).toBeVisible();
    await launchBtn.click();

    const drawer = page.getByRole("dialog", { name: /Hồ sơ phân tích điều tra FPT/i });
    await expect(drawer).toBeVisible();
    await expect(
      page.getByRole("heading", { name: /Chờ chuyên viên rà soát/i }),
    ).toBeVisible();

    // Check Light & Dark WCAG 2.2 AA with drawer open (0 critical/serious)
    for (const mode of ["light", "dark"] as const) {
      if (mode === "dark") {
        await page.evaluate(() => {
          document.documentElement.classList.add("dark");
          document.documentElement.setAttribute("data-theme", "dark");
        });
      }
      const axe = await new AxeBuilder({ page }).withTags(WCAG_22_AA_TAGS).analyze();
      const blocking = axe.violations.filter(
        (v) => v.impact === "critical" || v.impact === "serious",
      );
      expect(blocking, `Drawer WCAG violations (${mode})`).toEqual([]);
    }
    await page.evaluate(() => {
      document.documentElement.classList.remove("dark");
      document.documentElement.setAttribute("data-theme", "light");
    });

    // Submit HITL ADJUST_STRESS
    await page.getByLabel(/Sốc doanh thu/i).fill("-20");
    await page.getByRole("button", { name: /Áp dụng cú sốc & Chứng thực/i }).click();
    await expect(page.getByText("Đã chứng thực số liệu")).toBeVisible();

    // Verify zero technical leaks in drawer text
    const drawerText = await drawer.innerText();
    for (const pat of FORBIDDEN_TECHNICAL_LEAKS) {
      expect(pat.test(drawerText), `Drawer leaked ${pat}`).toBe(false);
    }

    // Check responsive viewports (720x450, 320x800) zero horizontal overflow
    for (const vp of [
      { width: 720, height: 450 },
      { width: 320, height: 800 },
    ]) {
      await page.setViewportSize(vp);
      const overflow = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
      }));
      expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.clientWidth + 2);
    }

    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();

    // 2. /alerts -> launch InvestigationDrawer wired to triggerEventId
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/alerts", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Điều tra AI" }).first().click();
    await expect(drawer).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();

    // 3. /ops/qa -> 3rd WAI-ARIA tab "Giám sát AI" -> close escalation
    await page.goto("/ops/qa", { waitUntil: "networkidle" });
    const aiTab = page.getByRole("tab", { name: "Giám sát AI" });
    await expect(aiTab).toBeVisible();
    await aiTab.click();
    await expect(
      page.getByRole("heading", {
        name: /Chi tiết giám sát: FPT · Sai lệch chuyển đổi TT99/i,
      }),
    ).toBeVisible();

    const opsText = await page.evaluate(() => document.body.innerText ?? "");
    for (const pat of FORBIDDEN_TECHNICAL_LEAKS) {
      expect(pat.test(opsText), `/ops/qa leaked ${pat}`).toBe(false);
    }

    await page.getByLabel(/Ghi chú xử lý vận hành/i).fill("Đã đối chiếu BCTC Q1/2026.");
    await page.getByRole("button", { name: /Đóng mục giám sát/i }).click();
    await expect(page.getByText(/Đã đóng mục giám sát AI cho FPT\./i)).toBeVisible();

    const opsAxe = await new AxeBuilder({ page }).withTags(WCAG_22_AA_TAGS).analyze();
    const opsBlocking = opsAxe.violations.filter(
      (v) => v.impact === "critical" || v.impact === "serious",
    );
    expect(opsBlocking, "/ops/qa Giám sát AI WCAG violations").toEqual([]);
  });
});
