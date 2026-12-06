import React, { useState } from "react";
import { Modal, Pressable, StyleSheet, Text, View } from "react-native";

import { resolveApiBaseUrl } from "@/api/config";
import type {
  ApiKeyMetadataItem,
  ApiUsageSummaryResponse,
  B2BWebhookItem,
  B2BWebhookTestResponse,
} from "@/api/queries/private-b2b-ops";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  KpiMetricTile,
  SegmentedTabs,
  type TabOption,
} from "@/components";
import { useReducedMotion, useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatDateVi, formatIntegerVi } from "@/utils/format-vn";

type SnippetLang = "curl" | "python";

const SNIPPET_TABS: readonly TabOption<SnippetLang>[] = [
  { key: "curl", label: "cURL", testID: "s23-snippet-tab-curl" },
  { key: "python", label: "Python", testID: "s23-snippet-tab-python" },
];

export function OneTimeSecretModal({
  visible,
  title,
  secretValue,
  onCopy,
  onClose,
}: {
  readonly visible: boolean;
  readonly title: string;
  readonly secretValue: string | null;
  readonly onCopy: (val: string) => void;
  readonly onClose: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography, zIndex } = useTheme();
  const reducedMotion = useReducedMotion();

  return (
    <Modal
      transparent
      visible={visible}
      animationType={reducedMotion ? "none" : "fade"}
      onRequestClose={onClose}
    >
      <View
        testID="s23-plaintext-secret-modal"
        accessibilityViewIsModal
        style={[
          styles.modalOverlay,
          {
            backgroundColor: colors.surface.scrim,
            padding: spacing[4],
            zIndex: zIndex.modal,
          },
        ]}
      >
        <View
          style={[
            styles.modalCard,
            {
              backgroundColor: colors.surface.surface,
              borderColor: colors.border.strong,
              borderRadius: radius.xl,
              padding: spacing[4],
              gap: spacing[3],
            },
          ]}
        >
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              fontWeight: "700",
            }}
          >
            {title}
          </Text>

          <Text
            style={{
              color: colors.risk.mid,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              lineHeight: typography.scale.bodyCompact.lineHeight,
            }}
          >
            Giá trị bí mật này chỉ hiển thị một lần duy nhất. Vui lòng sao chép và lưu giữ an toàn trước khi đóng hộp thoại.
          </Text>

          <View
            style={[
              styles.secretBox,
              {
                backgroundColor: colors.surface.surfaceMuted,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                padding: spacing[3],
              },
            ]}
          >
            <Text
              testID="s23-plaintext-secret-value"
              selectable
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.monoCell.fontSize,
                },
              ]}
            >
              {secretValue ?? ""}
            </Text>
          </View>

          <View style={[styles.rowGap, { gap: spacing[2] }]}>
            <Button
              testID="s23-copy-secret-btn"
              title="Sao chép khóa"
              variant="primary"
              onPress={() => {
                if (secretValue) onCopy(secretValue);
              }}
              style={styles.flexOne}
            />
            <Button
              testID="s23-close-secret-btn"
              title="Đã lưu, đóng"
              variant="secondary"
              onPress={onClose}
              style={styles.flexOne}
            />
          </View>
        </View>
      </View>
    </Modal>
  );
}

export function B2bUsageMeterCard({
  usage,
  defaultRateLimitPerMin,
  defaultDailyLimit,
}: {
  readonly usage: ApiUsageSummaryResponse | undefined;
  readonly defaultRateLimitPerMin: number | undefined;
  readonly defaultDailyLimit: number | undefined;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <View
      testID="s23-usage-card"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[4],
          gap: spacing[3],
        },
      ]}
    >
      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          fontWeight: "700",
        }}
      >
        Lưu lượng & Hạn mức kỹ thuật
      </Text>

      <View style={[styles.kpiGrid, { gap: spacing[2] }]}>
        <KpiMetricTile
          label="Tổng lượt gọi kỳ"
          value={formatIntegerVi(usage?.total_requests)}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="Cache hits"
          value={formatIntegerVi(usage?.total_cache_hits)}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="Hạn mức mỗi phút"
          value={defaultRateLimitPerMin !== undefined ? `${formatIntegerVi(defaultRateLimitPerMin)} req` : "—"}
          style={styles.kpiHalf}
        />
        <KpiMetricTile
          label="Hạn mức mỗi ngày"
          value={defaultDailyLimit !== undefined ? `${formatIntegerVi(defaultDailyLimit)} req` : "—"}
          style={styles.kpiHalf}
        />
      </View>

      {usage && usage.daily.length > 0 ? (
        <View style={{ gap: 4 }}>
          {usage.daily.slice(0, 5).map((pt, idx) => (
            <Text
              key={`${pt.usage_date}-${pt.endpoint}-${idx}`}
              selectable
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.ink.muted,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.caption.fontSize,
                },
              ]}
            >
              {`${formatDateVi(pt.usage_date)} · ${pt.key_prefix} · ${pt.endpoint} (${pt.request_count})`}
            </Text>
          ))}
        </View>
      ) : null}
    </View>
  );
}

export function ApiKeyCard({
  item,
  rotating,
  onRotate,
  onRevoke,
}: {
  readonly item: ApiKeyMetadataItem;
  readonly rotating: boolean;
  readonly onRotate: () => void;
  readonly onRevoke: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <View
      testID={`s23-key-${item.key_id}`}
      style={[
        styles.subCard,
        {
          backgroundColor: colors.surface.surfaceMuted,
          borderColor: colors.border.default,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing[2],
        },
      ]}
    >
      <View style={styles.rowBetween}>
        <View style={styles.flexOne}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.body.fontSize,
              fontWeight: "700",
            }}
          >
            {sanitizeTextVi(item.name, "API Key")}
          </Text>
          <Text
            selectable
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
              },
            ]}
          >
            {`${item.key_prefix}*** · ${item.scopes.join(", ")}`}
          </Text>
        </View>

        <Text
          style={{
            color: item.is_active ? colors.risk.low : colors.risk.high,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            fontWeight: "700",
          }}
        >
          {item.is_active ? "Đang hoạt động" : "Đã thu hồi"}
        </Text>
      </View>

      <Text
        style={{
          color: colors.ink.subtle,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
        }}
      >
        {`Tạo ngày ${formatDateVi(item.created_at)} · Giới hạn ${formatIntegerVi(item.daily_limit)}/ngày`}
      </Text>

      {item.is_active ? (
        <View style={[styles.rowGap, { gap: spacing[2] }]}>
          <Button
            testID={`s23-rotate-key-${item.key_id}`}
            title="Xoay vòng khóa"
            variant="secondary"
            size="sm"
            loading={rotating}
            onPress={onRotate}
            style={styles.flexOne}
          />
          <Button
            testID={`s23-revoke-key-${item.key_id}`}
            title="Thu hồi"
            variant="destructive"
            size="sm"
            onPress={onRevoke}
            style={styles.flexOne}
          />
        </View>
      ) : null}
    </View>
  );
}

export function WebhookEndpointCard({
  item,
  testing,
  lastTestResult,
  onTest,
  onDelete,
}: {
  readonly item: B2BWebhookItem;
  readonly testing: boolean;
  readonly lastTestResult?: B2BWebhookTestResponse;
  readonly onTest: () => void;
  readonly onDelete: () => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <View
      testID={`s23-webhook-${item.endpoint_id}`}
      style={[
        styles.subCard,
        {
          backgroundColor: colors.surface.surfaceMuted,
          borderColor: colors.border.default,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing[2],
        },
      ]}
    >
      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.body.fontSize,
          fontWeight: "700",
        }}
      >
        {sanitizeTextVi(item.label || item.url, "Webhook B2B")}
      </Text>
      <Text
        selectable
        style={{
          color: colors.ink.muted,
          fontFamily: typography.fontFamily.monoPrimary,
          fontSize: typography.scale.caption.fontSize,
        }}
      >
        {item.url}
      </Text>

      {lastTestResult ? (
        <Text
          selectable
          style={{
            color: lastTestResult.delivered ? colors.risk.low : colors.risk.high,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {`Kiểm thử: ${lastTestResult.delivered ? "Thành công" : "Thất bại"} (HTTP ${lastTestResult.http_status ?? "—"}) · ${sanitizeTextVi(lastTestResult.detail)}`}
        </Text>
      ) : null}

      <View style={[styles.rowGap, { gap: spacing[2] }]}>
        <Button
          testID={`s23-test-webhook-${item.endpoint_id}`}
          title="Kiểm thử gửi"
          variant="secondary"
          size="sm"
          loading={testing}
          onPress={onTest}
          style={styles.flexOne}
        />
        <Button
          testID={`s23-delete-webhook-${item.endpoint_id}`}
          title="Xóa"
          variant="destructive"
          size="sm"
          onPress={onDelete}
          style={styles.flexOne}
        />
      </View>
    </View>
  );
}

export function CodeSnippetsCard({
  onCopy,
}: {
  readonly onCopy: (snippet: string) => void;
}): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [lang, setLang] = useState<SnippetLang>("curl");
  const baseUrl = resolveApiBaseUrl();

  const snippet =
    lang === "curl"
      ? `curl -s "${baseUrl}/api/v3/open/companies/DGC/risk" \\\n  -H "X-API-Key: <API_KEY>"`
      : `import urllib.request\nreq = urllib.request.Request(\n  "${baseUrl}/api/v3/open/companies/DGC/risk",\n  headers={"X-API-Key": "<API_KEY>"},\n)\nprint(urllib.request.urlopen(req).read().decode())`;

  return (
    <View
      testID="s23-snippets-card"
      style={[
        styles.card,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          padding: spacing[4],
          gap: spacing[3],
        },
      ]}
    >
      <Text
        style={{
          color: colors.ink.primary,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.sectionTitle.fontSize,
          fontWeight: "700",
        }}
      >
        Mã mẫu tích hợp Open API
      </Text>

      <SegmentedTabs
        testID="s23-snippet-tabs"
        options={SNIPPET_TABS}
        value={lang}
        onChange={setLang}
      />

      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`Sao chép mã mẫu ${lang.toUpperCase()}`}
        onPress={() => onCopy(snippet)}
        style={[
          styles.secretBox,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor: colors.border.default,
            borderRadius: radius.md,
            padding: spacing[3],
          },
        ]}
      >
        <Text
          selectable
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.monoPrimary,
            fontSize: typography.scale.caption.fontSize,
          }}
        >
          {snippet}
        </Text>
      </Pressable>

      <Button
        testID="s23-copy-snippet-btn"
        title="Sao chép mã mẫu"
        variant="secondary"
        size="sm"
        onPress={() => onCopy(snippet)}
      />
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
  subCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  rowBetween: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: 8,
  },
  rowGap: {
    flexDirection: "row",
    alignItems: "center",
  },
  kpiGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  kpiHalf: {
    flexGrow: 1,
    minWidth: "46%",
  },
  modalOverlay: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  modalCard: {
    width: "100%",
    maxWidth: 420,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  secretBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
