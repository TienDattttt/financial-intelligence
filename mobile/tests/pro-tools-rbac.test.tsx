import fs from "node:fs";
import path from "node:path";
import React from "react";
import { fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { resetApiClientForTests, setPinnedSnapshotId } from "@/api/client";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { isPublicPersistableQueryKey } from "@/cache/public-cache-policy";
import {
  formatAuditActionLabelVi,
  resolveLatestFiscalQuarterEndDate,
} from "@/compliance/audit-labels";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import { DevelopersScreen } from "@/screens/developers";
import { MethodologyScreen, parseMethodologyTab } from "@/screens/methodology";
import { AuditLogsListView, HitlPanelView } from "@/screens/ops/qa-parts";
import { OpsQaScreen } from "@/screens/ops/qa-screen";
import { OverlayProvider } from "@/screens/overlays/overlay-provider";
import { PrivateScoringScreen } from "@/screens/private-scoring";
import * as XlsxIoModule from "@/screens/private-scoring/xlsx-io";
import { validateXlsxSelection } from "@/screens/private-scoring/xlsx-io-shared";
import { ThemeProvider } from "@/theme/theme-context";
import { makeSessionMock } from "./fixtures/company-dossier-fixtures";
import {
  SAMPLE_B2B_KEYS,
  SAMPLE_B2B_USAGE,
  SAMPLE_B2B_WEBHOOKS,
  SAMPLE_DICTIONARY,
  SAMPLE_HITL_SUMMARY,
  SAMPLE_MODEL_CARD,
  SAMPLE_OPS_AUDIT_LOGS,
  SAMPLE_OPS_QA_QUEUE,
  SAMPLE_OPS_QUARANTINE,
  SAMPLE_PRIVATE_DOSSIERS,
  SAMPLE_PRIVATE_PARSE_QG1_FAIL,
  SAMPLE_PRIVATE_SCORE,
  SAMPLE_QUALITY_SUMMARY,
} from "./fixtures/pro-tools-fixtures";

const mockRouter = {
  push: jest.fn(),
  replace: jest.fn(),
  back: jest.fn(),
  canGoBack: jest.fn(() => true),
  setParams: jest.fn(),
};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  usePathname: () => "/more",
  useLocalSearchParams: () => ({}),
}));

jest.mock("expo-haptics", () => ({
  ImpactFeedbackStyle: { Light: "light", Medium: "medium", Heavy: "heavy" },
  NotificationFeedbackType: { Success: "success", Warning: "warning", Error: "error" },
  selectionAsync: jest.fn(async () => undefined),
  impactAsync: jest.fn(async () => undefined),
  notificationAsync: jest.fn(async () => undefined),
}));

jest.mock("@react-native-community/netinfo", () => ({
  __esModule: true,
  NetInfoStateType: {
    unknown: "unknown",
    none: "none",
    cellular: "cellular",
    wifi: "wifi",
    other: "other",
  },
  default: {
    addEventListener: jest.fn(() => jest.fn()),
    fetch: jest.fn(async () => ({
      type: "wifi",
      isConnected: true,
      isInternetReachable: true,
      details: { isConnectionExpensive: false },
    })),
  },
}));

const activeClients: QueryClient[] = [];

function createTestQueryClient(): QueryClient {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: Infinity },
      mutations: { retry: false },
    },
  });
  activeClients.push(client);
  return client;
}

async function renderWithProviders(ui: React.ReactElement) {
  const client = createTestQueryClient();
  return await render(
    <ThemeProvider initialPreference="light">
      <GlobalContextProvider>
        <NetworkProvider>
          <QueryClientProvider client={client}>
            <ToastProvider>
              <OverlayProvider>{ui}</OverlayProvider>
            </ToastProvider>
          </QueryClientProvider>
        </NetworkProvider>
      </GlobalContextProvider>
    </ThemeProvider>,
  );
}

function makeAuthenticatedRole(role: "USER" | "RESEARCHER" | "INTERNAL_OPS") {
  const base = makeSessionMock("authenticated");
  return {
    ...base,
    user: {
      ...base.user!,
      role,
    },
  };
}

describe("Plan 3 Task 7: S21 Private SME, S22 Methodology, S23 Developers & S25 Ops QA", () => {
  beforeEach(() => {
    resetApiClientForTests();
    jest.clearAllMocks();
  });

  afterEach(() => {
    for (const client of activeClients.splice(0, activeClients.length)) {
      client.clear();
    }
    jest.restoreAllMocks();
  });

  it("allows USER role on S21 & S23 while denying S25 OpsQaScreen with E05 PermissionGate and ZERO ops API requests", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeAuthenticatedRole("USER"));
    const requestedUrls: string[] = [];
    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      requestedUrls.push(url);
      if (url.includes("/api/v3/private-credit/dossiers")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_PRIVATE_DOSSIERS), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/b2b/keys")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_B2B_KEYS), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/b2b/usage")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_B2B_USAGE), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/b2b/webhooks")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_B2B_WEBHOOKS), { status: 200 }),
        );
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    }) as unknown as typeof fetch;

    const s21 = await renderWithProviders(<PrivateScoringScreen />);
    expect(s21.queryByTestId("permission-gate-denied")).toBeNull();
    expect(s21.getByTestId("legal-footer")).toBeTruthy();
    await s21.unmount();

    const s23 = await renderWithProviders(<DevelopersScreen />);
    expect(s23.queryByTestId("permission-gate-denied")).toBeNull();
    expect(s23.getByTestId("legal-footer")).toBeTruthy();
    await s23.unmount();

    const s25 = await renderWithProviders(<OpsQaScreen />);
    expect(s25.getByTestId("permission-gate-denied")).toBeTruthy();
    expect(s25.getByTestId("legal-footer")).toBeTruthy();
    await s25.unmount();

    const opsUrls = requestedUrls.filter((url) => url.includes("/api/v3/ops"));
    expect(opsUrls).toEqual([]);
  });

  it("allows RESEARCHER on S21 & S23, and denies S25 with E05 PermissionGate", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeAuthenticatedRole("RESEARCHER"));
    const requestedUrls: string[] = [];

    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      requestedUrls.push(url);
      if (url.includes("/api/v3/private-credit/dossiers")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_PRIVATE_DOSSIERS), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/b2b/keys")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_B2B_KEYS), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/b2b/usage")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_B2B_USAGE), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/b2b/webhooks")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_B2B_WEBHOOKS), { status: 200 }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const s21 = await renderWithProviders(<PrivateScoringScreen />);
    await s21.findByTestId("s21-dossier-dos-001");
    expect(s21.queryByTestId("permission-gate-denied")).toBeNull();
    await s21.unmount();

    const s23 = await renderWithProviders(<DevelopersScreen />);
    await s23.findByTestId("s23-key-key-1");
    expect(s23.queryByTestId("permission-gate-denied")).toBeNull();
    await s23.unmount();

    const s25 = await renderWithProviders(<OpsQaScreen />);
    expect(s25.getByTestId("permission-gate-denied")).toBeTruthy();
    await s25.unmount();

    expect(
      requestedUrls.some(
        (u) => u.includes("/api/v3/ops") || u.includes("/quality/quarantine") || u.includes("/hitl"),
      ),
    ).toBe(false);
  });

  it("S21 downloads /api/v3/private-credit/template.xlsx, rejects .csv files, parses FormData without JSON Content-Type, and renders verbatim QG1 error", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeAuthenticatedRole("RESEARCHER"));
    setPinnedSnapshotId("snap-pin-test");

    // 1. Strict .csv rejection unit assertion
    const csvCheck = validateXlsxSelection({
      name: "company.csv",
      mimeType: "text/csv",
      size: 1200,
    });
    expect(csvCheck.ok).toBe(false);
    if (!csvCheck.ok) {
      expect(csvCheck.errorVi).toContain(".xlsx");
    }

    const downloadSpy = jest
      .spyOn(XlsxIoModule, "downloadPrivateCreditTemplate")
      .mockResolvedValue({ status: "downloaded", filename: "finintel_vas_template_VAS_TT99_2025.xlsx" });

    jest
      .spyOn(XlsxIoModule, "pickPrivateCreditXlsxFile")
      .mockResolvedValueOnce({
        status: "invalid",
        errorVi:
          "Chỉ hỗ trợ tệp bảng tính Excel (.xlsx). Vui lòng tải biểu mẫu .xlsx chuẩn và không sử dụng tệp .csv hoặc định dạng khác.",
      })
      .mockResolvedValueOnce({
        status: "picked",
        file: {
          name: "hoaan_2025.xlsx",
          mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          size: 4096,
          uri: "file:///tmp/hoaan_2025.xlsx",
        },
      });

    const scoreBodies: Array<Record<string, unknown>> = [];
    const parseCalls: Array<{ headers: Headers; bodyIsFormData: boolean; pinHeader: string | null }> = [];
    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v3/private-credit/parse")) {
        const headers = new Headers(init?.headers);
        parseCalls.push({
          headers,
          bodyIsFormData: typeof FormData !== "undefined" && init?.body instanceof FormData,
          pinHeader: headers.get("X-Pin-Snapshot-ID"),
        });
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_PRIVATE_PARSE_QG1_FAIL), { status: 201 }),
        );
      }
      if (url.includes("/api/v3/private-credit/dossiers/dos-fail-1")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_PRIVATE_PARSE_QG1_FAIL), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/private-credit/dossiers/dos-001/score")) {
        if (typeof init?.body === "string") {
          scoreBodies.push(JSON.parse(init.body) as Record<string, unknown>);
        }
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_PRIVATE_SCORE), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/private-credit/dossiers/dos-001")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ ...SAMPLE_PRIVATE_PARSE_QG1_FAIL, dossier_id: "dos-001", qg1: { status: "PASS", can_score: true, discrepancies: [], warnings: [], info_signals: [] } }),
            { status: 200 },
          ),
        );
      }
      if (url.endsWith("/api/v3/private-credit/dossiers")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_PRIVATE_DOSSIERS), { status: 200 }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, getByText, unmount } = await renderWithProviders(<PrivateScoringScreen />);
    await findByTestId("s21-download-template-btn");

    await fireEvent.press(getByTestId("s21-download-template-btn"));
    await waitFor(() => {
      expect(downloadSpy).toHaveBeenCalledWith("VAS_TT99_2025");
    });

    // Pick invalid .csv -> shows error banner
    await fireEvent.press(getByTestId("s21-pick-xlsx-btn"));
    await findByTestId("s21-file-error");

    // Pick valid .xlsx and submit FormData
    await fireEvent.press(getByTestId("s21-pick-xlsx-btn"));
    await waitFor(() => {
      expect(getByText(/hoaan_2025\.xlsx/)).toBeTruthy();
    });
    await fireEvent.changeText(getByTestId("s21-company-name-input"), "Công ty TNHH Thương mại Hòa An");
    await fireEvent.press(getByTestId("s21-parse-submit-btn"));

    await findByTestId("s21-qg1-discrepancies");
    expect(
      getByText(/Tổng Tài sản \(125\.000 triệu đ\) không khớp Tổng Nguồn vốn/),
    ).toBeTruthy();

    expect(parseCalls).toHaveLength(1);
    expect(parseCalls[0]?.bodyIsFormData).toBe(true);
    expect(parseCalls[0]?.headers.get("Content-Type")).toBeNull();
    expect(parseCalls[0]?.pinHeader).toBeNull();

    // Verify collapsible VAS & Industry config exposes AUTO taxonomy, 1000 unit, ICB & period type
    expect(getByTestId("s21-unit-1000")).toBeTruthy();
    await fireEvent.press(getByTestId("s21-vas-config-toggle"));
    expect(getByTestId("s21-upload-taxonomy-tabs")).toBeTruthy();
    expect(getByTestId("s21-period-type-tabs")).toBeTruthy();
    expect(getByTestId("s21-icb-input")).toBeTruthy();

    // Select passing dossier dos-001, adjust shock controls, and run isolated scoring
    await fireEvent.press(getByTestId("s21-dossier-dos-001"));
    await waitFor(() => {
      expect(getByTestId("s21-score-btn").props.accessibilityState?.disabled).toBeFalsy();
    });
    await fireEvent.press(getByTestId("s21-shock-rate-inc"));
    await fireEvent.press(getByTestId("s21-shock-rate-inc"));
    await fireEvent.press(getByTestId("s21-shock-rev-dec"));
    await fireEvent.press(getByTestId("s21-shock-advanced-toggle"));
    expect(getByTestId("s21-shock-gm")).toBeTruthy();
    await fireEvent.press(getByTestId("s21-score-btn"));
    await findByTestId("s21-score-result-card");
    expect(scoreBodies[0]).toMatchObject({ interest_rate_shock_bps: 250, revenue_shock_pct: -0.2 });
    expect(getByTestId("s21-private-stress-svg")).toBeTruthy();
    expect(getByTestId("s21-risk-tier-bar")).toBeTruthy();
    expect(getByTestId("s21-beneish-kpi")).toBeTruthy();
    expect(getByTestId("s21-layer4a-ratios")).toBeTruthy();
    expect(getByTestId("s21-missing-market-features")).toBeTruthy();
    expect(getByText(/Chỉ tiêu kế toán/)).toBeTruthy();
    expect(getByTestId("s21-upload-limits-note")).toBeTruthy();
    await unmount();
  });

  it("S22 renders cleanly in Guest mode across Dictionary, Model Card (4 SVG charts + XGBoost fix), and TT99/MRM tabs with Snapshot Quality & paginated Quarantine", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));
    expect(parseMethodologyTab("models")).toBe("model");
    expect(parseMethodologyTab("quality")).toBe("tt99");
    expect(parseMethodologyTab("dictionary")).toBe("dictionary");

    const richModelCard = {
      ...SAMPLE_MODEL_CARD,
      walk_forward: {
        ...SAMPLE_MODEL_CARD.walk_forward,
        per_year: [
          { year: 2024, models: { Baseline_1_AltmanZ: { roc_auc: 0.71 }, XGBoost: { roc_auc: 0.88 } } },
          { year: 2025, models: { Baseline_1_AltmanZ: { roc_auc: 0.72 }, XGBoost: { roc_auc: 0.90 } } },
        ],
        summary_all_oos: [
          { ...SAMPLE_MODEL_CARD.walk_forward.summary_all_oos[0]!, model: "Baseline_1_AltmanZ", yearly_roc_auc_mean: 0.715 },
          { ...SAMPLE_MODEL_CARD.walk_forward.summary_all_oos[0]!, model: "XGBoost", yearly_roc_auc_mean: 0.891, yearly_pr_auc_mean: 0.445 },
        ],
      },
      taxonomy_drift_psi: {
        ...SAMPLE_MODEL_CARD.taxonomy_drift_psi,
        feature_drift: Array.from({ length: 12 }, (_, idx) => ({
          feature: idx === 0 ? "altman_z_double_prime" : `ratio_feat_${idx}`,
          psi: 0.28 - idx * 0.02,
          ref_missing_rate: 0.02,
          tgt_missing_rate: 0.05,
          missing_rate_delta: 0.03,
        })),
      },
      case_studies: [
        {
          ...SAMPLE_MODEL_CARD.case_studies[0]!,
          top_3_shap_drivers: [
            { feature: "interest_coverage", display_name_vn: "Khả năng trả lãi vay", shap_delta: 0.42 },
          ],
        },
      ],
    };

    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v2/meta/dictionary")) {
        return Promise.resolve(new Response(JSON.stringify(SAMPLE_DICTIONARY), { status: 200 }));
      }
      if (url.includes("/api/v2/meta/model-card")) {
        return Promise.resolve(new Response(JSON.stringify(richModelCard), { status: 200 }));
      }
      if (url.includes("/api/v1/quality/summary")) {
        return Promise.resolve(new Response(JSON.stringify(SAMPLE_QUALITY_SUMMARY), { status: 200 }));
      }
      if (url.includes("/api/v1/snapshot/overview")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              snapshot_id: "snap-mc-1",
              pass_periods: 900,
              warning_periods: 80,
              quarantined_rows: 20,
              total_issuers: 1000,
              high_risk_count: 100,
              risk_distribution: {},
            }),
            { status: 200 },
          ),
        );
      }
      if (url.includes("/api/v1/quality/quarantine")) {
        const isPage2 = url.includes("offset=10");
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...SAMPLE_OPS_QUARANTINE,
              total: 2,
              items: [
                {
                  ...SAMPLE_OPS_QUARANTINE.items[0]!,
                  filing_id: isPage2 ? "FIL-PAGE2-2025" : "FIL-PAGE1-2025",
                  issuer_id: isPage2 ? "P2_ID" : "P1_ID",
                },
              ],
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, getByText, getAllByText, unmount } = await renderWithProviders(<MethodologyScreen />);
    await findByTestId("s22-dictionary-tab");
    expect(getByText(/Tỷ suất sinh lời trên vốn chủ sở hữu/)).toBeTruthy();
    await fireEvent.press(getByTestId("s22-formula-altman"));
    expect(getByText(/Z″ = 3,25/)).toBeTruthy();
    expect(getByTestId("legal-footer")).toBeTruthy();

    await fireEvent.press(getByTestId("s22-tab-model"));
    await findByTestId("s22-model-card-tab");
    expect(getByText("v2.4.0")).toBeTruthy();
    // Explicitly matched XGBoost (0,891) instead of summary_all_oos[0] (0,715)
    expect(getByText("0,891")).toBeTruthy();
    expect(getByTestId("s22-walkforward-bar-chart")).toBeTruthy();
    expect(getByTestId("s22-walkforward-yearly-line")).toBeTruthy();
    expect(getByTestId("s22-tier-reliability-chart")).toBeTruthy();
    await fireEvent.press(getByTestId("s22-case-shap-FLC"));
    expect(getByText("Khả năng trả lãi vay")).toBeTruthy();
    await fireEvent.press(getByTestId("s22-case-FLC"));
    expect(mockRouter.push).toHaveBeenCalledWith("/companies/FLC");

    await fireEvent.press(getByTestId("s22-tab-tt99"));
    await findByTestId("s22-tt99-tab");
    await findByTestId("s22-snapshot-quality-bar");
    expect(getByText("Giám sát song song")).toBeTruthy();
    expect(getAllByText(/Đạt chuẩn/).length).toBeGreaterThanOrEqual(1);
    expect(getByText(/DGC · Q4\/2025/)).toBeTruthy();
    expect(getByTestId("s22-psi-drift-chart")).toBeTruthy();
    expect(getByTestId("s22-psi-toggle-all")).toBeTruthy();
    await findByTestId("s22-quarantine-load-more");
    await fireEvent.press(getByTestId("s22-quarantine-load-more"));
    await findByTestId("s22-quarantine-row-1");
    await unmount();
  });

  it("S23 creates API key with one-time plaintext secret modal and renders cURL/Python snippets", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeAuthenticatedRole("RESEARCHER"));

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v3/b2b/keys/key-1/rotate") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              key: SAMPLE_B2B_KEYS.items[0]!,
              plaintext_key: "fi_res_rotated_777",
            }),
            { status: 201 },
          ),
        );
      }
      if (url.endsWith("/api/v3/b2b/keys") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              key: {
                ...SAMPLE_B2B_KEYS.items[0]!,
                key_id: "key-new-2",
                name: "Mobile Sync Key",
              },
              plaintext_key: "fi_res_secret_once_999",
            }),
            { status: 201 },
          ),
        );
      }
      if (url.includes("/api/v3/b2b/webhooks/wh-1/test") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              delivered: true,
              http_status: 200,
              signature_header_prefix: "t=1700000,v1=",
              detail: "OK",
            }),
            { status: 200 },
          ),
        );
      }
      if (url.includes("/api/v3/b2b/keys")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_B2B_KEYS), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/b2b/usage")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_B2B_USAGE), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/b2b/webhooks")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_B2B_WEBHOOKS), { status: 200 }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, getByText, unmount } = await renderWithProviders(<DevelopersScreen />);
    await findByTestId("s23-key-key-1");
    expect(getByTestId("s23-usage-14d-chart")).toBeTruthy();
    expect(getByTestId("s23-redistribution-badge")).toBeTruthy();
    expect(getByTestId("s23-active-keys-kpi")).toBeTruthy();
    expect(getByTestId("s23-webhook-secret-input")).toBeTruthy();
    expect(getByTestId("s23-webhook-event-MERTON_DTD_BREACH")).toBeTruthy();
    expect(getByTestId("s23-snippets-card")).toBeTruthy();
    expect(getByText(/If-None-Match/)).toBeTruthy();
    await fireEvent.press(getByTestId("s23-snippet-tab-python"));
    expect(getByText(/import httpx/)).toBeTruthy();

    await fireEvent.changeText(getByTestId("s23-new-key-name"), "Mobile Sync Key");
    await fireEvent.press(getByTestId("s23-create-key-btn"));

    await findByTestId("s23-plaintext-secret-modal");
    expect(getByText("fi_res_secret_once_999")).toBeTruthy();
    await fireEvent.press(getByTestId("s23-close-secret-btn"));

    // Rotate existing key -> gated behind 2-step DestructiveConfirmDialog, then reveals one-time plaintext
    await fireEvent.press(getByTestId("s23-rotate-key-key-1"));
    await findByTestId("s23-rotate-key-dialog");
    await fireEvent.press(getByTestId("s23-rotate-key-dialog-step1-btn"));
    await fireEvent.press(getByTestId("s23-rotate-key-dialog-confirm-btn"));
    await findByTestId("s23-plaintext-secret-modal");
    expect(getByText("fi_res_rotated_777")).toBeTruthy();
    await fireEvent.press(getByTestId("s23-close-secret-btn"));

    // Test webhook delivery
    await fireEvent.press(getByTestId("s23-test-webhook-wh-1"));
    await waitFor(() => {
      expect(getByText(/HTTP 200/)).toBeTruthy();
    });
    await unmount();
  });

  it("S25 allows INTERNAL_OPS to inspect QA queue, sync, assign/decide, quarantine, HITL summary/feedback, and audit logs", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeAuthenticatedRole("INTERNAL_OPS"));
    let syncCalled = false;
    let assignCalled = false;
    let decisionCalled = false;
    let hitlSubmitted = false;

    global.fetch = jest.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v3/ops/qa-queue/sync") && init?.method === "POST") {
        syncCalled = true;
        return Promise.resolve(
          new Response(JSON.stringify({ snapshot_id: "snap-ops-1", synced_count: 2 }), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/ops/qa-queue/tkt-001/assign") && init?.method === "POST") {
        assignCalled = true;
        return Promise.resolve(
          new Response(
            JSON.stringify({ status: "OK", ticket: { ...SAMPLE_OPS_QA_QUEUE.items[0]!, status: "IN_REVIEW" } }),
            { status: 200 },
          ),
        );
      }
      if (url.includes("/api/v3/ops/qa-queue/tkt-001/decision") && init?.method === "POST") {
        decisionCalled = true;
        return Promise.resolve(
          new Response(
            JSON.stringify({ status: "OK", ticket: { ...SAMPLE_OPS_QA_QUEUE.items[0]!, status: "RESOLVED" } }),
            { status: 200 },
          ),
        );
      }
      if (url.includes("/api/v3/ops/qa-queue")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...SAMPLE_OPS_QA_QUEUE,
              items: [
                {
                  ...SAMPLE_OPS_QA_QUEUE.items[0]!,
                  latest_revision_no: 1,
                  revisions: [
                    {
                      submission_id: "rev-1",
                      revision_no: 1,
                      reason: "Bổ sung phụ lục thuyết minh",
                      reingest_status: "PENDING",
                      raw_file_sha256: "a".repeat(64),
                      submitted_at: "2026-12-06T00:00:00Z",
                    },
                  ],
                },
              ],
            }),
            { status: 200 },
          ),
        );
      }
      if (url.includes("/api/v3/ops/issuers/sync-request") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              event_id: "ev-sync-1",
              issuer_id: "FPT_ID",
              ticker: "FPT",
              event_type: "EXCHANGE_TRANSFER",
              effective_date: "2026-12-06",
              status: "QUEUED",
              created_at: "2026-12-06T00:00:00Z",
            }),
            { status: 201 },
          ),
        );
      }
      if (url.includes("/api/v3/ops/issuers/lifecycle")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              total: 1,
              limit: 25,
              offset: 0,
              items: [
                {
                  issuer_id: "FPT_ID",
                  ticker: "FPT",
                  company_name_vn: "CTCP FPT",
                  exchange: "HOSE",
                  listing_status: "LISTED",
                  fiscal_year_end_month: 12,
                  events: [],
                },
              ],
            }),
            { status: 200 },
          ),
        );
      }
      if (url.includes("/api/v1/quality/quarantine")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_OPS_QUARANTINE), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/hitl/feedback") && init?.method === "POST") {
        hitlSubmitted = true;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              feedback_id: "fb-1",
              ticker: "DGC",
              icb_code_level2: "1300",
              period_end_date: "2025-12-31",
              signal_code: "RF_01",
              verdict: "CONFIRMED_RISK",
              reason_category: "CONFIRMED_FUNDAMENTAL_RISK",
              note: "Đã kiểm tra dòng tiền",
              created_at: "2026-12-06T00:00:00Z",
              ml_training_labels_untouched: true,
            }),
            { status: 201 },
          ),
        );
      }
      if (url.includes("/api/v3/hitl/summary")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_HITL_SUMMARY), { status: 200 }),
        );
      }
      if (url.includes("/api/v3/ops/audit-logs")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_OPS_AUDIT_LOGS), { status: 200 }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, getByText, unmount } = await renderWithProviders(<OpsQaScreen />);
    await findByTestId("s25-ticket-tkt-001");
    expect(getByTestId("s25-revisions-tkt-001")).toBeTruthy();
    expect(getByText(/BALANCE_MISMATCH/)).toBeTruthy();

    await fireEvent.press(getByTestId("s25-sync-queue-btn"));
    await waitFor(() => {
      expect(syncCalled).toBe(true);
    });

    await fireEvent.press(getByTestId("s25-assign-tkt-001"));
    await waitFor(() => {
      expect(assignCalled).toBe(true);
    });

    await fireEvent.press(getByTestId("s25-toggle-actions-tkt-001"));
    await findByTestId("s25-approve-tkt-001");
    expect(getByTestId("s25-revision-sha256-tkt-001")).toBeTruthy();
    await fireEvent.press(getByTestId("s25-approve-tkt-001"));
    await findByTestId("s25-decision-dialog");
    expect(decisionCalled).toBe(false);
    await fireEvent.press(getByTestId("s25-decision-dialog-step1-btn"));
    await fireEvent.press(getByTestId("s25-decision-dialog-confirm-btn"));
    await waitFor(() => {
      expect(decisionCalled).toBe(true);
    });

    await fireEvent.press(getByTestId("s25-tab-quarantine"));
    await findByTestId("s25-quarantine-list");
    expect(getByText(/FIL-XYZ-2025/)).toBeTruthy();

    await fireEvent.press(getByTestId("s25-tab-hitl"));
    await findByTestId("s25-hitl-panel");
    expect(getByTestId("s25-hitl-fp-chart")).toBeTruthy();
    expect(getByTestId("s25-hitl-reason-CONSTRUCTION_PROGRESS_BILLING")).toBeTruthy();
    expect(getByTestId("s25-hitl-reason-OTHER")).toBeTruthy();
    await fireEvent.changeText(getByTestId("s25-hitl-ticker"), "DGC");
    await fireEvent.changeText(getByTestId("s25-hitl-citation-page"), "24");
    await fireEvent.changeText(getByTestId("s25-hitl-note"), "Đã kiểm tra dòng tiền");
    await fireEvent.press(getByTestId("s25-hitl-submit-btn"));
    await waitFor(() => {
      expect(hitlSubmitted).toBe(true);
    });

    await fireEvent.press(getByTestId("s25-tab-audit"));
    await findByTestId("s25-audit-list");
    expect(getByText("Đồng bộ hàng đợi QA")).toBeTruthy();
    expect(getByText("Thành công")).toBeTruthy();

    // 5th tab: Issuer Lifecycle ("Vòng đời")
    await fireEvent.press(getByTestId("s25-tab-lifecycle"));
    await findByTestId("s25-lifecycle-panel");
    await findByTestId("s25-lifecycle-item-FPT");
    await fireEvent.changeText(getByTestId("s25-lifecycle-ticker"), "FPT");
    await fireEvent.press(getByTestId("s25-lifecycle-event-EXCHANGE_TRANSFER"));
    await fireEvent.press(getByTestId("s25-lifecycle-submit-btn"));
    await waitFor(() => {
      expect(getByTestId("s25-lifecycle-ticker").props.value).toBe("");
    });
    await unmount();
  });

  it("enforces Apple 3.1.1 clean copy, zero hardcoded hex colors, zero internal table leaks, and private non-persistence", () => {
    const mobileSrc = path.resolve(__dirname, "..", "src");
    const devFiles = [
      path.join(mobileSrc, "screens", "developers", "index.tsx"),
      path.join(mobileSrc, "screens", "developers", "developers-parts.tsx"),
    ];
    for (const file of devFiles) {
      const text = fs.readFileSync(file, "utf8").toLowerCase();
      expect(text).not.toMatch(/\bupgrade\b|\bsubscription\b|\bpricing\b|nâng cấp|gói trả phí/);
    }

    const newUiFiles = [
      ...devFiles,
      path.join(mobileSrc, "screens", "private-scoring", "index.tsx"),
      path.join(mobileSrc, "screens", "private-scoring", "private-scoring-parts.tsx"),
      path.join(mobileSrc, "screens", "methodology", "index.tsx"),
      path.join(mobileSrc, "screens", "methodology", "methodology-parts.tsx"),
      path.join(mobileSrc, "screens", "ops", "qa-screen.tsx"),
      path.join(mobileSrc, "screens", "ops", "qa-parts.tsx"),
      path.join(mobileSrc, "components", "charts", "methodology-charts-svg.tsx"),
      path.join(mobileSrc, "components", "charts", "usage-and-ops-charts-svg.tsx"),
    ];

    for (const file of newUiFiles) {
      const content = fs.readFileSync(file, "utf8");
      expect(content).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
      expect(content).not.toMatch(/\b(fact_|gold_|audit_quarantine|quality_summary|BS_)/);
    }

    expect(isPublicPersistableQueryKey(["private-credit", "dossiers"])).toBe(false);
    expect(isPublicPersistableQueryKey(["b2b", "keys"])).toBe(false);
    expect(isPublicPersistableQueryKey(["ops", "qa-queue"])).toBe(false);
    expect(isPublicPersistableQueryKey(["hitl", "summary"])).toBe(false);
    expect(isPublicPersistableQueryKey(["meta", "dictionary"])).toBe(true);
    expect(isPublicPersistableQueryKey(["methodology", "quality-summary"])).toBe(true);
  });

  it("maps all live Backend audit actions/resources in Ops AuditLogsListView and initializes HitlPanelView without hardcoded dates (D16, D17)", async () => {
    const requiredActions = [
      "API_KEY_CREATED",
      "API_KEY_ROTATED",
      "API_KEY_REVOKED",
      "AGENT_INVESTIGATION_CREATED",
      "AGENT_INVESTIGATION_RESUMED",
      "AGENT_INVESTIGATION_CANCELLED",
      "AGENT_ESCALATION_UPDATED",
      "OPS_ISSUER_SYNC_REQUESTED",
      "OPS_QA_TICKET_ASSIGNED",
      "OPS_QA_REVISION_SUBMITTED",
      "ALERT_PUSH_DEVICE_DETACHED",
    ] as const;

    const seenLabels = new Set<string>();
    for (const code of requiredActions) {
      const label = formatAuditActionLabelVi(code);
      expect(label).not.toBe("Thao tác tài khoản");
      expect(label).not.toBe("Thao tác vận hành");
      expect(label).not.toBe(code);
      seenLabels.add(label);
    }
    expect(seenLabels.size).toBe(requiredActions.length);

    expect(resolveLatestFiscalQuarterEndDate(new Date("2026-02-10T00:00:00Z"))).toBe("2025-12-31");
    expect(resolveLatestFiscalQuarterEndDate(new Date("2026-05-15T00:00:00Z"))).toBe("2026-03-31");
    expect(resolveLatestFiscalQuarterEndDate(new Date("2026-12-09T00:00:00Z"))).toBe("2026-09-30");

    const auditScreen = await renderWithProviders(
      <AuditLogsListView
        total={2}
        items={[
          {
            audit_id: 901,
            actor_user_id: "u-1",
            actor_subject_hash: "subj-1",
            actor_role: "RESEARCHER",
            action: "AGENT_INVESTIGATION_CREATED",
            resource_type: "forensic_investigation",
            resource_id: "run-1",
            outcome: "SUCCESS",
            ip_hash: "ip-1",
            created_at: "2026-12-09T06:00:00Z",
            metadata_json: {},
          },
          {
            audit_id: 902,
            actor_user_id: null,
            actor_subject_hash: "subj-anon",
            actor_role: "ANONYMOUS",
            action: "API_KEY_CREATED",
            resource_type: "api_key",
            resource_id: "key-1",
            outcome: "SUCCESS",
            ip_hash: "ip-2",
            created_at: "2026-12-09T06:05:00Z",
            metadata_json: {},
          },
        ]}
      />,
    );
    expect(auditScreen.queryByText("Thao tác vận hành")).toBeNull();
    expect(auditScreen.getByText(formatAuditActionLabelVi("AGENT_INVESTIGATION_CREATED"))).toBeTruthy();
    expect(auditScreen.getByText(formatAuditActionLabelVi("API_KEY_CREATED"))).toBeTruthy();
    await auditScreen.unmount();

    const hitlScreen = await renderWithProviders(
      <HitlPanelView
        summary={SAMPLE_HITL_SUMMARY}
        submitting={false}
        defaultPeriodEndDate="2026-09-30"
        onSubmitFeedback={async () => true}
      />,
    );
    expect(hitlScreen.getByTestId("s25-hitl-period").props.value).toBe("2026-09-30");
    await hitlScreen.unmount();

    const qaPartsSrc = fs.readFileSync(
      path.resolve(__dirname, "..", "src", "screens", "ops", "qa-parts.tsx"),
      "utf8",
    );
    const qaScreenSrc = fs.readFileSync(
      path.resolve(__dirname, "..", "src", "screens", "ops", "qa-screen.tsx"),
      "utf8",
    );
    expect(qaPartsSrc).not.toContain("2025-12-31");
    expect(qaScreenSrc).not.toContain("2026-01-15");
  });
});
