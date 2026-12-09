import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import React from "react";
import { Appearance, Text, View } from "react-native";
import { act, fireEvent, render } from "@testing-library/react-native";

import {
  COMPLIANCE_DISCLAIMER_VI,
  COMPLIANCE_LAW_REFERENCES_VI,
  PDPL_PURPOSES_VI,
  RISK_TIER_LEGAL_LABEL_VI,
  formatNegativeEquityLabel,
  isTt99BridgeActive,
  sanitizeTextVi,
} from "@/compliance/legal";
import { GlobalContextProvider, useGlobalContext } from "@/context/global-context";
import { ThemeProvider, useReducedMotion, useTheme } from "@/theme/theme-context";
import {
  DARK_COLORS,
  LIGHT_COLORS,
  RADIUS,
  SPACING,
  TYPOGRAPHY,
} from "@/theme/tokens.generated";
import type { paths, components } from "@/types/api.generated";

const MOBILE_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(MOBILE_ROOT, "..");

type TokensJson = {
  color: {
    light: { brand: { primary: { $value: string } } };
    dark: { brand: { primary: { $value: string } } };
  };
  typography: {
    numericRules: {
      dynamicType: {
        tabularMinWidthPx: number;
        tableCellMaxScale: number;
      };
    };
  };
};

// Compile-time assertions verifying live OpenAPI routes, Phase 0 mobile fields, and V4 Forensic Agent routes
type _MobileLoginRoute = paths["/api/v3/auth/mobile/login"];
type _PdplExportRoute = paths["/api/v3/auth/me/export"];
type _AlertDevicesRoute = paths["/api/v3/alerts/devices"];
type _WorkspaceHandoffRoute = paths["/api/v3/workspace/handoff"];
type _ScreenerRoeTotalFlag = components["schemas"]["ScreenerItem"]["roe_total_flag"];
type _AlertEventIdField = components["schemas"]["AlertNotificationItem"]["event_id"];
type _V4InvestigationsRoute = paths["/api/v4/agents/investigations"];
type _V4InvestigationDetailRoute = paths["/api/v4/agents/investigations/{run_id}"];
type _V4InvestigationResumeRoute = paths["/api/v4/agents/investigations/{run_id}/resume"];
type _V4EscalationsRoute = paths["/api/v4/agents/escalations"];
type _V4EscalationPatchRoute = paths["/api/v4/agents/escalations/{escalation_id}"];
const _typeCheckSentinel: [
  _MobileLoginRoute extends object ? true : never,
  _PdplExportRoute extends object ? true : never,
  _AlertDevicesRoute extends object ? true : never,
  _WorkspaceHandoffRoute extends object ? true : never,
  _ScreenerRoeTotalFlag extends string | null | undefined ? true : never,
  _AlertEventIdField extends string | null | undefined ? true : never,
  _V4InvestigationsRoute extends object ? true : never,
  _V4InvestigationDetailRoute extends object ? true : never,
  _V4InvestigationResumeRoute extends object ? true : never,
  _V4EscalationsRoute extends object ? true : never,
  _V4EscalationPatchRoute extends object ? true : never,
] = [true, true, true, true, true, true, true, true, true, true, true];
void _typeCheckSentinel;

function ThemeProbe() {
  const { mode, preference, colors, spacing, radius, typography, setPreference } = useTheme();
  const reducedMotion = useReducedMotion();

  return React.createElement(
    View,
    null,
    React.createElement(Text, { testID: "theme-mode" }, mode),
    React.createElement(Text, { testID: "theme-pref" }, preference),
    React.createElement(Text, { testID: "theme-primary" }, colors.brand.primary),
    React.createElement(Text, { testID: "theme-spacing" }, String(spacing.semantic.cardPadding)),
    React.createElement(Text, { testID: "theme-radius" }, String(radius.lg)),
    React.createElement(
      Text,
      { testID: "theme-min-width" },
      String(typography.numericRules.dynamicType.tabularMinWidthPx),
    ),
    React.createElement(Text, { testID: "theme-reduced" }, String(reducedMotion)),
    React.createElement(Text, { testID: "set-dark", onPress: () => setPreference("dark") }, "dark"),
    React.createElement(Text, { testID: "set-light", onPress: () => setPreference("light") }, "light"),
  );
}

function GlobalContextProbe() {
  const ctx = useGlobalContext();

  return React.createElement(
    View,
    null,
    React.createElement(Text, { testID: "ctx-scope" }, ctx.scope),
    React.createElement(Text, { testID: "ctx-period-end" }, ctx.periodEndDate ?? "NULL"),
    React.createElement(Text, { testID: "ctx-period-label" }, ctx.periodLabel),
    React.createElement(Text, { testID: "ctx-ticker" }, ctx.lastTicker),
    React.createElement(Text, { testID: "ctx-freshness" }, ctx.freshness?.bctc_snapshot_id ?? "NULL"),
    React.createElement(
      Text,
      { testID: "act-scope", onPress: () => ctx.setScope("SEPARATE") },
      "scope",
    ),
    React.createElement(
      Text,
      { testID: "act-period", onPress: () => ctx.setPeriod("2025-09-30", "Q3/25") },
      "period",
    ),
    React.createElement(
      Text,
      { testID: "act-ticker", onPress: () => ctx.setLastTicker(" fpt ") },
      "ticker",
    ),
  );
}

describe("Token sync pipeline & generated artifacts", () => {
  it("matches mobile/src/theme/tokens.json exact numeric and brand color values", () => {
    const tokensPath = path.join(REPO_ROOT, "mobile", "src", "theme", "tokens.json");
    const rawTokens = JSON.parse(fs.readFileSync(tokensPath, "utf8")) as TokensJson;

    expect(LIGHT_COLORS.brand.primary).toBe("#163a5f");
    expect(LIGHT_COLORS.brand.primary).toBe(rawTokens.color.light.brand.primary.$value);

    expect(DARK_COLORS.brand.primary).toBe("#1d4ed8");
    expect(DARK_COLORS.brand.primary).toBe(rawTokens.color.dark.brand.primary.$value);

    expect(TYPOGRAPHY.numericRules.dynamicType.tabularMinWidthPx).toBe(72);
    expect(TYPOGRAPHY.numericRules.dynamicType.tabularMinWidthPx).toBe(
      rawTokens.typography.numericRules.dynamicType.tabularMinWidthPx,
    );

    expect(TYPOGRAPHY.numericRules.dynamicType.tableCellMaxScale).toBe(1.35);
    expect(TYPOGRAPHY.numericRules.dynamicType.tableCellMaxScale).toBe(
      rawTokens.typography.numericRules.dynamicType.tableCellMaxScale,
    );

    expect(SPACING.semantic.gutterCompact375).toBe(12);
    expect(RADIUS.sheetTop).toBe(18);
  });

  it("passes sync-tokens.mjs --check with exit code 0 (zero drift)", () => {
    const scriptPath = path.join(MOBILE_ROOT, "scripts", "sync-tokens.mjs");
    expect(fs.existsSync(scriptPath)).toBe(true);
    expect(() =>
      execFileSync(process.execPath, [scriptPath, "--check"], { cwd: MOBILE_ROOT, stdio: "pipe" }),
    ).not.toThrow();
  });

  it("generates api.generated.ts declaring all Phase 0 mobile endpoints and roe_total_flag", () => {
    const apiGenPath = path.join(MOBILE_ROOT, "src", "types", "api.generated.ts");
    expect(fs.existsSync(apiGenPath)).toBe(true);
    const content = fs.readFileSync(apiGenPath, "utf8");

    expect(content).toContain('"/api/v3/auth/mobile/login"');
    expect(content).toContain('"/api/v3/auth/me/export"');
    expect(content).toContain('"/api/v3/alerts/devices"');
    expect(content).toContain('"/api/v3/workspace/handoff"');
    expect(content).toContain("roe_total_flag");
    expect(content).toContain('"/api/v4/agents/investigations"');
    expect(content).toContain('"/api/v4/agents/investigations/{run_id}"');
    expect(content).toContain('"/api/v4/agents/investigations/{run_id}/resume"');
    expect(content).toContain('"/api/v4/agents/escalations"');
    expect(content).toContain('"/api/v4/agents/escalations/{escalation_id}"');
  });
});

describe("ThemeProvider & GlobalContextProvider", () => {
  it("resolves Light/Dark/System modes and switches brand primary token", async () => {
    jest.spyOn(Appearance, "getColorScheme").mockReturnValue("light");

    const { getByTestId } = await render(
      React.createElement(ThemeProvider, null, React.createElement(ThemeProbe)),
    );

    expect(getByTestId("theme-pref").props.children).toBe("system");
    expect(getByTestId("theme-mode").props.children).toBe("light");
    expect(getByTestId("theme-primary").props.children).toBe("#163a5f");
    expect(getByTestId("theme-spacing").props.children).toBe("12");
    expect(getByTestId("theme-radius").props.children).toBe("8");
    expect(getByTestId("theme-min-width").props.children).toBe("72");
    expect(["true", "false"]).toContain(getByTestId("theme-reduced").props.children);

    await act(async () => {
      await fireEvent.press(getByTestId("set-dark"));
    });
    expect(getByTestId("theme-pref").props.children).toBe("dark");
    expect(getByTestId("theme-mode").props.children).toBe("dark");
    expect(getByTestId("theme-primary").props.children).toBe("#1d4ed8");

    await act(async () => {
      await fireEvent.press(getByTestId("set-light"));
    });
    expect(getByTestId("theme-mode").props.children).toBe("light");
    expect(getByTestId("theme-primary").props.children).toBe("#163a5f");
  });

  it("provides GlobalContext defaults (DGC, CONSOLIDATED) and updates scope, period, and lastTicker", async () => {
    const { getByTestId } = await render(
      React.createElement(GlobalContextProvider, null, React.createElement(GlobalContextProbe)),
    );

    expect(getByTestId("ctx-scope").props.children).toBe("CONSOLIDATED");
    expect(getByTestId("ctx-period-end").props.children).toBe("NULL");
    expect(getByTestId("ctx-ticker").props.children).toBe("DGC");
    expect(getByTestId("ctx-freshness").props.children).toBe("NULL");

    await act(async () => {
      await fireEvent.press(getByTestId("act-scope"));
      await fireEvent.press(getByTestId("act-period"));
      await fireEvent.press(getByTestId("act-ticker"));
    });

    expect(getByTestId("ctx-scope").props.children).toBe("SEPARATE");
    expect(getByTestId("ctx-period-end").props.children).toBe("2025-09-30");
    expect(getByTestId("ctx-period-label").props.children).toBe("Q3/25");
    expect(getByTestId("ctx-ticker").props.children).toBe("FPT");
  });
});

describe("Clean VN regulatory compliance module", () => {
  it("exposes strictly the 2 live PDPL ConsentPurpose values with zero stale LLM wording", () => {
    const keys = Object.keys(PDPL_PURPOSES_VI).sort();
    expect(keys).toEqual(["ACCOUNT_CORE", "ALERT_NOTIFICATIONS"]);

    const serialized = JSON.stringify(PDPL_PURPOSES_VI).toLowerCase();
    expect(serialized).not.toContain("llm");
    expect(serialized).not.toContain("rag");
    expect(serialized).not.toContain("xuyên biên giới");

    expect(RISK_TIER_LEGAL_LABEL_VI).toBe("Nhóm cảnh báo rủi ro tài chính định lượng (R1–R5)");
    expect(COMPLIANCE_DISCLAIMER_VI).toContain("88/2014/NĐ-CP");
    expect(COMPLIANCE_DISCLAIMER_VI).toContain("56/2024/QH15");
    expect(COMPLIANCE_LAW_REFERENCES_VI.length).toBe(3);
  });

  it("renders 'N/A · VCSH âm' strictly when flag is a negative-equity/denominator flag (zero math, D14)", () => {
    expect(formatNegativeEquityLabel("NEGATIVE_OR_ZERO_EQUITY")).toBe("N/A · VCSH âm");
    expect(formatNegativeEquityLabel("NEGATIVE_EQUITY")).toBe("N/A · VCSH âm");
    expect(formatNegativeEquityLabel("NEGATIVE_DENOMINATOR")).toBe("N/A · VCSH âm");
    expect(formatNegativeEquityLabel("OK")).toBeNull();
    expect(formatNegativeEquityLabel("VALID")).toBeNull();
    expect(formatNegativeEquityLabel("MISSING_INPUT")).toBeNull();
    expect(formatNegativeEquityLabel(null)).toBeNull();
    expect(formatNegativeEquityLabel(undefined)).toBeNull();
  });

  it("computes isTt99BridgeActive strictly from backend taxonomy/row/status fields (never calendar year)", () => {
    // 2026 & 2027 dates with uniform VAS_TT200_2014 MUST NOT trigger TT99 bridge
    expect(
      isTt99BridgeActive(
        [
          { period_end_date: "2026-03-31", fiscal_year: 2026, taxonomy_version: "VAS_TT200_2014" },
          { period_end_date: "2027-03-31", fiscal_year: 2027, taxonomy_version: "VAS_TT200_2014" },
        ],
        [{ comparable_across_taxonomy: true }],
        "VALID",
      ),
    ).toBe(false);

    // Mixed taxonomy across periods MUST trigger TT99 bridge even on pre-2026 dates
    expect(
      isTt99BridgeActive([
        { period_end_date: "2024-12-31", fiscal_year: 2024, taxonomy_version: "VAS_TT200_2014" },
        { period_end_date: "2025-03-31", fiscal_year: 2025, taxonomy_version: "VAS_TT99_2025" },
      ]),
    ).toBe(true);

    // Row comparable_across_taxonomy === false MUST trigger TT99 bridge
    expect(
      isTt99BridgeActive(
        [{ period_end_date: "2025-03-31", taxonomy_version: "VAS_TT200_2014" }],
        [{ comparable_across_taxonomy: false }],
      ),
    ).toBe(true);

    // statusFlag === "MIXED_TAXONOMY" MUST trigger TT99 bridge
    expect(isTt99BridgeActive([], [], "MIXED_TAXONOMY")).toBe(true);
  });

  it("sanitizes internal leaks and restricted phrases without clobbering VN dates or laws", () => {
    expect(sanitizeTextVi("  Báo cáo   tài chính Q3/2025  ")).toBe("Báo cáo tài chính Q3/2025");
    expect(sanitizeTextVi("Kỳ 31/12/2025 · Thông tư 99/2025/TT-BTC")).toBe(
      "Kỳ 31/12/2025 · Thông tư 99/2025/TT-BTC",
    );
    expect(sanitizeTextVi(COMPLIANCE_DISCLAIMER_VI)).toBe(COMPLIANCE_DISCLAIMER_VI);
    expect(sanitizeTextVi("Trạng thái is_active bình thường")).toBe(
      "Trạng thái is_active bình thường",
    );

    expect(sanitizeTextVi("/Users/dev/finintel/snap.parquet")).toBe(
      "Thông tin chỉ mang tính tham khảo phân tích định lượng.",
    );
    expect(sanitizeTextVi("Traceback /src/finintel/api.py")).toBe(
      "Thông tin chỉ mang tính tham khảo phân tích định lượng.",
    );
    expect(sanitizeTextVi("Traceback: C:\\finintel\\data\\snap.parquet", "Lỗi hệ thống")).toBe(
      "Lỗi hệ thống",
    );
    const dynamicRestricted = [
      ["X\u1ebfp", "h\u1ea1ng", "t\u00edn", "nhi\u1ec7m"].join(" "),
      "R4",
    ].join(" ");
    const cleaned = sanitizeTextVi(dynamicRestricted, "Cảnh báo định lượng");
    expect(cleaned).not.toMatch(/t\u00edn\s+nhi\u1ec7m/i);
  });
});
