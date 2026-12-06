import React from "react";
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import type { IssuerItem } from "@/api/queries/meta-and-issuers";
import type { SuggestedPeerItem } from "@/api/queries/company";
import {
  MAX_COMPARE_TICKERS,
  type CompareCompanyBundle,
} from "@/api/queries/pro-analytics";
import { formatNegativeEquityLabel, sanitizeTextVi } from "@/compliance/legal";
import { resolveRiskTierMeta } from "@/components/risk-tier-badge";
import {
  Button,
  CloseIcon,
  RiskTierBadge,
  ShieldLockIcon,
} from "@/components";
import {
  isExcludedCorporateEntity,
  selectActiveRedFlags,
  selectLatestMlScore,
  selectLatestRatioRow,
} from "@/screens/company/company-dossier-utils";
import { useTheme } from "@/theme/theme-context";
import {
  TABULAR_NUMS_STYLE,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentVi,
} from "@/utils/format-vn";

export type CompareMetricId =
  | "risk_tier"
  | "calibrated_distress_prob"
  | "altman_z_double_prime"
  | "beneish_m8_score"
  | "piotroski_f_score"
  | "roe_total"
  | "roa"
  | "gross_margin"
  | "ebit_margin"
  | "debt_to_equity"
  | "current_ratio"
  | "interest_coverage"
  | "red_flags";

export interface CompareMetricRow {
  readonly id: CompareMetricId;
  readonly label: string;
  readonly unitHint: string;
}

export const COMPARE_METRIC_ROWS: readonly CompareMetricRow[] = [
  { id: "risk_tier", label: "Nhóm rủi ro (R1–R5)", unitHint: "Định lượng" },
  { id: "calibrated_distress_prob", label: "Xác suất khó khăn (PD)", unitHint: "%" },
  { id: "altman_z_double_prime", label: "Altman Z''", unitHint: "Điểm" },
  { id: "beneish_m8_score", label: "Beneish M-Score", unitHint: "Điểm" },
  { id: "piotroski_f_score", label: "Piotroski F-Score", unitHint: "Thang 9" },
  { id: "roe_total", label: "ROE Tổng", unitHint: "%" },
  { id: "roa", label: "ROA", unitHint: "%" },
  { id: "gross_margin", label: "Biên lợi nhuận gộp", unitHint: "%" },
  { id: "ebit_margin", label: "Biên EBIT", unitHint: "%" },
  { id: "debt_to_equity", label: "Nợ vay / VCSH", unitHint: "Lần" },
  { id: "current_ratio", label: "Thanh toán hiện hành", unitHint: "Lần" },
  { id: "interest_coverage", label: "Khả năng trả lãi (ICR)", unitHint: "Lần" },
  { id: "red_flags", label: "Số cờ đỏ cảnh báo", unitHint: "Cờ" },
];

function readFiniteField(
  row: Record<string, unknown> | null,
  field: string,
): number | null {
  if (!row) return null;
  const val = row[field];
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function readStringField(
  row: Record<string, unknown> | null,
  field: string,
): string | null {
  if (!row) return null;
  const val = row[field];
  return typeof val === "string" && val.trim().length > 0 ? val : null;
}

function resolveMetricNumber(
  bundle: CompareCompanyBundle,
  metricName: string,
  periodEndDate: string | null,
): number | null {
  const latestRow = selectLatestRatioRow(
    bundle.profileQuery.data?.ratios_table,
    periodEndDate,
  );
  const fromRow = readFiniteField(latestRow, metricName);
  if (fromRow !== null) return fromRow;

  const summaryItem = bundle.summaryQuery.data?.items.find(
    (item) => item.metric_name === metricName,
  );
  return typeof summaryItem?.company_value === "number" &&
    Number.isFinite(summaryItem.company_value)
    ? summaryItem.company_value
    : null;
}

export function formatCompareCellText(
  rowId: CompareMetricId,
  bundle: CompareCompanyBundle,
  periodEndDate: string | null,
): string {
  const profile = bundle.profileQuery.data;
  if (isExcludedCorporateEntity(bundle.ticker, profile)) {
    return "Ngoài phạm vi";
  }
  if (!profile) {
    return bundle.profileQuery.isLoading ? "…" : "—";
  }

  const latestMl = selectLatestMlScore(profile.ml_scores, periodEndDate);
  const latestRow = selectLatestRatioRow(profile.ratios_table, periodEndDate);

  switch (rowId) {
    case "risk_tier": {
      const meta = resolveRiskTierMeta(latestMl?.risk_tier);
      return meta.code === "—" ? "—" : `${meta.code} · ${meta.shortLabel}`;
    }
    case "calibrated_distress_prob":
      return formatPercentVi(latestMl?.calibrated_distress_prob, { decimals: 1 });
    case "altman_z_double_prime":
      return formatNumberVi(latestMl?.altman_z_double_prime, 2);
    case "beneish_m8_score":
      return formatNumberVi(latestMl?.beneish_m8_score, 2);
    case "piotroski_f_score":
      return typeof latestMl?.piotroski_f_score === "number" &&
        Number.isFinite(latestMl.piotroski_f_score)
        ? `${formatIntegerVi(latestMl.piotroski_f_score)}/9`
        : "—";
    case "roe_total": {
      const negLabel = formatNegativeEquityLabel(
        readStringField(latestRow, "roe_total_flag"),
      );
      if (negLabel) return negLabel;
      return formatPercentVi(
        resolveMetricNumber(bundle, "roe_total", periodEndDate),
        { decimals: 1 },
      );
    }
    case "roa":
      return formatPercentVi(
        resolveMetricNumber(bundle, "roa", periodEndDate),
        { decimals: 1 },
      );
    case "gross_margin":
      return formatPercentVi(
        resolveMetricNumber(bundle, "gross_margin", periodEndDate),
        { decimals: 1 },
      );
    case "ebit_margin":
      return formatPercentVi(
        resolveMetricNumber(bundle, "ebit_margin", periodEndDate),
        { decimals: 1 },
      );
    case "debt_to_equity": {
      const negLabel = formatNegativeEquityLabel(
        readStringField(latestRow, "debt_to_equity_flag"),
      );
      if (negLabel) return negLabel;
      return formatMultipleVi(
        resolveMetricNumber(bundle, "debt_to_equity", periodEndDate),
        2,
      );
    }
    case "current_ratio":
      return formatMultipleVi(
        resolveMetricNumber(bundle, "current_ratio", periodEndDate),
        2,
      );
    case "interest_coverage":
      return formatMultipleVi(
        resolveMetricNumber(bundle, "interest_coverage", periodEndDate),
        2,
      );
    case "red_flags": {
      const activeCount = selectActiveRedFlags(profile.red_flags, periodEndDate).length;
      return `${formatIntegerVi(activeCount)} cờ`;
    }
  }
}

export function renderCompareCellNode(
  rowId: CompareMetricId,
  bundle: CompareCompanyBundle,
  periodEndDate: string | null,
): React.ReactNode {
  const profile = bundle.profileQuery.data;
  if (isExcludedCorporateEntity(bundle.ticker, profile)) {
    return "Ngoài phạm vi";
  }
  if (rowId === "risk_tier" && profile) {
    const latestMl = selectLatestMlScore(profile.ml_scores, periodEndDate);
    return <RiskTierBadge tier={latestMl?.risk_tier} compact />;
  }
  return formatCompareCellText(rowId, bundle, periodEndDate);
}

export function ExcludedIssuersNotice({
  excludedTickers,
}: {
  readonly excludedTickers: readonly string[];
}): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();
  if (excludedTickers.length === 0) return null;

  return (
    <View
      testID="s19-excluded-notice"
      accessibilityRole="alert"
      style={[
        styles.noticeBox,
        {
          backgroundColor: colors.risk.midSoft,
          borderColor: colors.risk.mid,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing[2],
        },
      ]}
    >
      <ShieldLockIcon size={18} color={colors.risk.mid} />
      <View style={styles.flexOne}>
        <Text
          style={{
            color: colors.risk.mid,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.label.fontSize,
            fontWeight: "700",
          }}
        >
          {`${excludedTickers.join(", ")} thuộc nhóm định chế tài chính`}
        </Text>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
            marginTop: 2,
          }}
        >
          Ngân hàng, Chứng khoán và Bảo hiểm được loại trừ khỏi bộ tỷ số VAS phi tài chính để tránh sai lệch cấu trúc báo cáo.
        </Text>
      </View>
    </View>
  );
}

export function CompareSelectionCard({
  selectedTickers,
  tickerInput,
  onChangeTickerInput,
  onAddTicker,
  onRemoveTicker,
  onOpenCompany,
  searchResults,
  suggestedPeers,
}: {
  readonly selectedTickers: readonly string[];
  readonly tickerInput: string;
  readonly onChangeTickerInput: (next: string) => void;
  readonly onAddTicker: (ticker: string) => void;
  readonly onRemoveTicker: (ticker: string) => void;
  readonly onOpenCompany: (ticker: string) => void;
  readonly searchResults: readonly IssuerItem[];
  readonly suggestedPeers: readonly SuggestedPeerItem[];
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  const availablePeers = suggestedPeers.filter(
    (peer) => !selectedTickers.includes(peer.ticker),
  );

  return (
    <View
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[3],
          gap: spacing["2_5"],
        },
      ]}
    >
      <View style={[styles.headerRow, { gap: spacing[2] }]}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            fontWeight: "700",
            flex: 1,
          }}
        >
          Danh sách đối chiếu (2–5 mã)
        </Text>
        <Text
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "700",
            },
          ]}
        >
          {`${selectedTickers.length}/${MAX_COMPARE_TICKERS}`}
        </Text>
      </View>

      {selectedTickers.length > 0 ? (
        <View testID="s19-selected-tickers" style={[styles.chipsWrap, { gap: spacing["1_5"] }]}>
          {selectedTickers.map((ticker) => (
            <View
              key={ticker}
              testID={`s19-chip-${ticker}`}
              style={[
                styles.tickerChip,
                {
                  backgroundColor: colors.brand.accentSoft,
                  borderColor: colors.brand.accentInk,
                  borderRadius: radius.pill,
                  paddingLeft: spacing["2_5"],
                  paddingRight: spacing["1_5"],
                  gap: spacing[1],
                },
              ]}
            >
              <Pressable
                onPress={() => onOpenCompany(ticker)}
                accessibilityRole="button"
                accessibilityLabel={`Mở hồ sơ ${ticker}`}
                style={styles.chipLabelBtn}
              >
                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.brand.accentInk,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.label.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {ticker}
                </Text>
              </Pressable>
              <Pressable
                testID={`s19-remove-${ticker}`}
                onPress={() => onRemoveTicker(ticker)}
                hitSlop={10}
                accessibilityRole="button"
                accessibilityLabel={`Xóa ${ticker} khỏi danh sách so sánh`}
                style={styles.chipRemoveBtn}
              >
                <CloseIcon size={14} color={colors.brand.accentInk} />
              </Pressable>
            </View>
          ))}
        </View>
      ) : null}

      <View style={[styles.addRow, { gap: spacing[2] }]}>
        <TextInput
          testID="s19-add-ticker-input"
          value={tickerInput}
          onChangeText={onChangeTickerInput}
          onSubmitEditing={() => onAddTicker(tickerInput)}
          placeholder="Nhập mã CK (VD: FPT, MWG)"
          placeholderTextColor={colors.ink.subtle}
          autoCapitalize="characters"
          autoCorrect={false}
          returnKeyType="done"
          accessibilityLabel="Nhập mã chứng khoán để thêm vào bảng so sánh"
          style={[
            styles.addInput,
            TABULAR_NUMS_STYLE,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.strong,
              borderRadius: radius.md,
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              paddingHorizontal: spacing[3],
            },
          ]}
        />
        <Button
          testID="s19-add-ticker-btn"
          title="Thêm"
          variant="primary"
          size="md"
          disabled={!tickerInput.trim()}
          onPress={() => onAddTicker(tickerInput)}
        />
      </View>

      {tickerInput.trim().length > 0 && searchResults.length > 0 ? (
        <ScrollView
          horizontal
          keyboardShouldPersistTaps="handled"
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={{ gap: spacing["1_5"] }}
        >
          {searchResults
            .filter((item) => !selectedTickers.includes(item.ticker))
            .slice(0, 6)
            .map((item) => (
              <Pressable
                key={item.issuer_id || item.ticker}
                testID={`s19-search-add-${item.ticker}`}
                onPress={() => onAddTicker(item.ticker)}
                accessibilityRole="button"
                accessibilityLabel={`Thêm ${item.ticker} vào bảng so sánh`}
                style={[
                  styles.peerChip,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.strong,
                    borderRadius: radius.md,
                    paddingHorizontal: spacing["2_5"],
                    paddingVertical: spacing["1_5"],
                  },
                ]}
              >
                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.brand.accentInk,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {`+ ${item.ticker}`}
                </Text>
              </Pressable>
            ))}
        </ScrollView>
      ) : null}

      {availablePeers.length > 0 ? (
        <View testID="s19-suggested-peers" style={{ gap: spacing["1_5"] }}>
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              fontWeight: "600",
            }}
          >
            Doanh nghiệp cùng ngành gợi ý
          </Text>
          <ScrollView
            horizontal
            keyboardShouldPersistTaps="handled"
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={{ gap: spacing["1_5"] }}
          >
            {availablePeers.slice(0, 6).map((peer) => (
              <Pressable
                key={peer.issuer_id || peer.ticker}
                testID={`s19-peer-add-${peer.ticker}`}
                onPress={() => onAddTicker(peer.ticker)}
                accessibilityRole="button"
                accessibilityLabel={`Thêm ${peer.ticker} (${sanitizeTextVi(peer.company_name_vn, peer.ticker)}) vào so sánh`}
                style={({ pressed }) => [
                  styles.peerChip,
                  {
                    backgroundColor: pressed
                      ? colors.surface.surfaceHover
                      : colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                    paddingHorizontal: spacing["2_5"],
                    paddingVertical: spacing["1_5"],
                    gap: 4,
                  },
                ]}
              >
                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.brand.accentInk,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: "700",
                    },
                  ]}
                >
                  {`+ ${peer.ticker}`}
                </Text>
                <Text
                  numberOfLines={1}
                  style={{
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    maxWidth: 110,
                  }}
                >
                  {sanitizeTextVi(peer.company_name_vn, peer.ticker)}
                </Text>
              </Pressable>
            ))}
          </ScrollView>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  headerRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  chipsWrap: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  tickerChip: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: 34,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  chipLabelBtn: {
    minHeight: 32,
    justifyContent: "center",
  },
  chipRemoveBtn: {
    width: 24,
    height: 24,
    alignItems: "center",
    justifyContent: "center",
  },
  addRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  addInput: {
    flex: 1,
    minHeight: 44,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  peerChip: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: 34,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  noticeBox: {
    flexDirection: "row",
    alignItems: "flex-start",
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
