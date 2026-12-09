import React, { useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import {
  computeStressScenarioDiff,
  type ResolvedStressUiShocks,
  type StressIssuerDiffStatus,
  type StressIssuerItem,
  type StressSimulationScope,
  type StressTestResponse,
} from "@/api/queries/pro-analytics";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  AlertTriangleIcon,
  Button,
  ChevronRightIcon,
  SegmentedTabs,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import {
  MINUS_SIGN,
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentPointsVi,
  formatPercentVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

export interface PinnedScenarioA {
  readonly label: string;
  readonly shocks: ResolvedStressUiShocks;
  readonly response: StressTestResponse;
}

type DiffSubTab = "sectors" | "issuers";

const DIFF_SUB_TABS: readonly TabOption<DiffSubTab>[] = [
  { key: "sectors", label: "Chênh lệch ngành", testID: "s20-diff-tab-sectors" },
  { key: "issuers", label: "Biến động DN", testID: "s20-diff-tab-issuers" },
];

function formatSignedBillionsVi(deltaVnd: number): string {
  if (!Number.isFinite(deltaVnd)) return "—";
  const billions = deltaVnd / 1_000_000_000;
  if (Math.abs(billions) < 0.05) return "0,0 tỷ";
  const absFormatted = formatNumberVi(Math.abs(billions), Math.abs(billions) >= 100 ? 0 : 1);
  return billions < 0 ? `${MINUS_SIGN}${absFormatted} tỷ` : `+${absFormatted} tỷ`;
}

function formatSignedIntVi(delta: number): string {
  if (!Number.isFinite(delta) || Math.round(delta) === 0) return "0";
  return delta > 0 ? `+${formatIntegerVi(delta)}` : formatIntegerVi(delta);
}

export function Bulkhead503Banner({
  onRetry,
  retrying,
}: {
  readonly onRetry: () => void;
  readonly retrying: boolean;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  return (
    <View
      testID="s20-bulkhead-503-banner"
      accessibilityRole="alert"
      style={[
        styles.bannerCard,
        { backgroundColor: colors.risk.midSoft, borderColor: colors.risk.mid, borderRadius: radius.md, padding: spacing[3], gap: spacing[2] },
      ]}
    >
      <View style={[styles.bannerRow, { gap: spacing[2] }]}>
        <AlertTriangleIcon size={18} color={colors.risk.mid} />
        <View style={styles.flexOne}>
          <Text style={{ color: colors.risk.mid, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }}>
            Máy chủ mô phỏng đang quá tải
          </Text>
          <Text selectable style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, lineHeight: typography.scale.bodyCompact.lineHeight, marginTop: 2 }}>
            Hàng đợi tính toán stress-test đã đầy tạm thời. Các kết quả gần nhất vẫn được giữ nguyên; vui lòng thử lại sau giây lát.
          </Text>
        </View>
      </View>
      <Button testID="s20-bulkhead-503-retry" title="Thử chạy lại mô phỏng" variant="secondary" size="sm" loading={retrying} onPress={onRetry} />
    </View>
  );
}

export function StressImpactSummaryStrip({
  result,
  isFetching,
  simScope,
  companyTicker,
  pinnedA,
  onPinA,
  onUnpinA,
}: {
  readonly result: StressTestResponse;
  readonly isFetching: boolean;
  readonly simScope: StressSimulationScope;
  readonly companyTicker: string | null;
  readonly pinnedA: PinnedScenarioA | null;
  readonly onPinA: () => void;
  readonly onUnpinA: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const deltaDar = result.stressed_debt_at_risk_pct - result.baseline_debt_at_risk_pct;
  const newlyCount = result.total_newly_distressed ?? result.newly_distressed_count;
  const stressedDebtVnd = result.total_debt_sum * result.stressed_debt_at_risk_pct;
  const isWorse = deltaDar > 0.001;
  const captionSize = typography.scale.caption.fontSize;

  const scopeTitle =
    simScope === "COMPANY" && companyTicker
      ? `Tác động: ${companyTicker}`
      : simScope === "WATCHLIST"
        ? "Tác động danh mục theo dõi"
        : "Tác động toàn thị trường";

  return (
    <View
      testID="s20-stress-summary"
      style={[
        styles.surfaceCard,
        { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, padding: spacing[3], gap: spacing[2] },
      ]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <View style={styles.flexOne}>
          <Text style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }}>
            {scopeTitle}
          </Text>
          <Text style={[TABULAR_NUMS_STYLE, { color: isFetching ? colors.brand.accentInk : colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "600" }]}>
            {isFetching ? "Đang tính lại..." : `${formatIntegerVi(result.total_issuers_evaluated)} DN đánh giá`}
          </Text>
        </View>
        {pinnedA ? (
          <View style={[styles.pinActionsRow, { gap: spacing["1_5"] }]}>
            <Pressable
              testID="s20-update-scenario-a-btn"
              onPress={onPinA}
              accessibilityRole="button"
              accessibilityLabel="Cập nhật Kịch bản A bằng kết quả hiện tại"
              style={({ pressed }) => [
                styles.pinPill,
                { backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft, borderColor: colors.brand.accentInk, borderRadius: radius.pill, paddingHorizontal: spacing["2_5"] },
              ]}
            >
              <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
                Cập nhật A
              </Text>
            </Pressable>
            <Pressable
              testID="s20-unpin-scenario-a-btn-top"
              onPress={onUnpinA}
              accessibilityRole="button"
              accessibilityLabel="Bỏ ghim Kịch bản A"
              style={({ pressed }) => [
                styles.pinPill,
                { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.pill, paddingHorizontal: spacing[2] },
              ]}
            >
              <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "600" }}>
                Bỏ A
              </Text>
            </Pressable>
          </View>
        ) : (
          <Pressable
            testID="s20-pin-scenario-a-btn"
            onPress={onPinA}
            accessibilityRole="button"
            accessibilityLabel="Ghim kết quả hiện tại làm Kịch bản A"
            style={({ pressed }) => [
              styles.pinPill,
              { backgroundColor: pressed ? colors.surface.surfaceHover : colors.brand.accentSoft, borderColor: colors.brand.accentInk, borderRadius: radius.pill, paddingHorizontal: spacing[3] },
            ]}
          >
            <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "700" }}>
              Ghim A
            </Text>
          </Pressable>
        )}
      </View>

      <View style={[styles.heroRow, { borderTopColor: colors.border.default, paddingTop: spacing[2], gap: spacing[3] }]}>
        <View style={styles.flexOne}>
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize }}>
            Nợ rủi ro sau sốc
          </Text>
          <View style={[styles.heroValueRow, { gap: spacing["1_5"] }]}>
            <Text
              selectable
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: isWorse ? colors.risk.high : colors.risk.low,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.displayKpi.fontSize,
                  lineHeight: typography.scale.displayKpi.lineHeight,
                  fontWeight: "700",
                },
              ]}
            >
              {formatPercentVi(result.stressed_debt_at_risk_pct, { decimals: 1 })}
            </Text>
            <View style={[styles.deltaBadge, { backgroundColor: isWorse ? colors.risk.highSoft : colors.risk.lowSoft, borderRadius: radius.sm, paddingHorizontal: spacing["1_5"], paddingVertical: 2 }]}>
              <Text style={[TABULAR_NUMS_STYLE, { color: isWorse ? colors.risk.high : colors.risk.low, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
                {formatPercentPointsVi(deltaDar, 1)}
              </Text>
            </View>
          </View>
          <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize }]}>
            {`Cơ sở ${formatPercentVi(result.baseline_debt_at_risk_pct, { decimals: 1 })} → Sốc ${formatPercentVi(result.stressed_debt_at_risk_pct, { decimals: 1 })}`}
          </Text>
        </View>

        <View style={[styles.heroRightCol, { borderLeftColor: colors.border.default, paddingLeft: spacing[3], gap: spacing[1] }]}>
          <View>
            <Text style={{ color: colors.ink.subtle, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, textAlign: "right" }}>
              Nợ rủi ro (tỷ)
            </Text>
            <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.body.fontSize, fontWeight: "700", textAlign: "right" }]}>
              {formatVndBillionsVi(stressedDebtVnd, { decimals: 0, zeroAsZero: true, withUnit: true })}
            </Text>
          </View>
          <View>
            <Text style={{ color: colors.ink.subtle, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, textAlign: "right" }}>
              Mới ICR &lt; 1
            </Text>
            <Text selectable style={[TABULAR_NUMS_STYLE, { color: newlyCount > 0 ? colors.risk.high : colors.risk.low, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.body.fontSize, fontWeight: "700", textAlign: "right" }]}>
              {`${formatIntegerVi(newlyCount)} DN`}
            </Text>
          </View>
        </View>
      </View>

      <View style={[styles.metaStrip, { borderTopColor: colors.border.default, paddingTop: spacing["1_5"], gap: spacing[2] }]}>
        <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize }]}>
          {`Tổng nợ: ${formatVndBillionsVi(result.total_debt_sum, { decimals: 0, zeroAsZero: true, withUnit: true })}`}
        </Text>
        <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize }]}>
          {`Công bố FX: ${formatIntegerVi(result.fx_disclosed_issuers_count)} DN`}
        </Text>
      </View>
    </View>
  );
}

export function SingleCompanyImpactCard({
  item,
  onOpenCompany,
}: {
  readonly item: StressIssuerItem;
  readonly onOpenCompany: (ticker: string) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const captionSize = typography.scale.caption.fontSize;
  const stressedIcr = item.stressed_interest_coverage ?? null;
  const hasIcr = stressedIcr !== null && Number.isFinite(stressedIcr);
  const isAtRisk = hasIcr && stressedIcr < 1;

  const rows: readonly { readonly label: string; readonly before: string; readonly after: string; readonly warn?: boolean }[] = [
    {
      label: "ICR vs ngưỡng 1,0×",
      before: formatMultipleVi(item.interest_coverage, 2),
      after: hasIcr
        ? `${formatMultipleVi(stressedIcr, 2)} (${isAtRisk ? "< 1,0×" : "≥ 1,0×"})`
        : "Không đủ dữ liệu (N/A)",
      warn: isAtRisk,
    },
    {
      label: "EBIT TTM",
      before: formatVndBillionsVi(item.ebit_ttm, { decimals: 1, zeroAsZero: true, withUnit: true }),
      after: formatVndBillionsVi(item.stressed_ebit_ttm, { decimals: 1, zeroAsZero: true, withUnit: true }),
      warn: (item.stressed_ebit_ttm ?? 0) < 0,
    },
    {
      label: "CFO TTM",
      before: formatVndBillionsVi(item.cfo_ttm, { decimals: 1, zeroAsZero: true, withUnit: true }),
      after: formatVndBillionsVi(item.stressed_cfo_ttm, { decimals: 1, zeroAsZero: true, withUnit: true }),
      warn: (item.stressed_cfo_ttm ?? 0) < 0,
    },
    {
      label: "Tác động tỷ giá FX",
      before: item.fx_coverage_status === "REPORTED" ? "Có công bố" : "Chưa công bố",
      after:
        item.fx_coverage_status === "REPORTED"
          ? formatVndBillionsVi(item.fx_revaluation_loss_vnd, { decimals: 1, zeroAsZero: true, withUnit: true })
          : "N/A",
      warn: typeof item.fx_revaluation_loss_vnd === "number" && item.fx_revaluation_loss_vnd > 0,
    },
  ];

  return (
    <View
      testID="s20-single-company-impact"
      style={[styles.surfaceCard, { backgroundColor: colors.surface.surface, borderColor: colors.border.default, borderRadius: radius.lg, overflow: "hidden" }]}
    >
      <Pressable
        onPress={() => onOpenCompany(item.ticker)}
        accessibilityRole="button"
        accessibilityLabel={`Mở hồ sơ doanh nghiệp ${item.ticker}`}
        style={({ pressed }) => [
          styles.headerRow,
          { backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted, borderBottomColor: colors.border.default, borderBottomWidth: StyleSheet.hairlineWidth, paddingHorizontal: spacing[3], paddingVertical: spacing[2], gap: spacing[2] },
        ]}
      >
        <Text style={[TABULAR_NUMS_STYLE, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }]}>
          {item.ticker}
        </Text>
        <Text numberOfLines={1} style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, fontWeight: "600", flex: 1 }}>
          {sanitizeTextVi(item.company_name_vn, item.ticker)}
        </Text>
        <ChevronRightIcon size={16} color={colors.ink.subtle} />
      </Pressable>

      {rows.map((r, idx) => (
        <View
          key={r.label}
          style={[
            styles.singleRow,
            {
              paddingHorizontal: spacing[3],
              paddingVertical: spacing[2],
              borderBottomColor: colors.border.default,
              borderBottomWidth: idx === rows.length - 1 ? 0 : StyleSheet.hairlineWidth,
            },
          ]}
        >
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, flex: 1 }}>
            {r.label}
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize }]}>
            {`${r.before} → `}
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, { color: r.warn ? colors.risk.high : colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
            {r.after}
          </Text>
        </View>
      ))}
    </View>
  );
}

export function ScenarioCompareCard({
  pinnedA,
  currentB,
  currentShocks,
  selectedSectorCode,
  onUpdateA,
  onUnpin,
  onPressTicker,
}: {
  readonly pinnedA: PinnedScenarioA;
  readonly currentB: StressTestResponse;
  readonly currentShocks: ResolvedStressUiShocks;
  readonly selectedSectorCode: string | null;
  readonly onUpdateA: () => void;
  readonly onUnpin: () => void;
  readonly onPressTicker: (ticker: string) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [diffTab, setDiffTab] = useState<DiffSubTab>("sectors");
  const diff = useMemo(() => computeStressScenarioDiff(pinnedA.response, currentB), [currentB, pinnedA.response]);
  const captionSize = typography.scale.caption.fontSize;

  const filteredSectors = useMemo(
    () => (selectedSectorCode ? diff.sectorDeltas.filter((s) => s.icbCodeLevel2 === selectedSectorCode) : diff.sectorDeltas),
    [diff.sectorDeltas, selectedSectorCode],
  );
  const filteredIssuers = useMemo(
    () => (selectedSectorCode ? diff.issuerDeltas.filter((i) => i.icbCodeLevel2 === selectedSectorCode) : diff.issuerDeltas),
    [diff.issuerDeltas, selectedSectorCode],
  );

  const darColor = diff.debtAtRiskPctDelta > 0.0005 ? colors.risk.high : diff.debtAtRiskPctDelta < -0.0005 ? colors.risk.low : colors.ink.muted;
  const newlyColor = diff.newlyDelta > 0 ? colors.risk.high : diff.newlyDelta < 0 ? colors.risk.low : colors.ink.muted;

  const statusMeta = (status: StressIssuerDiffStatus) => {
    if (status === "ADDED_IN_B") return { label: "Mới ở B", bg: colors.risk.highSoft, fg: colors.risk.high };
    if (status === "REMOVED_IN_B") return { label: "Thoát suy thoái", bg: colors.risk.lowSoft, fg: colors.risk.low };
    return { label: "Cả hai", bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  };

  return (
    <View
      testID="s20-scenario-diff-card"
      style={[styles.surfaceCard, { backgroundColor: colors.surface.surface, borderColor: colors.brand.accentInk, borderRadius: radius.lg, padding: spacing[3], gap: spacing[2] }]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <View style={styles.flexOne}>
          <Text style={{ color: colors.brand.accentInk, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }}>
            Đối chiếu Kịch bản A vs B
          </Text>
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, marginTop: 2 }}>
            {`A: DT ${pinnedA.shocks.revenuePct}% · LS ${pinnedA.shocks.interestRateBps} bps | B: DT ${currentShocks.revenuePct}% · LS ${currentShocks.interestRateBps} bps`}
          </Text>
        </View>
        <Button testID="s20-unpin-scenario-a-btn" title="Bỏ ghim A" variant="ghost" size="sm" onPress={onUnpin} />
      </View>

      {diff.scopeMismatch ? (
        <View style={[styles.mismatchBanner, { backgroundColor: colors.risk.midSoft, borderColor: colors.risk.mid, borderRadius: radius.md, padding: spacing[2], gap: spacing[2] }]}>
          <Text style={{ color: colors.risk.mid, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, flex: 1 }}>
            Kịch bản A và B khác phạm vi hoặc số lượng DN đánh giá.
          </Text>
          <Button title="Đồng bộ A" variant="secondary" size="sm" onPress={onUpdateA} />
        </View>
      ) : null}

      <View style={[styles.diffTable, { backgroundColor: colors.surface.surfaceMuted, borderColor: colors.border.default, borderRadius: radius.md, padding: spacing["2_5"], gap: spacing["1_5"] }]}>
        <View style={styles.diffRow}>
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, flex: 1 }}>
            Nợ rủi ro (A → B)
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "600" }]}>
            {`${formatPercentVi(diff.debtAtRiskPctA, { decimals: 1 })} → ${formatPercentVi(diff.debtAtRiskPctB, { decimals: 1 })}`}
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, { color: darColor, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700", minWidth: 78, textAlign: "right" }]}>
            {formatPercentPointsVi(diff.debtAtRiskPctDelta, 1)}
          </Text>
        </View>
        <View style={styles.diffRow}>
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, flex: 1 }}>
            Chênh lệch nợ rủi ro (B − A)
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, { color: darColor, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
            {formatSignedBillionsVi(diff.debtAtRiskVndDelta)}
          </Text>
        </View>
        <View style={styles.diffRow}>
          <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, flex: 1 }}>
            DN mới vượt ngưỡng (A → B)
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "600" }]}>
            {`${formatIntegerVi(diff.newlyCountA)} → ${formatIntegerVi(diff.newlyCountB)} DN`}
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, { color: newlyColor, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700", minWidth: 78, textAlign: "right" }]}>
            {formatSignedIntVi(diff.newlyDelta)}
          </Text>
        </View>
      </View>

      <SegmentedTabs testID="s20-diff-tabs" options={DIFF_SUB_TABS} value={diffTab} onChange={setDiffTab} />

      {diffTab === "sectors" ? (
        <View style={{ borderTopColor: colors.border.default, borderTopWidth: StyleSheet.hairlineWidth }}>
          {filteredSectors.slice(0, 6).map((s, idx) => {
            const c = s.debtAtRiskPctDelta > 0.0005 ? colors.risk.high : s.debtAtRiskPctDelta < -0.0005 ? colors.risk.low : colors.ink.muted;
            return (
              <View
                key={s.icbCodeLevel2}
                style={[styles.singleRow, { paddingVertical: spacing["1_5"], borderBottomColor: colors.border.default, borderBottomWidth: idx === Math.min(5, filteredSectors.length - 1) ? 0 : StyleSheet.hairlineWidth }]}
              >
                <View style={styles.flexOne}>
                  <Text numberOfLines={1} style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, fontWeight: "600" }}>
                    {sanitizeTextVi(s.icbNameLevel2, s.icbCodeLevel2)}
                  </Text>
                  <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.tabLabel.fontSize }]}>
                    {`${formatPercentVi(s.debtAtRiskPctA, { decimals: 1 })} → ${formatPercentVi(s.debtAtRiskPctB, { decimals: 1 })} · DN mới ${s.newlyDistressedA}→${s.newlyDistressedB}`}
                  </Text>
                </View>
                <View style={{ alignItems: "flex-end" }}>
                  <Text style={[TABULAR_NUMS_STYLE, { color: c, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
                    {formatPercentPointsVi(s.debtAtRiskPctDelta, 1)}
                  </Text>
                  <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.tabLabel.fontSize }]}>
                    {formatSignedBillionsVi(s.debtAtRiskVndDelta)}
                  </Text>
                </View>
              </View>
            );
          })}
        </View>
      ) : filteredIssuers.length === 0 ? (
        <Text style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: captionSize, textAlign: "center", paddingVertical: spacing[2] }}>
          Không có khác biệt DN suy thoái mới giữa Kịch bản A và B.
        </Text>
      ) : (
        <View style={{ borderTopColor: colors.border.default, borderTopWidth: StyleSheet.hairlineWidth }}>
          {filteredIssuers.slice(0, 10).map((it, idx) => {
            const st = statusMeta(it.status);
            return (
              <Pressable
                key={it.ticker}
                testID={`s20-diff-issuer-${it.ticker}`}
                onPress={() => onPressTicker(it.ticker)}
                accessibilityRole="button"
                accessibilityLabel={`Mở hồ sơ ${it.ticker}: ${st.label}`}
                style={({ pressed }) => [
                  styles.singleRow,
                  {
                    backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                    paddingVertical: spacing["1_5"],
                    borderBottomColor: colors.border.default,
                    borderBottomWidth: idx === Math.min(9, filteredIssuers.length - 1) ? 0 : StyleSheet.hairlineWidth,
                    gap: spacing[2],
                  },
                ]}
              >
                <View style={styles.flexOne}>
                  <View style={[styles.headerRow, { justifyContent: "flex-start", gap: spacing["1_5"] }]}>
                    <Text style={[TABULAR_NUMS_STYLE, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.label.fontSize, fontWeight: "700" }]}>
                      {it.ticker}
                    </Text>
                    <View style={[styles.badge, { backgroundColor: st.bg, borderRadius: radius.sm, paddingHorizontal: spacing["1_5"], paddingVertical: 1 }]}>
                      <Text style={{ color: st.fg, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.tabLabel.fontSize, fontWeight: "700" }}>
                        {st.label}
                      </Text>
                    </View>
                  </View>
                  <Text numberOfLines={1} style={{ color: colors.ink.muted, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.tabLabel.fontSize }}>
                    {sanitizeTextVi(it.icbNameLevel2, "Ngành")}
                  </Text>
                </View>
                <Text style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "600" }]}>
                  {`ICR ${formatMultipleVi(it.icrA, 2)} → ${formatMultipleVi(it.icrB, 2)}`}
                </Text>
              </Pressable>
            );
          })}
        </View>
      )}
    </View>
  );
}

export function StressIssuerRowCard({
  item,
  pinnedScenarioA,
  isLast = false,
  onPressTicker,
}: {
  readonly item: StressIssuerItem;
  readonly pinnedScenarioA: PinnedScenarioA | null;
  readonly isLast?: boolean;
  readonly onPressTicker: (ticker: string) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const baseIcr = item.interest_coverage ?? null;
  const stressedIcr = item.stressed_interest_coverage ?? null;
  const scenarioAIcr =
    item.scenario_a_icr ?? (pinnedScenarioA ? pinnedScenarioA.response.issuer_icrs?.[item.ticker] ?? null : null);
  const deltaVsA =
    scenarioAIcr !== null && stressedIcr !== null && Number.isFinite(scenarioAIcr) && Number.isFinite(stressedIcr)
      ? stressedIcr - scenarioAIcr
      : null;

  const isNewlyDistressed = Boolean(item.newly_distressed_under_shock);
  const icrColor = stressedIcr !== null && stressedIcr < 1 ? colors.risk.high : isNewlyDistressed ? colors.risk.mid : colors.ink.primary;
  const captionSize = typography.scale.caption.fontSize;
  const fxText =
    item.fx_coverage_status === "REPORTED"
      ? formatVndBillionsVi(item.fx_revaluation_loss_vnd, { decimals: 1, zeroAsZero: true, withUnit: true })
      : "Chưa công bố";

  return (
    <Pressable
      testID={`s20-issuer-row-${item.ticker}`}
      onPress={() => onPressTicker(item.ticker)}
      accessibilityRole="button"
      accessibilityLabel={`Mở hồ sơ doanh nghiệp ${item.ticker}`}
      style={({ pressed }) => [
        styles.issuerRow,
        {
          backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
          borderBottomColor: colors.border.default,
          borderBottomWidth: isLast ? 0 : StyleSheet.hairlineWidth,
          paddingHorizontal: spacing[3],
          paddingVertical: spacing["2_5"],
          gap: spacing["1_5"],
        },
      ]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <Text style={[TABULAR_NUMS_STYLE, { color: colors.brand.accentInk, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.sectionTitle.fontSize, fontWeight: "700" }]}>
          {item.ticker}
        </Text>
        <Text numberOfLines={1} style={{ color: colors.ink.primary, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.bodyCompact.fontSize, fontWeight: "600", flex: 1 }}>
          {sanitizeTextVi(item.company_name_vn, item.ticker)}
        </Text>
        {isNewlyDistressed ? (
          <View style={[styles.badge, { backgroundColor: colors.risk.highSoft, borderRadius: radius.sm, paddingHorizontal: spacing["1_5"], paddingVertical: 2 }]}>
            <Text style={{ color: colors.risk.high, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.tabLabel.fontSize, fontWeight: "700" }}>
              Mới vượt ngưỡng
            </Text>
          </View>
        ) : null}
        <ChevronRightIcon size={15} color={colors.ink.subtle} />
      </View>

      <View style={[styles.metricsRow, { gap: spacing[2] }]}>
        <View style={styles.metricCell}>
          <Text style={{ color: colors.ink.subtle, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.tabLabel.fontSize }}>
            ICR cơ sở → sau sốc
          </Text>
          <Text selectable style={[TABULAR_NUMS_STYLE, { color: icrColor, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "700" }]}>
            {`${formatMultipleVi(baseIcr, 2)} → ${formatMultipleVi(stressedIcr, 2)}`}
          </Text>
        </View>

        {pinnedScenarioA ? (
          <View style={styles.metricCell}>
            <Text style={{ color: colors.ink.subtle, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.tabLabel.fontSize }}>
              ICR A / Δ(B−A)
            </Text>
            <Text
              selectable
              style={[
                TABULAR_NUMS_STYLE,
                { color: deltaVsA !== null && deltaVsA < 0 ? colors.risk.high : colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "600" },
              ]}
            >
              {`${formatMultipleVi(scenarioAIcr, 2)} (${deltaVsA !== null ? `${deltaVsA > 0 ? "+" : ""}${formatNumberVi(deltaVsA, 2)}×` : "—"})`}
            </Text>
          </View>
        ) : (
          <View style={styles.metricCell}>
            <Text style={{ color: colors.ink.subtle, fontFamily: typography.fontFamily.sansPrimary, fontSize: typography.scale.tabLabel.fontSize, textAlign: "right" }}>
              Tổng nợ
            </Text>
            <Text selectable style={[TABULAR_NUMS_STYLE, { color: colors.ink.primary, fontFamily: typography.fontFamily.monoPrimary, fontSize: captionSize, fontWeight: "600", textAlign: "right" }]}>
              {formatVndBillionsVi(item.total_debt, { decimals: 0, zeroAsZero: true, withUnit: true })}
            </Text>
          </View>
        )}
      </View>

      <View style={[styles.metricsRow, { gap: spacing[2] }]}>
        <Text numberOfLines={1} style={[TABULAR_NUMS_STYLE, styles.metricCell, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.tabLabel.fontSize }]}>
          {`EBIT: ${formatVndBillionsVi(item.ebit_ttm, { decimals: 0, zeroAsZero: true })}→${formatVndBillionsVi(item.stressed_ebit_ttm, { decimals: 0, zeroAsZero: true, withUnit: true })}`}
        </Text>
        <Text numberOfLines={1} style={[TABULAR_NUMS_STYLE, styles.metricCell, { color: colors.ink.muted, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.tabLabel.fontSize }]}>
          {`CFO: ${formatVndBillionsVi(item.cfo_ttm, { decimals: 0, zeroAsZero: true })}→${formatVndBillionsVi(item.stressed_cfo_ttm, { decimals: 0, zeroAsZero: true, withUnit: true })}`}
        </Text>
        <Text numberOfLines={1} style={[TABULAR_NUMS_STYLE, { color: colors.ink.subtle, fontFamily: typography.fontFamily.monoPrimary, fontSize: typography.scale.tabLabel.fontSize, textAlign: "right" }]}>
          {`FX: ${fxText}`}
        </Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  surfaceCard: { borderWidth: 1, borderCurve: "continuous" },
  bannerCard: { borderWidth: 1, borderCurve: "continuous" },
  bannerRow: { flexDirection: "row", alignItems: "flex-start" },
  headerRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  pinActionsRow: { flexDirection: "row", alignItems: "center" },
  pinPill: { minHeight: 30, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  heroRow: { flexDirection: "row", alignItems: "center", borderTopWidth: StyleSheet.hairlineWidth },
  heroValueRow: { flexDirection: "row", alignItems: "center", flexWrap: "wrap" },
  deltaBadge: { borderCurve: "continuous" },
  heroRightCol: { borderLeftWidth: StyleSheet.hairlineWidth, minWidth: 112 },
  metaStrip: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", borderTopWidth: StyleSheet.hairlineWidth },
  singleRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  mismatchBanner: { flexDirection: "row", alignItems: "center", borderWidth: 1, borderCurve: "continuous" },
  diffTable: { borderWidth: 1, borderCurve: "continuous" },
  diffRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  issuerRow: {},
  badge: { borderCurve: "continuous" },
  metricsRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  metricCell: { flex: 1, minWidth: 0 },
});
