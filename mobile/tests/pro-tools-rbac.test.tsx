import fs from "node:fs";
import path from "node:path";
import React from "react";
import { fireEvent, render, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { resetApiClientForTests, setPinnedSnapshotId } from "@/api/client";
import * as SessionModule from "@/auth/session-provider";
import { NetworkProvider } from "@/cache/network-context";
import { isPublicPersistableQueryKey } from "@/cache/public-cache-policy";
import { ToastProvider } from "@/components";
import { GlobalContextProvider } from "@/context/global-context";
import { DevelopersScreen } from "@/screens/developers";
import { MethodologyScreen } from "@/screens/methodology";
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

function renderWithProviders(ui: React.ReactElement) {
  const client = createTestQueryClient();
  return render(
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

  it("denies USER role with E05 PermissionGate on S21, S23, and S25 with ZERO restricted API requests", () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeAuthenticatedRole("USER"));
    const fetchSpy = jest.fn();
    global.fetch = fetchSpy as unknown as typeof fetch;

    const s21 = renderWithProviders(<PrivateScoringScreen />);
    expect(s21.getByTestId("permission-gate-denied")).toBeTruthy();
    expect(s21.getByTestId("legal-footer")).toBeTruthy();

    const s23 = renderWithProviders(<DevelopersScreen />);
    expect(s23.getByTestId("permission-gate-denied")).toBeTruthy();
    expect(s23.getByTestId("legal-footer")).toBeTruthy();

    const s25 = renderWithProviders(<OpsQaScreen />);
    expect(s25.getByTestId("permission-gate-denied")).toBeTruthy();
    expect(s25.getByTestId("legal-footer")).toBeTruthy();

    expect(fetchSpy).not.toHaveBeenCalled();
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

    const s21 = renderWithProviders(<PrivateScoringScreen />);
    await s21.findByTestId("s21-dossier-dos-001");
    expect(s21.queryByTestId("permission-gate-denied")).toBeNull();

    const s23 = renderWithProviders(<DevelopersScreen />);
    await s23.findByTestId("s23-key-key-1");
    expect(s23.queryByTestId("permission-gate-denied")).toBeNull();

    const s25 = renderWithProviders(<OpsQaScreen />);
    expect(s25.getByTestId("permission-gate-denied")).toBeTruthy();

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

    const { getByTestId, findByTestId, getByText } = renderWithProviders(<PrivateScoringScreen />);
    await findByTestId("s21-download-template-btn");

    fireEvent.press(getByTestId("s21-download-template-btn"));
    await waitFor(() => {
      expect(downloadSpy).toHaveBeenCalledWith("VAS_TT99_2025");
    });

    // Pick invalid .csv -> shows error banner
    fireEvent.press(getByTestId("s21-pick-xlsx-btn"));
    await findByTestId("s21-file-error");

    // Pick valid .xlsx and submit FormData
    fireEvent.press(getByTestId("s21-pick-xlsx-btn"));
    await waitFor(() => {
      expect(getByText(/hoaan_2025\.xlsx/)).toBeTruthy();
    });
    fireEvent.changeText(getByTestId("s21-company-name-input"), "Công ty TNHH Thương mại Hòa An");
    fireEvent.press(getByTestId("s21-parse-submit-btn"));

    await findByTestId("s21-qg1-discrepancies");
    expect(
      getByText(/Tổng Tài sản \(125\.000 triệu đ\) không khớp Tổng Nguồn vốn/),
    ).toBeTruthy();

    expect(parseCalls).toHaveLength(1);
    expect(parseCalls[0]?.bodyIsFormData).toBe(true);
    expect(parseCalls[0]?.headers.get("Content-Type")).toBeNull();
    expect(parseCalls[0]?.pinHeader).toBeNull();

    // Select passing dossier dos-001 and run isolated scoring
    fireEvent.press(getByTestId("s21-dossier-dos-001"));
    await waitFor(() => {
      expect(getByTestId("s21-score-btn").props.accessibilityState?.disabled).toBeFalsy();
    });
    fireEvent.press(getByTestId("s21-score-btn"));
    await findByTestId("s21-score-result-card");
    expect(getByText(/ACCOUNTING_ONLY_MODE/)).toBeTruthy();
  });

  it("S22 renders cleanly in Guest mode across Dictionary, Model Card, and TT99/MRM tabs with LegalFooter", async () => {
    jest.spyOn(SessionModule, "useSession").mockReturnValue(makeSessionMock("guest"));

    global.fetch = jest.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v2/meta/dictionary")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_DICTIONARY), { status: 200 }),
        );
      }
      if (url.includes("/api/v2/meta/model-card")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_MODEL_CARD), { status: 200 }),
        );
      }
      if (url.includes("/api/v1/quality/summary")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_QUALITY_SUMMARY), { status: 200 }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    }) as unknown as typeof fetch;

    const { getByTestId, findByTestId, getByText } = renderWithProviders(<MethodologyScreen />);
    await findByTestId("s22-dictionary-tab");
    expect(getByText(/Tỷ suất sinh lời trên vốn chủ sở hữu/)).toBeTruthy();
    expect(getByTestId("legal-footer")).toBeTruthy();

    fireEvent.press(getByTestId("s22-tab-model"));
    await findByTestId("s22-model-card-tab");
    expect(getByText("v2.4.0")).toBeTruthy();

    fireEvent.press(getByTestId("s22-tab-tt99"));
    await findByTestId("s22-tt99-tab");
    expect(getByText("SHADOW_MONITORING")).toBeTruthy();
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

    const { getByTestId, findByTestId, getByText } = renderWithProviders(<DevelopersScreen />);
    await findByTestId("s23-key-key-1");
    expect(getByTestId("s23-snippets-card")).toBeTruthy();

    fireEvent.changeText(getByTestId("s23-new-key-name"), "Mobile Sync Key");
    fireEvent.press(getByTestId("s23-create-key-btn"));

    await findByTestId("s23-plaintext-secret-modal");
    expect(getByText("fi_res_secret_once_999")).toBeTruthy();
    fireEvent.press(getByTestId("s23-close-secret-btn"));

    // Rotate existing key and verify one-time plaintext reveal
    fireEvent.press(getByTestId("s23-rotate-key-key-1"));
    await findByTestId("s23-plaintext-secret-modal");
    expect(getByText("fi_res_rotated_777")).toBeTruthy();
    fireEvent.press(getByTestId("s23-close-secret-btn"));

    // Test webhook delivery
    fireEvent.press(getByTestId("s23-test-webhook-wh-1"));
    await waitFor(() => {
      expect(getByText(/HTTP 200/)).toBeTruthy();
    });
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
          new Response(JSON.stringify(SAMPLE_OPS_QA_QUEUE), { status: 200 }),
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

    const { getByTestId, findByTestId, getByText } = renderWithProviders(<OpsQaScreen />);
    await findByTestId("s25-ticket-tkt-001");

    fireEvent.press(getByTestId("s25-sync-queue-btn"));
    await waitFor(() => {
      expect(syncCalled).toBe(true);
    });

    fireEvent.press(getByTestId("s25-assign-tkt-001"));
    await waitFor(() => {
      expect(assignCalled).toBe(true);
    });

    fireEvent.press(getByTestId("s25-toggle-actions-tkt-001"));
    await findByTestId("s25-approve-tkt-001");
    fireEvent.press(getByTestId("s25-approve-tkt-001"));
    await waitFor(() => {
      expect(decisionCalled).toBe(true);
    });

    fireEvent.press(getByTestId("s25-tab-quarantine"));
    await findByTestId("s25-quarantine-list");
    expect(getByText(/FIL-XYZ-2025/)).toBeTruthy();

    fireEvent.press(getByTestId("s25-tab-hitl"));
    await findByTestId("s25-hitl-panel");
    fireEvent.changeText(getByTestId("s25-hitl-ticker"), "DGC");
    fireEvent.changeText(getByTestId("s25-hitl-note"), "Đã kiểm tra dòng tiền");
    fireEvent.press(getByTestId("s25-hitl-submit-btn"));
    await waitFor(() => {
      expect(hitlSubmitted).toBe(true);
    });

    fireEvent.press(getByTestId("s25-tab-audit"));
    await findByTestId("s25-audit-list");
    expect(getByText("OPS_QA_SYNC")).toBeTruthy();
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
});
