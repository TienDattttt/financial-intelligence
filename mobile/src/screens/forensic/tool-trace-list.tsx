import React, { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import type { InvestigationStepItem } from "@/api/queries/forensic-agent-types";
import { ChevronDownIcon, ChevronRightIcon } from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatIntegerVi } from "@/utils/format-vn";
import {
  VERIFIER_STATUS_META,
  formatStepLabelVi,
  sanitizeForensicTextVi,
} from "./forensic-helpers";

export interface ToolTraceListProps {
  readonly steps: readonly InvestigationStepItem[];
  readonly defaultExpanded?: boolean;
  readonly testID?: string;
}

function summarizeStepStatusVi(step: InvestigationStepItem): string | null {
  const summary = step.result_summary;
  if (!summary || typeof summary !== "object") return null;
  const note = summary["summary_vi"] ?? summary["status_vi"] ?? summary["message_vi"];
  if (typeof note === "string" && note.trim()) {
    return sanitizeForensicTextVi(note, "");
  }
  const parts: string[] = [];
  const vs = summary["verifier_status"];
  if (typeof vs === "string" && vs in VERIFIER_STATUS_META) {
    parts.push(VERIFIER_STATUS_META[vs as keyof typeof VERIFIER_STATUS_META].labelVi);
  }
  const claimsCount = summary["claims_count"];
  if (typeof claimsCount === "number" && Number.isFinite(claimsCount)) {
    parts.push(`${formatIntegerVi(claimsCount)} luận điểm`);
  }
  if (typeof summary["has_extract"] === "boolean") {
    parts.push(summary["has_extract"] ? "Có trích yếu PDF" : "Không có tệp PDF phù hợp");
  }
  const actionRaw = summary["action"];
  if (typeof actionRaw === "string") {
    const act = actionRaw.trim().toUpperCase();
    if (act === "APPROVE") parts.push("Phê duyệt thẩm định");
    else if (act === "ADJUST_STRESS") parts.push("Điều chỉnh kịch bản sốc");
    else if (act === "CANCEL") parts.push("Hủy phiên");
  }
  if (parts.length > 0) return parts.join(" · ");
  if (summary["passed"] === false) return "Cần hiệu chỉnh kiểm chứng";
  const statusRaw = summary["status"];
  if (typeof statusRaw === "string") {
    const upper = statusRaw.trim().toUpperCase();
    if (upper === "OK" || upper === "CERTIFIED" || upper === "COMPLETED") return "Hoàn tất kiểm chứng";
    if (upper === "ABSTAINED") return "Bảo lưu do thiếu dữ liệu";
    if (upper === "SKIPPED") return "Không cần thực hiện";
  }
  return null;
}

export function ToolTraceList({
  steps,
  defaultExpanded = false,
  testID = "forensic-tool-trace",
}: ToolTraceListProps): React.ReactElement | null {
  const { colors, radius, spacing, typography } = useTheme();
  const [expanded, setExpanded] = useState(defaultExpanded);

  if (steps.length === 0) {
    return null;
  }

  return (
    <View
      testID={testID}
      style={[
        styles.container,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          overflow: "hidden",
        },
      ]}
    >
      <Pressable
        testID={`${testID}-toggle`}
        onPress={() => setExpanded((prev) => !prev)}
        accessibilityRole="button"
        accessibilityLabel={`Nhật ký quy trình điều tra gồm ${steps.length} bước`}
        accessibilityState={{ expanded }}
        style={({ pressed }) => [
          styles.headerPress,
          {
            paddingHorizontal: spacing[3],
            paddingVertical: spacing["2_5"],
            backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surface,
          },
        ]}
      >
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.cardTitle.fontSize,
            fontWeight: "700",
            flex: 1,
          }}
        >
          {`Quy trình kiểm chứng (${steps.length} bước)`}
        </Text>
        {expanded ? (
          <ChevronDownIcon size={16} color={colors.ink.muted} />
        ) : (
          <ChevronRightIcon size={16} color={colors.ink.muted} />
        )}
      </Pressable>

      {expanded ? (
        <View
          testID={`${testID}-items`}
          style={{
            borderTopWidth: 1,
            borderTopColor: colors.border.default,
            padding: spacing[3],
            gap: spacing[2],
          }}
        >
          {steps.map((step, idx) => {
            const label = formatStepLabelVi(step.node_name, step.tool_name);
            const note = summarizeStepStatusVi(step);
            return (
              <View
                key={step.step_id}
                testID={`${testID}-step-${idx}`}
                style={[styles.stepRow, { gap: spacing[2] }]}
              >
                <View
                  style={[
                    styles.stepIndexBadge,
                    {
                      backgroundColor: colors.brand.accentSoft,
                      borderRadius: radius.pill,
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
                    {String(step.step_index > 0 ? step.step_index : idx + 1)}
                  </Text>
                </View>

                <View style={styles.flexOne}>
                  <Text
                    style={{
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.bodyCompact.fontSize,
                      fontWeight: "600",
                    }}
                  >
                    {label}
                  </Text>
                  {note ? (
                    <Text
                      style={{
                        color: colors.ink.muted,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.caption.fontSize,
                      }}
                    >
                      {note}
                    </Text>
                  ) : null}
                </View>

                <Text
                  style={[
                    TABULAR_NUMS_STYLE,
                    {
                      color: colors.ink.subtle,
                      fontFamily: typography.fontFamily.monoPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    },
                  ]}
                >
                  {`${formatIntegerVi(step.latency_ms)} ms`}
                </Text>
              </View>
            );
          })}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
  container: { borderWidth: 1, borderCurve: "continuous" },
  headerPress: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: 44,
    gap: 8,
  },
  stepRow: { flexDirection: "row", alignItems: "flex-start" },
  stepIndexBadge: {
    width: 22,
    height: 22,
    alignItems: "center",
    justifyContent: "center",
    marginTop: 1,
  },
});
