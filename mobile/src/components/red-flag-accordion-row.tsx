import React, { useEffect, useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import Animated, {
  Easing,
  cancelAnimation,
  useAnimatedStyle,
  useSharedValue,
  withTiming,
} from "react-native-reanimated";

import type { RedFlagItem } from "@/api/queries/company";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  formatRedFlagCodeLabelVi,
  formatRedFlagEvidenceEntriesVi,
} from "@/compliance/ratio-lineage-catalog";
import { useReducedMotion, useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatDateVi } from "@/utils/format-vn";
import { ChevronDownIcon, FileCheckIcon } from "./icons";

const EASE_OUT = Easing.bezier(0.23, 1, 0.32, 1);

export interface RedFlagAccordionRowProps {
  readonly flag: RedFlagItem;
  readonly onInspectSource: (flag: RedFlagItem) => void;
  readonly defaultExpanded?: boolean;
  readonly testID?: string;
}

interface SeverityDisplay {
  readonly label: string;
  readonly tone: "high" | "mid" | "low";
}

function getSeverityDisplay(severity: string | null | undefined): SeverityDisplay {
  const upper = (severity ?? "").trim().toUpperCase();
  if (upper === "CRITICAL") {
    return { label: "Nghiêm trọng", tone: "high" };
  }
  if (upper === "HIGH") {
    return { label: "Mức cao", tone: "high" };
  }
  if (upper === "MEDIUM") {
    return { label: "Trung bình", tone: "mid" };
  }
  return { label: "Lưu ý", tone: "low" };
}

export function RedFlagAccordionRow({
  flag,
  onInspectSource,
  defaultExpanded = false,
  testID = "red-flag-accordion-row",
}: RedFlagAccordionRowProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const reducedMotion = useReducedMotion();
  const [expanded, setExpanded] = useState<boolean>(defaultExpanded);
  const chevronRotation = useSharedValue(defaultExpanded ? 180 : 0);

  useEffect(() => {
    const target = expanded ? 180 : 0;
    if (reducedMotion) {
      cancelAnimation(chevronRotation);
      chevronRotation.set(target);
      return;
    }
    chevronRotation.set(
      withTiming(target, {
        duration: 180,
        easing: EASE_OUT,
      }),
    );
  }, [chevronRotation, expanded, reducedMotion]);

  useEffect(() => {
    return () => {
      cancelAnimation(chevronRotation);
    };
  }, [chevronRotation]);

  const chevronAnimatedStyle = useAnimatedStyle(() => ({
    transform: [{ rotate: `${chevronRotation.get()}deg` }],
  }));

  const severityMeta = useMemo(() => getSeverityDisplay(flag.severity), [flag.severity]);
  const badgeColors = useMemo(() => {
    if (severityMeta.tone === "high") {
      return { bg: colors.risk.highSoft, fg: colors.risk.high };
    }
    if (severityMeta.tone === "mid") {
      return { bg: colors.risk.midSoft, fg: colors.risk.mid };
    }
    return { bg: colors.surface.surfaceMuted, fg: colors.ink.muted };
  }, [colors, severityMeta.tone]);

  const ruleLabel = useMemo(
    () => formatRedFlagCodeLabelVi(flag.flag_code),
    [flag.flag_code],
  );
  const titleText = useMemo(
    () => sanitizeTextVi(flag.flag_title_vn, ruleLabel),
    [flag.flag_title_vn, ruleLabel],
  );
  const explanationText = useMemo(
    () =>
      sanitizeTextVi(
        flag.explanation_text_vn,
        "Tín hiệu kiểm tra kế toán từ bộ chỉ tiêu chuẩn hóa BCTC.",
      ),
    [flag.explanation_text_vn],
  );
  const evidenceEntries = useMemo(
    () => formatRedFlagEvidenceEntriesVi(flag.evidence_json),
    [flag.evidence_json],
  );

  return (
    <View
      testID={testID}
      style={[
        styles.container,
        {
          backgroundColor: colors.surface.surfaceMuted,
          borderColor: colors.border.default,
          borderRadius: radius.md,
        },
      ]}
    >
      <Pressable
        testID={`${testID}-toggle`}
        onPress={() => setExpanded((prev) => !prev)}
        accessibilityRole="button"
        accessibilityState={{ expanded }}
        accessibilityLabel={`${titleText}. Mức độ: ${severityMeta.label}. ${expanded ? "Thu gọn" : "Mở rộng"} chi tiết bằng chứng`}
        style={({ pressed }) => [
          styles.headerBtn,
          {
            backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
            padding: spacing["2_5"],
            gap: spacing[2],
          },
        ]}
      >
        <View style={[styles.headerContent, { gap: spacing[1] }]}>
          <View style={[styles.badgeRow, { gap: spacing["1_5"] }]}>
            <View
              style={[
                styles.severityBadge,
                {
                  backgroundColor: badgeColors.bg,
                  borderRadius: radius.sm,
                  paddingHorizontal: spacing["1_5"],
                  paddingVertical: 2,
                },
              ]}
            >
              <Text
                maxFontSizeMultiplier={1.5}
                style={{
                  color: badgeColors.fg,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  fontWeight: "700",
                }}
              >
                {severityMeta.label}
              </Text>
            </View>
            <Text
              maxFontSizeMultiplier={1.5}
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              {`${ruleLabel} · ${formatDateVi(flag.period_end_date)}`}
            </Text>
          </View>

          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              lineHeight: typography.scale.bodyCompact.lineHeight,
              fontWeight: "600",
            }}
          >
            {titleText}
          </Text>
        </View>

        <Animated.View style={chevronAnimatedStyle}>
          <ChevronDownIcon
            size={16}
            color={expanded ? colors.ink.muted : colors.ink.subtle}
          />
        </Animated.View>
      </Pressable>

      {expanded ? (
        <View
          testID={`${testID}-body`}
          style={[
            styles.body,
            {
              borderTopColor: colors.border.default,
              paddingHorizontal: spacing["2_5"],
              paddingVertical: spacing["2_5"],
              gap: spacing[2],
            },
          ]}
        >
          <Text
            selectable
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              lineHeight: typography.scale.bodyCompact.lineHeight,
            }}
          >
            {explanationText}
          </Text>

          {evidenceEntries.length > 0 ? (
            <View
              style={[
                styles.evidenceCard,
                {
                  backgroundColor: colors.surface.surface,
                  borderColor: colors.border.default,
                  borderRadius: radius.sm,
                  padding: spacing[2],
                  gap: spacing["1_5"],
                },
              ]}
            >
              {evidenceEntries.map((entry, idx) => (
                <View key={`${entry.label}-${idx}`} style={[styles.evidenceRow, { gap: spacing[2] }]}>
                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      flex: 1,
                      minWidth: 0,
                    }}
                  >
                    {entry.label}
                  </Text>
                  <Text
                    selectable
                    style={[
                      entry.mono ? TABULAR_NUMS_STYLE : undefined,
                      {
                        color: colors.ink.primary,
                        fontFamily: entry.mono
                          ? typography.fontFamily.monoPrimary
                          : typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                        fontWeight: "600",
                        textAlign: "right",
                      },
                    ]}
                  >
                    {entry.value}
                  </Text>
                </View>
              ))}
            </View>
          ) : null}

          <Pressable
            testID={`${testID}-source-btn`}
            onPress={() => onInspectSource(flag)}
            accessibilityRole="button"
            accessibilityLabel={`Kiểm chứng nguồn ${titleText}`}
            style={({ pressed }) => [
              styles.sourceBtn,
              {
                backgroundColor: pressed
                  ? colors.surface.surfaceHover
                  : colors.brand.accentSoft,
                borderRadius: radius.sm,
                paddingHorizontal: spacing["2_5"],
                paddingVertical: spacing["1_5"],
                gap: spacing["1_5"],
              },
            ]}
          >
            <FileCheckIcon size={14} color={colors.brand.accentInk} />
            <Text
              maxFontSizeMultiplier={1.6}
              style={{
                color: colors.brand.accentInk,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              Kiểm chứng nguồn
            </Text>
          </Pressable>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    borderWidth: 1,
    borderCurve: "continuous",
    overflow: "hidden",
  },
  headerBtn: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    minHeight: 44,
  },
  headerContent: {
    flex: 1,
    minWidth: 0,
  },
  badgeRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  severityBadge: {
    borderCurve: "continuous",
  },
  body: {
    borderTopWidth: 1,
  },
  evidenceCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  evidenceRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
  sourceBtn: {
    flexDirection: "row",
    alignItems: "center",
    alignSelf: "flex-start",
    minHeight: 44,
    borderCurve: "continuous",
  },
});
