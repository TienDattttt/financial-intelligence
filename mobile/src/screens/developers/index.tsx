import React, { useCallback, useContext, useMemo, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError } from "@/api/client";
import {
  ALERT_EVENT_TYPES,
  ALERT_EVENT_TYPE_META,
  type AlertEventType,
} from "@/api/queries/alerts";
import {
  type B2BWebhookTestResponse,
  useB2bKeysQuery,
  useB2bUsageQuery,
  useB2bWebhooksQuery,
  useCreateB2bKeyMutation,
  useCreateB2bWebhookMutation,
  useDeleteB2bWebhookMutation,
  useRevokeB2bKeyMutation,
  useRotateB2bKeyMutation,
  useTestB2bWebhookMutation,
} from "@/api/queries/private-b2b-ops";
import { sanitizeClientError } from "@/api/sanitizer";
import {
  Button,
  ContinuityTopBar,
  DestructiveConfirmDialog,
  EmptyState,
  ErrorRetry,
  FormField,
  LegalFooter,
  PermissionGate,
  SegmentedTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { copyOrShareText } from "@/utils/clipboard";
import {
  ApiKeyCard,
  B2bUsageMeterCard,
  CodeSnippetsCard,
  OneTimeSecretModal,
  WebhookEndpointCard,
} from "./developers-parts";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

function formatErrorVi(err: unknown): string {
  return err instanceof ApiError
    ? err.message
    : sanitizeClientError(err instanceof Error ? err.message : "", 0);
}

const PREFIX_MODE_OPTIONS: readonly TabOption<"res" | "live">[] = [
  { key: "res", label: "Thử nghiệm (res)", testID: "s23-mode-res" },
  { key: "live", label: "Vận hành (live)", testID: "s23-mode-live" },
];

const DEFAULT_WEBHOOK_EVENTS: readonly AlertEventType[] = [
  "RISK_TIER_UPGRADE",
  "NEW_RED_FLAG_TRIGGERED",
];

function DevelopersContent(): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();

  const keysQuery = useB2bKeysQuery();
  const usageQuery = useB2bUsageQuery();
  const webhooksQuery = useB2bWebhooksQuery();

  const createKeyMutation = useCreateB2bKeyMutation();
  const rotateKeyMutation = useRotateB2bKeyMutation();
  const revokeKeyMutation = useRevokeB2bKeyMutation();
  const createWebhookMutation = useCreateB2bWebhookMutation();
  const deleteWebhookMutation = useDeleteB2bWebhookMutation();
  const testWebhookMutation = useTestB2bWebhookMutation();

  const [keyName, setKeyName] = useState("");
  const [prefixMode, setPrefixMode] = useState<"res" | "live">("res");
  const [webhookLabel, setWebhookLabel] = useState("");
  const [webhookUrl, setWebhookUrl] = useState("");
  const [webhookSecret, setWebhookSecret] = useState("");
  const [webhookEvents, setWebhookEvents] = useState<AlertEventType[]>([
    ...DEFAULT_WEBHOOK_EVENTS,
  ]);

  const [secretModal, setSecretModal] = useState<{
    readonly title: string;
    readonly value: string;
  } | null>(null);
  const [pendingRotateKeyId, setPendingRotateKeyId] = useState<string | null>(null);
  const [pendingRevokeKeyId, setPendingRevokeKeyId] = useState<string | null>(null);
  const [pendingDeleteWebhookId, setPendingDeleteWebhookId] = useState<string | null>(null);
  const [webhookTestResults, setWebhookTestResults] = useState<
    Record<string, B2BWebhookTestResponse>
  >({});

  const [referenceNowMs] = useState<number>(() => Date.now());
  const activeKeyCount = useMemo(() => {
    const items = keysQuery.data?.items ?? [];
    const now = keysQuery.dataUpdatedAt > 0 ? keysQuery.dataUpdatedAt : referenceNowMs;
    return items.filter((item) => {
      if (!item.is_active || item.revoked_at) return false;
      if (item.expires_at) {
        const exp = Date.parse(item.expires_at);
        if (Number.isFinite(exp) && exp <= now) return false;
      }
      return true;
    }).length;
  }, [keysQuery.data?.items, keysQuery.dataUpdatedAt, referenceNowMs]);

  const handleCopy = useCallback(
    async (text: string) => {
      const outcome = await copyOrShareText(text, "FinIntel Open API");
      if (outcome === "copied") {
        showToast("Đã sao chép vào khay nhớ tạm.", "success");
      } else if (outcome === "shared") {
        showToast("Đã mở bảng chia sẻ.", "info");
      } else {
        showToast("Vui lòng chọn giữ văn bản để sao chép thủ công.", "info");
      }
    },
    [showToast],
  );

  const handleCreateKey = useCallback(async () => {
    const trimmed = keyName.trim();
    if (!trimmed) {
      showToast("Vui lòng nhập tên khóa API.", "error");
      return;
    }
    try {
      const res = await createKeyMutation.mutateAsync({
        name: trimmed,
        prefix_mode: prefixMode,
        scopes: ["read:derived_risk", "write:webhooks"],
      });
      setKeyName("");
      setSecretModal({
        title: "Khóa API mới đã được tạo",
        value: res.plaintext_key,
      });
    } catch (err) {
      showToast(formatErrorVi(err), "error");
    }
  }, [createKeyMutation, keyName, prefixMode, showToast]);

  const handleConfirmRotateKey = useCallback(async () => {
    if (!pendingRotateKeyId) return;
    try {
      const res = await rotateKeyMutation.mutateAsync(pendingRotateKeyId);
      setPendingRotateKeyId(null);
      setSecretModal({
        title: "Khóa API đã được xoay vòng",
        value: res.plaintext_key,
      });
    } catch (err) {
      showToast(formatErrorVi(err), "error");
    }
  }, [pendingRotateKeyId, rotateKeyMutation, showToast]);

  const handleConfirmRevokeKey = useCallback(async () => {
    if (!pendingRevokeKeyId) return;
    try {
      await revokeKeyMutation.mutateAsync(pendingRevokeKeyId);
      setPendingRevokeKeyId(null);
      showToast("Đã thu hồi khóa API.", "info");
    } catch (err) {
      showToast(formatErrorVi(err), "error");
    }
  }, [pendingRevokeKeyId, revokeKeyMutation, showToast]);

  const toggleWebhookEvent = useCallback((ev: AlertEventType) => {
    setWebhookEvents((prev) =>
      prev.includes(ev) ? prev.filter((item) => item !== ev) : [...prev, ev],
    );
  }, []);

  const handleCreateWebhook = useCallback(async () => {
    const trimmedUrl = webhookUrl.trim();
    if (!trimmedUrl.startsWith("https://")) {
      showToast("Webhook URL phải sử dụng giao thức HTTPS.", "error");
      return;
    }
    if (webhookEvents.length === 0) {
      showToast("Vui lòng chọn ít nhất một loại sự kiện cho Webhook.", "error");
      return;
    }
    try {
      const res = await createWebhookMutation.mutateAsync({
        label: webhookLabel.trim() || "Webhook tích hợp",
        url: trimmedUrl,
        secret_hmac: webhookSecret.trim() || null,
        event_types: webhookEvents,
      });
      setWebhookLabel("");
      setWebhookUrl("");
      setWebhookSecret("");
      setSecretModal({
        title: "Khóa ký HMAC cho Webhook",
        value: res.secret_hmac,
      });
    } catch (err) {
      showToast(formatErrorVi(err), "error");
    }
  }, [
    createWebhookMutation,
    showToast,
    webhookEvents,
    webhookLabel,
    webhookSecret,
    webhookUrl,
  ]);

  const handleTestWebhook = useCallback(
    async (endpointId: string) => {
      try {
        const res = await testWebhookMutation.mutateAsync(endpointId);
        setWebhookTestResults((prev) => ({ ...prev, [endpointId]: res }));
      } catch (err) {
        showToast(formatErrorVi(err), "error");
      }
    },
    [showToast, testWebhookMutation],
  );

  const handleConfirmDeleteWebhook = useCallback(async () => {
    if (!pendingDeleteWebhookId) return;
    try {
      await deleteWebhookMutation.mutateAsync(pendingDeleteWebhookId);
      setPendingDeleteWebhookId(null);
      showToast("Đã xóa endpoint webhook.", "info");
    } catch (err) {
      showToast(formatErrorVi(err), "error");
    }
  }, [deleteWebhookMutation, pendingDeleteWebhookId, showToast]);

  return (
    <View style={{ gap: spacing[3] }}>
      <B2bUsageMeterCard
        usage={usageQuery.data}
        defaultRateLimitPerMin={keysQuery.data?.default_rate_limit_per_min}
        defaultDailyLimit={keysQuery.data?.default_daily_limit}
        rawRedistributionEnabled={keysQuery.data?.raw_redistribution_enabled}
        activeKeyCount={activeKeyCount}
      />

      <View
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
          Khóa API tích hợp (B2B)
        </Text>

        <FormField
          testID="s23-new-key-name"
          label="Tên khóa mới"
          value={keyName}
          onChangeText={setKeyName}
          placeholder="Ví dụ: Hệ thống đồng bộ dữ liệu nội bộ"
        />

        <SegmentedTabs
          testID="s23-prefix-mode-tabs"
          options={PREFIX_MODE_OPTIONS}
          value={prefixMode}
          onChange={setPrefixMode}
        />

        <Button
          testID="s23-create-key-btn"
          title="Tạo khóa API mới"
          variant="primary"
          loading={createKeyMutation.isPending}
          onPress={() => {
            void handleCreateKey();
          }}
        />

        {keysQuery.isLoading ? (
          <SkeletonShimmer height={80} />
        ) : keysQuery.isError ? (
          <ErrorRetry
            message={formatErrorVi(keysQuery.error)}
            onRetry={() => {
              void keysQuery.refetch();
            }}
          />
        ) : !keysQuery.data || keysQuery.data.items.length === 0 ? (
          <EmptyState
            testID="s23-keys-empty"
            title="Chưa có khóa API nào"
            description="Tạo khóa đầu tiên để xác thực header X-API-Key khi truy vấn Open API."
          />
        ) : (
          <View style={{ gap: spacing[2] }}>
            {keysQuery.data.items.map((item) => (
              <ApiKeyCard
                key={item.key_id}
                item={item}
                rotating={
                  rotateKeyMutation.isPending && rotateKeyMutation.variables === item.key_id
                }
                onRotate={() => setPendingRotateKeyId(item.key_id)}
                onRevoke={() => setPendingRevokeKeyId(item.key_id)}
              />
            ))}
          </View>
        )}
      </View>

      <View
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
          Webhook nhận sự kiện B2B
        </Text>

        <FormField
          testID="s23-webhook-label-input"
          label="Nhãn gợi nhớ"
          value={webhookLabel}
          onChangeText={setWebhookLabel}
          placeholder="Cảnh báo rủi ro doanh nghiệp"
        />

        <FormField
          testID="s23-webhook-url-input"
          label="Địa chỉ HTTPS Endpoint"
          value={webhookUrl}
          onChangeText={setWebhookUrl}
          placeholder="https://webhook.doanhnghiep.vn/finintel"
          autoCapitalize="none"
          monospace
        />

        <FormField
          testID="s23-webhook-secret-input"
          label="Khóa ký HMAC tùy chọn (bỏ trống để tự sinh)"
          value={webhookSecret}
          onChangeText={setWebhookSecret}
          placeholder="Nhập chuỗi bí mật ký X-FinIntel-Signature"
          variant="password"
        />

        <View style={{ gap: spacing["1_5"] }}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "600",
            }}
          >
            Loại sự kiện kích hoạt Webhook
          </Text>
          <View style={[styles.chipRow, { gap: spacing["1_5"] }]}>
            {ALERT_EVENT_TYPES.map((ev) => {
              const active = webhookEvents.includes(ev);
              const label = ALERT_EVENT_TYPE_META[ev].labelVi;
              return (
                <Pressable
                  key={ev}
                  testID={`s23-webhook-event-${ev}`}
                  accessibilityRole="button"
                  accessibilityLabel={`Chọn sự kiện ${label}`}
                  accessibilityState={{ selected: active }}
                  onPress={() => toggleWebhookEvent(ev)}
                  style={[
                    styles.eventChip,
                    {
                      backgroundColor: active
                        ? colors.brand.accentSoft
                        : colors.surface.surfaceMuted,
                      borderColor: active ? colors.brand.accentInk : colors.border.default,
                      borderRadius: radius.pill,
                      paddingHorizontal: spacing["2_5"],
                      paddingVertical: spacing[1],
                    },
                  ]}
                >
                  <Text
                    style={{
                      color: active ? colors.brand.accentInk : colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                      fontWeight: active ? "700" : "500",
                    }}
                  >
                    {label}
                  </Text>
                </Pressable>
              );
            })}
          </View>
        </View>

        <Button
          testID="s23-create-webhook-btn"
          title="Đăng ký Webhook"
          variant="primary"
          loading={createWebhookMutation.isPending}
          onPress={() => {
            void handleCreateWebhook();
          }}
        />

        {webhooksQuery.isLoading ? (
          <SkeletonShimmer height={72} />
        ) : webhooksQuery.data && webhooksQuery.data.items.length > 0 ? (
          <View style={{ gap: spacing[2] }}>
            {webhooksQuery.data.items.map((wh) => (
              <WebhookEndpointCard
                key={wh.endpoint_id}
                item={wh}
                testing={
                  testWebhookMutation.isPending && testWebhookMutation.variables === wh.endpoint_id
                }
                lastTestResult={webhookTestResults[wh.endpoint_id]}
                onTest={() => {
                  void handleTestWebhook(wh.endpoint_id);
                }}
                onDelete={() => setPendingDeleteWebhookId(wh.endpoint_id)}
              />
            ))}
          </View>
        ) : (
          <EmptyState
            testID="s23-webhooks-empty"
            title="Chưa có Webhook nào"
            description="Đăng ký endpoint HTTPS để nhận chữ ký HMAC SHA-256 khi có sự kiện cảnh báo."
          />
        )}
      </View>

      <CodeSnippetsCard
        onCopy={(snippet) => {
          void handleCopy(snippet);
        }}
      />

      <OneTimeSecretModal
        visible={secretModal !== null}
        title={secretModal?.title ?? ""}
        secretValue={secretModal?.value ?? null}
        onCopy={(val) => {
          void handleCopy(val);
        }}
        onClose={() => setSecretModal(null)}
      />

      <DestructiveConfirmDialog
        testID="s23-rotate-key-dialog"
        visible={pendingRotateKeyId !== null}
        title="Xoay vòng khóa API?"
        description="Khóa API hiện tại sẽ ngừng hoạt động ngay lập tức sau khi tạo khóa mới. Các hệ thống đang tích hợp cần cập nhật khóa mới."
        confirmLabel="Xoay vòng khóa"
        loading={rotateKeyMutation.isPending}
        onCancel={() => setPendingRotateKeyId(null)}
        onConfirm={() => {
          void handleConfirmRotateKey();
        }}
      />

      <DestructiveConfirmDialog
        testID="s23-revoke-key-dialog"
        visible={pendingRevokeKeyId !== null}
        title="Thu hồi khóa API?"
        description="Các hệ thống đang sử dụng khóa này sẽ bị từ chối truy cập ngay lập tức."
        confirmLabel="Thu hồi khóa"
        loading={revokeKeyMutation.isPending}
        onCancel={() => setPendingRevokeKeyId(null)}
        onConfirm={() => {
          void handleConfirmRevokeKey();
        }}
      />

      <DestructiveConfirmDialog
        testID="s23-delete-webhook-dialog"
        visible={pendingDeleteWebhookId !== null}
        title="Xóa endpoint Webhook?"
        description="Hệ thống sẽ ngừng gửi thông báo sự kiện tới endpoint này."
        confirmLabel="Xóa Webhook"
        loading={deleteWebhookMutation.isPending}
        onCancel={() => setPendingDeleteWebhookId(null)}
        onConfirm={() => {
          void handleConfirmDeleteWebhook();
        }}
      />
    </View>
  );
}

export function DevelopersScreen(): React.ReactElement {
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, spacing } = useTheme();
  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  return (
    <View testID="s23-developers-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar
        variant="push"
        title="Nhà phát triển & API B2B"
        subtitle="Quản lý khóa truy cập, hạn mức & Webhook"
      />

      <KeyboardAvoidingView
        style={styles.flexOne}
        behavior={
          Platform.OS === "ios"
            ? "padding"
            : Platform.OS === "android"
              ? "height"
              : undefined
        }
      >
        <ScrollView
          style={styles.flexOne}
          contentInsetAdjustmentBehavior="automatic"
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{
            paddingHorizontal: gutter,
            paddingTop: spacing[3],
            paddingBottom: spacing[8] + insets.bottom,
            gap: spacing[3],
          }}
        >
          <PermissionGate allowedRoles={["USER", "RESEARCHER", "INTERNAL_OPS"]}>
            <DevelopersContent />
          </PermissionGate>

          <LegalFooter showLaws />
        </ScrollView>
      </KeyboardAvoidingView>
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
  chipRow: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  eventChip: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
