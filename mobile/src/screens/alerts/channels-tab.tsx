import React, { useCallback, useEffect, useState } from "react";
import { Platform, StyleSheet, Switch, Text, View } from "react-native";

import { ApiError } from "@/api/client";
import {
  ALERT_EVENT_TYPES,
  ALERT_EVENT_TYPE_META,
  hasActiveAlertConsent,
  useAlertSubscriptionQuery,
  useAuthMeQuery,
  useDeletePushDeviceMutation,
  usePushDevicesQuery,
  useTestWebhookMutation,
  useUpdateAlertConsentMutation,
  useUpdateAlertSubscriptionMutation,
  type AlertEventType,
  type AlertSubscriptionResponse,
  type AlertSubscriptionUpdateRequest,
  type WebhookTestResponse,
} from "@/api/queries/alerts";
import { sanitizeClientError } from "@/api/sanitizer";
import { useSession } from "@/auth/session-provider";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  ErrorRetry,
  FormField,
  NumericDirectInput,
  PdplCheckbox,
  SegmentedTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { registerMobilePushDevice } from "@/notifications/push-manager";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatDateVi } from "@/utils/format-vn";
import {
  triggerDestructiveWarningHaptic,
  triggerErrorHaptic,
  triggerFilterToggleHaptic,
  triggerPrimaryActionHaptic,
} from "@/utils/haptics";
import { PdplAlertConsentModal } from "./pdpl-consent-modal";

type EmailFrequency = "INSTANT" | "DAILY_DIGEST";

const EMAIL_FREQ_OPTIONS: readonly TabOption<EmailFrequency>[] = [
  { key: "DAILY_DIGEST", label: "Tổng hợp ngày", testID: "s18-freq-daily" },
  { key: "INSTANT", label: "Tức thì", testID: "s18-freq-instant" },
];

interface SubscriptionDraft {
  readonly eventTypes: AlertEventType[];
  readonly pushEnabled: boolean;
  readonly inAppEnabled: boolean;
  readonly emailDigestEnabled: boolean;
  readonly emailFrequency: EmailFrequency;
  readonly telegramEnabled: boolean;
  readonly telegramChatId: string;
  readonly webhookEnabled: boolean;
  readonly webhookUrl: string;
  readonly webhookSecretDraft: string;
  readonly mertonDtdThreshold: number;
  readonly isActive: boolean;
}

function createDraftFromSubscription(
  sub: AlertSubscriptionResponse | undefined,
  hasAlertConsent: boolean,
): SubscriptionDraft {
  return {
    eventTypes: sub?.event_types ? [...sub.event_types] : [...ALERT_EVENT_TYPES],
    pushEnabled: Boolean(sub?.push_enabled) && hasAlertConsent,
    inAppEnabled: sub?.in_app_enabled ?? true,
    emailDigestEnabled: sub?.email_digest_enabled ?? false,
    emailFrequency: sub?.email_frequency ?? "DAILY_DIGEST",
    telegramEnabled: sub?.telegram_enabled ?? false,
    telegramChatId: sub?.telegram_chat_id ?? "",
    webhookEnabled: sub?.webhook_enabled ?? false,
    webhookUrl: sub?.webhook_url ?? "",
    webhookSecretDraft: "",
    mertonDtdThreshold:
      typeof sub?.merton_dtd_threshold === "number" ? sub.merton_dtd_threshold : 1.5,
    isActive: sub?.is_active ?? true,
  };
}

function toSubscriptionRequest(
  draft: SubscriptionDraft,
  sub: AlertSubscriptionResponse | undefined,
  overrides?: Partial<{ readonly pushEnabled: boolean }>,
): AlertSubscriptionUpdateRequest {
  return {
    watchlist_id: sub?.watchlist_id ?? null,
    event_types: draft.eventTypes,
    in_app_enabled: draft.inAppEnabled,
    email_digest_enabled: draft.emailDigestEnabled,
    email_frequency: draft.emailFrequency,
    telegram_enabled: draft.telegramEnabled,
    telegram_chat_id: draft.telegramChatId.trim() || null,
    webhook_enabled: draft.webhookEnabled,
    webhook_url: draft.webhookUrl.trim() || null,
    webhook_secret_hmac: draft.webhookSecretDraft.trim() || null,
    merton_dtd_threshold: draft.mertonDtdThreshold,
    is_active: draft.isActive,
    push_enabled: overrides?.pushEnabled ?? draft.pushEnabled,
  };
}

function maskExpoToken(token: string): string {
  const cleaned = token.trim();
  if (cleaned.length <= 22) return cleaned;
  return `${cleaned.slice(0, 18)}…${cleaned.slice(-6)}`;
}

export interface AlertsChannelsTabProps {
  readonly enabled: boolean;
  readonly refreshEpoch?: number;
}

export function AlertsChannelsTab({
  enabled,
  refreshEpoch = 0,
}: AlertsChannelsTabProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();
  const session = useSession();

  const authMeQuery = useAuthMeQuery({ enabled });
  const subscriptionQuery = useAlertSubscriptionQuery({ enabled });
  const devicesQuery = usePushDevicesQuery({ enabled });

  const updateSubscriptionMutation = useUpdateAlertSubscriptionMutation();
  const updateConsentMutation = useUpdateAlertConsentMutation();
  const deleteDeviceMutation = useDeletePushDeviceMutation();
  const testWebhookMutation = useTestWebhookMutation();

  const activeProfile = authMeQuery.data ?? session.user;
  const hasAlertConsent = hasActiveAlertConsent(activeProfile, subscriptionQuery.data);
  const devices = devicesQuery.data?.devices ?? [];

  const [draft, setDraft] = useState<SubscriptionDraft>(() =>
    createDraftFromSubscription(subscriptionQuery.data, hasAlertConsent),
  );
  const [hasHydratedServer, setHasHydratedServer] = useState(false);
  const [isDirty, setIsDirty] = useState(false);
  const [lastRefreshEpoch, setLastRefreshEpoch] = useState(refreshEpoch);
  const [pdplModalVisible, setPdplModalVisible] = useState(false);
  const [pdplModalError, setPdplModalError] = useState<string | null>(null);
  const [pushBusy, setPushBusy] = useState(false);
  const [pushStatusNotice, setPushStatusNotice] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [webhookResult, setWebhookResult] = useState<WebhookTestResponse | null>(null);
  const [revokingDeviceId, setRevokingDeviceId] = useState<string | null>(null);

  const updateDraft = useCallback(
    (updater: (prev: SubscriptionDraft) => SubscriptionDraft) => {
      setIsDirty(true);
      setDraft(updater);
    },
    [],
  );

  useEffect(() => {
    const serverSub = subscriptionQuery.data;
    if (!serverSub) return;

    if (!hasHydratedServer) {
      setDraft(createDraftFromSubscription(serverSub, hasAlertConsent));
      setHasHydratedServer(true);
      setIsDirty(false);
      setLastRefreshEpoch(refreshEpoch);
      return;
    }

    if (refreshEpoch !== lastRefreshEpoch) {
      setLastRefreshEpoch(refreshEpoch);
      if (!isDirty && !pushBusy) {
        setDraft(createDraftFromSubscription(serverSub, hasAlertConsent));
      }
    }
  }, [
    hasAlertConsent,
    hasHydratedServer,
    isDirty,
    lastRefreshEpoch,
    pushBusy,
    refreshEpoch,
    subscriptionQuery.data,
  ]);

  const executeEnablePushFlow = useCallback(
    async (consentAlreadyGranted: boolean) => {
      setPushBusy(true);
      setPushStatusNotice(null);
      setPdplModalError(null);
      let modalStillOpen = !consentAlreadyGranted;
      try {
        if (!consentAlreadyGranted) {
          await updateConsentMutation.mutateAsync(true);
          setPdplModalVisible(false);
          modalStillOpen = false;
        }

        const regResult = await registerMobilePushDevice({ hasAlertConsent: true });
        if (!regResult.ok) {
          setPushStatusNotice(regResult.messageVi);
          showToast(regResult.messageVi, "info");
          return;
        }

        await updateSubscriptionMutation.mutateAsync(
          toSubscriptionRequest(draft, subscriptionQuery.data, { pushEnabled: true }),
        );
        setDraft((prev) => ({
          ...prev,
          pushEnabled: true,
          webhookSecretDraft: "",
        }));
        setIsDirty(false);
        void devicesQuery.refetch();
        void triggerPrimaryActionHaptic();
        showToast("Đã bật thông báo đẩy và đăng ký thiết bị này.", "success");
      } catch (err) {
        void triggerErrorHaptic();
        const msg =
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0);
        if (modalStillOpen) {
          setPdplModalError(msg);
        } else {
          setPushStatusNotice(msg);
          showToast(msg, "error");
        }
      } finally {
        setPushBusy(false);
      }
    },
    [
      devicesQuery,
      draft,
      showToast,
      subscriptionQuery.data,
      updateConsentMutation,
      updateSubscriptionMutation,
    ],
  );

  const handleTogglePushSwitch = useCallback(
    async (nextEnabled: boolean) => {
      if (pushBusy || updateSubscriptionMutation.isPending) return;

      if (nextEnabled) {
        if (!hasAlertConsent) {
          setPdplModalError(null);
          setPdplModalVisible(true);
          return;
        }
        await executeEnablePushFlow(true);
        return;
      }

      setPushBusy(true);
      setPushStatusNotice(null);
      try {
        await updateSubscriptionMutation.mutateAsync(
          toSubscriptionRequest(draft, subscriptionQuery.data, { pushEnabled: false }),
        );
        setDraft((prev) => ({ ...prev, pushEnabled: false }));
        void triggerFilterToggleHaptic();
        showToast("Đã tắt thông báo đẩy trên tài khoản.", "info");
      } catch (err) {
        void triggerErrorHaptic();
        const msg =
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0);
        showToast(msg, "error");
      } finally {
        setPushBusy(false);
      }
    },
    [
      draft,
      executeEnablePushFlow,
      hasAlertConsent,
      pushBusy,
      showToast,
      subscriptionQuery.data,
      updateSubscriptionMutation,
    ],
  );

  const handleToggleEventType = useCallback(
    (eventType: AlertEventType) => {
      void triggerFilterToggleHaptic();
      updateDraft((prev) => {
        const exists = prev.eventTypes.includes(eventType);
        const nextTypes = exists
          ? prev.eventTypes.filter((t) => t !== eventType)
          : [...prev.eventTypes, eventType];
        return { ...prev, eventTypes: nextTypes };
      });
    },
    [updateDraft],
  );

  const handleSaveSettings = useCallback(async () => {
    if (updateSubscriptionMutation.isPending) return;
    if (draft.webhookEnabled && !draft.webhookUrl.trim()) {
      void triggerErrorHaptic();
      setFormError("Vui lòng nhập URL HTTPS hợp lệ khi bật Webhook.");
      return;
    }
    if (draft.telegramEnabled && !draft.telegramChatId.trim()) {
      void triggerErrorHaptic();
      setFormError("Vui lòng nhập Telegram Chat ID khi bật kênh Telegram.");
      return;
    }

    setFormError(null);
    try {
      const updated = await updateSubscriptionMutation.mutateAsync(
        toSubscriptionRequest(draft, subscriptionQuery.data, {
          pushEnabled: draft.pushEnabled && hasAlertConsent,
        }),
      );
      setDraft(createDraftFromSubscription(updated, hasAlertConsent));
      setIsDirty(false);
      void triggerPrimaryActionHaptic();
      showToast("Đã lưu quy tắc và cấu hình kênh cảnh báo.", "success");
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setFormError(msg);
    }
  }, [
    draft,
    hasAlertConsent,
    showToast,
    subscriptionQuery.data,
    updateSubscriptionMutation,
  ]);

  const handleTestWebhook = useCallback(async () => {
    if (testWebhookMutation.isPending) return;
    setWebhookResult(null);
    setFormError(null);
    try {
      const res = await testWebhookMutation.mutateAsync({
        webhook_url: draft.webhookUrl.trim() || null,
        webhook_secret_hmac: draft.webhookSecretDraft.trim() || null,
      });
      setWebhookResult(res);
      void triggerPrimaryActionHaptic();
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setFormError(msg);
    }
  }, [draft.webhookSecretDraft, draft.webhookUrl, testWebhookMutation]);

  const handleRevokeDevice = useCallback(
    async (deviceId: string) => {
      if (deleteDeviceMutation.isPending) return;
      setRevokingDeviceId(deviceId);
      try {
        await deleteDeviceMutation.mutateAsync(deviceId);
        void triggerDestructiveWarningHaptic();
        showToast("Đã gỡ thiết bị khỏi danh sách nhận Push.", "info");
      } catch (err) {
        void triggerErrorHaptic();
        const msg =
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0);
        showToast(msg, "error");
      } finally {
        setRevokingDeviceId(null);
      }
    },
    [deleteDeviceMutation, showToast],
  );

  if (subscriptionQuery.isLoading && !subscriptionQuery.data) {
    return (
      <View testID="s18-channels-loading" style={{ gap: spacing[3] }}>
        <SkeletonShimmer height={120} />
        <SkeletonShimmer height={260} />
      </View>
    );
  }

  if (subscriptionQuery.error && !subscriptionQuery.data) {
    return (
      <ErrorRetry
        testID="s18-channels-error"
        message={sanitizeClientError(subscriptionQuery.error.message, 0)}
        onRetry={() => {
          void subscriptionQuery.refetch();
        }}
      />
    );
  }

  return (
    <View testID="s18-channels-panel" style={{ gap: spacing[3] }}>
      {/* Push Notification Opt-In Card */}
      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[4],
            gap: spacing["2_5"],
          },
        ]}
      >
        <View style={styles.switchHeaderRow}>
          <View style={styles.flexOne}>
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.sectionTitle.fontSize,
                lineHeight: typography.scale.sectionTitle.lineHeight,
                fontWeight: "700",
              }}
            >
              Thông báo đẩy (Mobile Push)
            </Text>
            <Text
              style={{
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.bodyCompact.fontSize,
                lineHeight: typography.scale.bodyCompact.lineHeight,
              }}
            >
              {hasAlertConsent
                ? "Đã cấp đồng thuận PDPL (Luật 91/2025/QH15)."
                : "Chưa cấp đồng thuận PDPL — chỉ hỏi quyền OS khi bạn bật."}
            </Text>
          </View>

          <Switch
            testID="s18-push-switch"
            value={draft.pushEnabled}
            disabled={pushBusy || updateSubscriptionMutation.isPending}
            accessibilityLabel="Bật hoặc tắt thông báo đẩy trên thiết bị"
            trackColor={{
              false: colors.border.strong,
              true: colors.brand.accentInk,
            }}
            thumbColor={colors.surface.surface}
            onValueChange={(nextValue) => {
              void handleTogglePushSwitch(nextValue);
            }}
          />
        </View>

        {Platform.OS === "web" ? (
          <Text
            style={{
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            Trình duyệt Web hỗ trợ Hộp thư cảnh báo và Webhook HTTPS; thông báo đẩy gốc chỉ khả dụng trên iOS và Android.
          </Text>
        ) : null}

        {pushStatusNotice ? (
          <Text
            testID="s18-push-status-notice"
            selectable
            accessibilityLiveRegion="polite"
            style={{
              color: colors.risk.mid,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {pushStatusNotice}
          </Text>
        ) : null}
      </View>

      {/* 5 Live Alert Event Types + Merton DTD Threshold */}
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
            lineHeight: typography.scale.sectionTitle.lineHeight,
            fontWeight: "700",
          }}
        >
          Quy tắc sự kiện kích hoạt
        </Text>

        <View style={{ gap: spacing[2] }}>
          {ALERT_EVENT_TYPES.map((eventType) => {
            const meta = ALERT_EVENT_TYPE_META[eventType];
            const checked = draft.eventTypes.includes(eventType);
            return (
              <PdplCheckbox
                key={eventType}
                testID={`s18-event-toggle-${eventType}`}
                checked={checked}
                title={meta.labelVi}
                description={meta.descriptionVi}
                onToggle={() => handleToggleEventType(eventType)}
              />
            );
          })}
        </View>

        <NumericDirectInput
          testID="s18-merton-dtd-input"
          label="Ngưỡng Merton DTD cảnh báo"
          value={draft.mertonDtdThreshold}
          min={0}
          max={10}
          step={0.1}
          decimals={1}
          unit="σ"
          helperText="Cảnh báo kích hoạt khi khoảng cách vỡ nợ Merton DTD giảm xuống dưới ngưỡng này (mặc định 1,5σ)."
          onChangeValue={(nextVal) =>
            updateDraft((prev) => ({ ...prev, mertonDtdThreshold: nextVal }))
          }
        />
      </View>

      {/* Channels & Webhook Test */}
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
            lineHeight: typography.scale.sectionTitle.lineHeight,
            fontWeight: "700",
          }}
        >
          Kênh phân phối & Webhook
        </Text>

        <View style={styles.switchHeaderRow}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.body.fontSize,
              fontWeight: "600",
            }}
          >
            Hộp thư trong ứng dụng
          </Text>
          <Switch
            testID="s18-inapp-switch"
            value={draft.inAppEnabled}
            trackColor={{ false: colors.border.strong, true: colors.brand.accentInk }}
            thumbColor={colors.surface.surface}
            onValueChange={(next) => updateDraft((prev) => ({ ...prev, inAppEnabled: next }))}
          />
        </View>

        <View style={styles.switchHeaderRow}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.body.fontSize,
              fontWeight: "600",
            }}
          >
            Tóm tắt qua Email
          </Text>
          <Switch
            testID="s18-email-switch"
            value={draft.emailDigestEnabled}
            trackColor={{ false: colors.border.strong, true: colors.brand.accentInk }}
            thumbColor={colors.surface.surface}
            onValueChange={(next) =>
              updateDraft((prev) => ({ ...prev, emailDigestEnabled: next }))
            }
          />
        </View>

        {draft.emailDigestEnabled ? (
          <SegmentedTabs
            testID="s18-email-freq-tabs"
            options={EMAIL_FREQ_OPTIONS}
            value={draft.emailFrequency}
            onChange={(nextFreq) =>
              updateDraft((prev) => ({ ...prev, emailFrequency: nextFreq }))
            }
          />
        ) : null}

        <View style={styles.switchHeaderRow}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.body.fontSize,
              fontWeight: "600",
            }}
          >
            Webhook HTTPS (HMAC-SHA256)
          </Text>
          <Switch
            testID="s18-webhook-switch"
            value={draft.webhookEnabled}
            trackColor={{ false: colors.border.strong, true: colors.brand.accentInk }}
            thumbColor={colors.surface.surface}
            onValueChange={(next) => updateDraft((prev) => ({ ...prev, webhookEnabled: next }))}
          />
        </View>

        <FormField
          testID="s18-webhook-url-input"
          label="Webhook URL"
          value={draft.webhookUrl}
          onChangeText={(next) => {
            updateDraft((prev) => ({ ...prev, webhookUrl: next }));
            if (formError) setFormError(null);
          }}
          placeholder="https://example.com/finintel-webhook"
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="url"
          monospace
        />

        <FormField
          testID="s18-webhook-secret-input"
          label="Khóa bí mật HMAC (tùy chọn)"
          value={draft.webhookSecretDraft}
          onChangeText={(next) =>
            updateDraft((prev) => ({ ...prev, webhookSecretDraft: next }))
          }
          placeholder={
            subscriptionQuery.data?.webhook_secret_configured
              ? "Đã cấu hình (nhập mới để thay thế)"
              : "Nhập khóa bí mật ký chữ ký X-FinIntel-Signature"
          }
          variant="password"
        />

        {formError ? (
          <Text
            testID="s18-form-error"
            selectable
            accessibilityLiveRegion="polite"
            style={{
              color: colors.risk.high,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
            }}
          >
            {formError}
          </Text>
        ) : null}

        <View style={[styles.actionsRow, { gap: spacing[2] }]}>
          <Button
            testID="s18-test-webhook-btn"
            title="Kiểm tra Webhook"
            variant="secondary"
            size="sm"
            loading={testWebhookMutation.isPending}
            onPress={() => {
              void handleTestWebhook();
            }}
            style={styles.flexOne}
          />
          <Button
            testID="s18-save-rules-btn"
            title="Lưu cấu hình"
            variant="primary"
            size="sm"
            loading={updateSubscriptionMutation.isPending}
            onPress={() => {
              void handleSaveSettings();
            }}
            style={styles.flexOne}
          />
        </View>

        {webhookResult ? (
          <View
            testID="s18-webhook-result"
            style={[
              styles.resultBox,
              {
                backgroundColor: webhookResult.delivered
                  ? colors.risk.lowSoft
                  : colors.risk.highSoft,
                borderColor: colors.border.default,
                borderRadius: radius.md,
                padding: spacing["2_5"],
                gap: 4,
              },
            ]}
          >
            <Text
              selectable
              style={{
                color: webhookResult.delivered ? colors.risk.low : colors.risk.high,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "700",
              }}
            >
              {sanitizeTextVi(webhookResult.detail)}
            </Text>
            {webhookResult.http_status !== null &&
            webhookResult.http_status !== undefined ? (
              <Text
                style={[
                  TABULAR_NUMS_STYLE,
                  {
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.monoPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  },
                ]}
              >
                {`HTTP ${webhookResult.http_status}${
                  webhookResult.signature_header_prefix
                    ? ` · ${webhookResult.signature_header_prefix}`
                    : ""
                }`}
              </Text>
            ) : null}
          </View>
        ) : null}
      </View>

      {/* Registered Push Devices List */}
      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[4],
            gap: spacing[2],
          },
        ]}
      >
        <View style={styles.switchHeaderRow}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              lineHeight: typography.scale.sectionTitle.lineHeight,
              fontWeight: "700",
            }}
          >
            Thiết bị nhận Push đã đăng ký
          </Text>
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              },
            ]}
          >
            {`${devices.length} thiết bị`}
          </Text>
        </View>

        {devicesQuery.isLoading && !devicesQuery.data ? (
          <SkeletonShimmer height={64} />
        ) : devices.length === 0 ? (
          <Text
            testID="s18-devices-empty"
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              lineHeight: typography.scale.bodyCompact.lineHeight,
            }}
          >
            Chưa có thiết bị di động nào được đăng ký. Bật công tắc Thông báo đẩy ở trên từ thiết bị iOS hoặc Android để đăng ký.
          </Text>
        ) : (
          <View style={{ gap: spacing[2] }}>
            {devices.map((device) => (
              <View
                key={device.device_id}
                testID={`s18-device-row-${device.device_id}`}
                style={[
                  styles.deviceRow,
                  {
                    backgroundColor: colors.surface.surfaceMuted,
                    borderColor: colors.border.default,
                    borderRadius: radius.md,
                    padding: spacing[3],
                    gap: spacing[2],
                  },
                ]}
              >
                <View style={styles.flexOne}>
                  <Text
                    numberOfLines={1}
                    style={{
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.label.fontSize,
                      fontWeight: "700",
                    }}
                  >
                    {sanitizeTextVi(
                      device.device_label,
                      device.platform === "ios" ? "Thiết bị iOS" : "Thiết bị Android",
                    )}
                  </Text>
                  <Text
                    selectable
                    numberOfLines={1}
                    style={[
                      TABULAR_NUMS_STYLE,
                      {
                        color: colors.ink.muted,
                        fontFamily: typography.fontFamily.monoPrimary,
                        fontSize: typography.scale.caption.fontSize,
                      },
                    ]}
                  >
                    {`${device.platform.toUpperCase()} · ${maskExpoToken(device.expo_push_token)}`}
                  </Text>
                  <Text
                    style={{
                      color: colors.ink.subtle,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.caption.fontSize,
                    }}
                  >
                    {`Đăng ký ngày ${formatDateVi(device.created_at)}`}
                  </Text>
                </View>

                <Button
                  testID={`s18-revoke-device-${device.device_id}`}
                  title="Gỡ"
                  variant="destructive"
                  size="sm"
                  loading={revokingDeviceId === device.device_id}
                  onPress={() => {
                    void handleRevokeDevice(device.device_id);
                  }}
                />
              </View>
            ))}
          </View>
        )}

        {Platform.OS !== "web" && draft.pushEnabled && hasAlertConsent ? (
          <Button
            testID="s18-register-device-btn"
            title="Đăng ký thiết bị này"
            variant="secondary"
            size="sm"
            loading={pushBusy}
            onPress={() => {
              void executeEnablePushFlow(true);
            }}
          />
        ) : null}
      </View>

      <PdplAlertConsentModal
        visible={pdplModalVisible}
        loading={pushBusy || updateConsentMutation.isPending}
        errorMessage={pdplModalError}
        onCancel={() => {
          setPdplModalVisible(false);
          setPdplModalError(null);
        }}
        onAccept={() => {
          void executeEnablePushFlow(false);
        }}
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
  switchHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
  },
  actionsRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  resultBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  deviceRow: {
    borderWidth: 1,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
});
