import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import { useSession, type UserProfileResponse } from "@/auth/session-provider";
import { resolveNotificationTargetHref } from "@/notifications/push-route";
import type { components } from "@/types/api.generated";

type Schemas = components["schemas"];

export type AlertEventType = Schemas["AlertEventType"];
export type AlertNotificationItem = Schemas["AlertNotificationItem"];
export type NotificationsListResponse = Schemas["NotificationsListResponse"];
export type NotificationReadResponse = Schemas["NotificationReadResponse"];
export type MarkAllReadResponse = Schemas["MarkAllReadResponse"];
export type AlertSubscriptionResponse = Schemas["AlertSubscriptionResponse"];
export type AlertSubscriptionUpdateRequest = Schemas["AlertSubscriptionUpdateRequest"];
export type PushDeviceItem = Schemas["PushDeviceItem"];
export type PushDevicesListResponse = Schemas["PushDevicesListResponse"];
export type PushDeviceRegisterRequest = Schemas["PushDeviceRegisterRequest"];
export type PushDeviceDeleteResponse = Schemas["PushDeviceDeleteResponse"];
export type WebhookTestRequest = Schemas["WebhookTestRequest"];
export type WebhookTestResponse = Schemas["WebhookTestResponse"];
export type UpdateProfileRequest = Schemas["UpdateProfileRequest"];
export type ConsentPurpose = Schemas["ConsentPurpose"];

/**
 * Strictly mirrors the 5 live backend `AlertEventType` enum values.
 */
export const ALERT_EVENT_TYPES: readonly AlertEventType[] = [
  "NEW_FILING_PUBLISHED",
  "RISK_TIER_UPGRADE",
  "NEW_RED_FLAG_TRIGGERED",
  "REGULATORY_EVENT_ISSUED",
  "MERTON_DTD_BREACH",
] as const;

export interface AlertEventTypeMeta {
  readonly type: AlertEventType;
  readonly labelVi: string;
  readonly descriptionVi: string;
  readonly defaultTab: string;
}

export const ALERT_EVENT_TYPE_META: Record<AlertEventType, AlertEventTypeMeta> = {
  NEW_FILING_PUBLISHED: {
    type: "NEW_FILING_PUBLISHED",
    labelVi: "BCTC kỳ mới / cập nhật kiểm toán",
    descriptionVi:
      "Thông báo khi doanh nghiệp công bố báo cáo tài chính mới hoặc điều chỉnh sau kiểm toán.",
    defaultTab: "filings",
  },
  RISK_TIER_UPGRADE: {
    type: "RISK_TIER_UPGRADE",
    labelVi: "Thay đổi nhóm cảnh báo rủi ro (R1–R5)",
    descriptionVi:
      "Cảnh báo khi nhóm cảnh báo rủi ro tài chính định lượng chuyển lên mức cao hơn.",
    defaultTab: "model",
  },
  NEW_RED_FLAG_TRIGGERED: {
    type: "NEW_RED_FLAG_TRIGGERED",
    labelVi: "Dấu hiệu bất thường kế toán mới",
    descriptionVi:
      "Phát hiện khi phát sinh quy tắc kiểm tra bất thường mới về dòng tiền, phải thu hoặc lợi nhuận.",
    defaultTab: "quality",
  },
  REGULATORY_EVENT_ISSUED: {
    type: "REGULATORY_EVENT_ISSUED",
    labelVi: "Sự kiện pháp lý Sở GDCK",
    descriptionVi:
      "Thông báo diện cảnh báo, kiểm soát, hạn chế giao dịch hoặc ý kiến kiểm toán ngoại trừ.",
    defaultTab: "overview",
  },
  MERTON_DTD_BREACH: {
    type: "MERTON_DTD_BREACH",
    labelVi: "Merton DTD giảm dưới ngưỡng cấu hình",
    descriptionVi:
      "Cảnh báo khi khoảng cách vỡ nợ cấu trúc Merton DTD giảm xuống dưới ngưỡng an toàn đã đặt.",
    defaultTab: "model",
  },
};

export interface AlertSeverityMeta {
  readonly labelVi: string;
  readonly tone: "high" | "mid" | "info";
}

export const ALERT_SEVERITY_META: Record<
  AlertNotificationItem["severity"],
  AlertSeverityMeta
> = {
  CRITICAL: { labelVi: "Khẩn cấp", tone: "high" },
  HIGH: { labelVi: "Cao", tone: "high" },
  MEDIUM: { labelVi: "Trung bình", tone: "mid" },
  INFO: { labelVi: "Thông tin", tone: "info" },
};

// Strictly private non-persistable query keys (denied in PUBLIC_PERSISTABLE_QUERY_PREFIXES)
export const ALERTS_NOTIFICATIONS_QUERY_KEY = ["alerts", "notifications"] as const;
export const ALERTS_SUBSCRIPTION_QUERY_KEY = ["alerts", "subscriptions"] as const;
export const ALERTS_DEVICES_QUERY_KEY = ["alerts", "devices"] as const;
export const AUTH_ME_QUERY_KEY = ["auth", "me"] as const;

export interface FetchNotificationsParams {
  readonly unreadOnly?: boolean;
  readonly limit?: number;
  readonly offset?: number;
}

export function buildNotificationsQueryKey(params?: FetchNotificationsParams) {
  return [
    ...ALERTS_NOTIFICATIONS_QUERY_KEY,
    {
      unreadOnly: Boolean(params?.unreadOnly),
      limit: params?.limit ?? 50,
      offset: params?.offset ?? 0,
    },
  ] as const;
}

export async function fetchAlertNotifications(
  params?: FetchNotificationsParams,
  signal?: AbortSignal,
): Promise<NotificationsListResponse> {
  const query = new URLSearchParams();
  if (params?.unreadOnly) {
    query.set("unread_only", "true");
  }
  if (params?.limit !== undefined) {
    query.set("limit", String(params.limit));
  }
  if (params?.offset !== undefined) {
    query.set("offset", String(params.offset));
  }
  const qs = query.toString();
  return apiRequest<NotificationsListResponse>(
    `/api/v3/alerts/notifications${qs ? `?${qs}` : ""}`,
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function markAlertNotificationRead(
  notificationId: string,
): Promise<NotificationReadResponse> {
  return apiRequest<NotificationReadResponse>(
    `/api/v3/alerts/notifications/${encodeURIComponent(notificationId)}/read`,
    { method: "POST" },
    { skipSnapshotPin: true },
  );
}

export async function markAllAlertNotificationsRead(): Promise<MarkAllReadResponse> {
  return apiRequest<MarkAllReadResponse>(
    "/api/v3/alerts/notifications/read-all",
    { method: "POST" },
    { skipSnapshotPin: true },
  );
}

export async function fetchAlertSubscription(
  signal?: AbortSignal,
): Promise<AlertSubscriptionResponse> {
  return apiRequest<AlertSubscriptionResponse>(
    "/api/v3/alerts/subscriptions",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function updateAlertSubscription(
  payload: AlertSubscriptionUpdateRequest,
): Promise<AlertSubscriptionResponse> {
  return apiRequest<AlertSubscriptionResponse>(
    "/api/v3/alerts/subscriptions",
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
    { skipSnapshotPin: true },
  );
}

export async function fetchPushDevices(
  signal?: AbortSignal,
): Promise<PushDevicesListResponse> {
  return apiRequest<PushDevicesListResponse>(
    "/api/v3/alerts/devices",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function registerPushDevice(
  payload: PushDeviceRegisterRequest,
): Promise<PushDeviceItem> {
  return apiRequest<PushDeviceItem>(
    "/api/v3/alerts/devices",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    { skipSnapshotPin: true },
  );
}

export async function deletePushDevice(
  deviceId: string,
): Promise<PushDeviceDeleteResponse> {
  return apiRequest<PushDeviceDeleteResponse>(
    `/api/v3/alerts/devices/${encodeURIComponent(deviceId)}`,
    { method: "DELETE" },
    { skipSnapshotPin: true },
  );
}

export async function testAlertWebhook(
  payload: WebhookTestRequest = {},
): Promise<WebhookTestResponse> {
  return apiRequest<WebhookTestResponse>(
    "/api/v3/alerts/webhooks/test",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    { skipSnapshotPin: true },
  );
}

export async function fetchAuthMe(signal?: AbortSignal): Promise<UserProfileResponse> {
  return apiRequest<UserProfileResponse>(
    "/api/v3/auth/me",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function patchAuthMeConsents(
  consents: Partial<Record<ConsentPurpose, boolean>>,
): Promise<UserProfileResponse> {
  const body: UpdateProfileRequest = { consents };
  return apiRequest<UserProfileResponse>(
    "/api/v3/auth/me",
    {
      method: "PATCH",
      body: JSON.stringify(body),
    },
    { skipSnapshotPin: true },
  );
}

export function useAlertNotificationsQuery(options?: {
  readonly unreadOnly?: boolean;
  readonly limit?: number;
  readonly offset?: number;
  readonly enabled?: boolean;
}): UseQueryResult<NotificationsListResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";
  const params: FetchNotificationsParams = {
    unreadOnly: options?.unreadOnly,
    limit: options?.limit,
    offset: options?.offset,
  };

  return useQuery<NotificationsListResponse>({
    queryKey: buildNotificationsQueryKey(params),
    queryFn: ({ signal }) => fetchAlertNotifications(params, signal),
    staleTime: 15_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useAlertSubscriptionQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<AlertSubscriptionResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  return useQuery<AlertSubscriptionResponse>({
    queryKey: ALERTS_SUBSCRIPTION_QUERY_KEY,
    queryFn: ({ signal }) => fetchAlertSubscription(signal),
    staleTime: 30_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function usePushDevicesQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<PushDevicesListResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  return useQuery<PushDevicesListResponse>({
    queryKey: ALERTS_DEVICES_QUERY_KEY,
    queryFn: ({ signal }) => fetchPushDevices(signal),
    staleTime: 30_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useAuthMeQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<UserProfileResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  return useQuery<UserProfileResponse>({
    queryKey: AUTH_ME_QUERY_KEY,
    queryFn: ({ signal }) => fetchAuthMe(signal),
    staleTime: 30_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useMarkNotificationReadMutation(): UseMutationResult<
  NotificationReadResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  return useMutation<NotificationReadResponse, Error, string>({
    mutationFn: markAlertNotificationRead,
    onSuccess: (updated) => {
      queryClient.setQueriesData<NotificationsListResponse>(
        { queryKey: ALERTS_NOTIFICATIONS_QUERY_KEY },
        (prev) => {
          if (!prev) return prev;
          let decremented = 0;
          const items = prev.items.map((item) => {
            if (item.notification_id !== updated.notification_id) {
              return item;
            }
            if (!item.is_read && updated.is_read) {
              decremented = 1;
            }
            return {
              ...item,
              is_read: updated.is_read,
              read_at: updated.read_at ?? item.read_at,
            };
          });
          return {
            ...prev,
            items,
            unread_count: Math.max(0, prev.unread_count - decremented),
          };
        },
      );
      void queryClient.invalidateQueries({ queryKey: ALERTS_NOTIFICATIONS_QUERY_KEY });
    },
  });
}

export function useMarkAllNotificationsReadMutation(): UseMutationResult<
  MarkAllReadResponse,
  Error,
  void
> {
  const queryClient = useQueryClient();
  return useMutation<MarkAllReadResponse, Error, void>({
    mutationFn: () => markAllAlertNotificationsRead(),
    onSuccess: () => {
      const nowIso = new Date().toISOString();
      queryClient.setQueriesData<NotificationsListResponse>(
        { queryKey: ALERTS_NOTIFICATIONS_QUERY_KEY },
        (prev) => {
          if (!prev) return prev;
          return {
            ...prev,
            unread_count: 0,
            items: prev.items.map((item) =>
              item.is_read ? item : { ...item, is_read: true, read_at: nowIso },
            ),
          };
        },
      );
      void queryClient.invalidateQueries({ queryKey: ALERTS_NOTIFICATIONS_QUERY_KEY });
    },
  });
}

export function useUpdateAlertSubscriptionMutation(): UseMutationResult<
  AlertSubscriptionResponse,
  Error,
  AlertSubscriptionUpdateRequest
> {
  const queryClient = useQueryClient();
  return useMutation<AlertSubscriptionResponse, Error, AlertSubscriptionUpdateRequest>({
    mutationFn: updateAlertSubscription,
    onSuccess: (updated) => {
      queryClient.setQueryData<AlertSubscriptionResponse>(
        ALERTS_SUBSCRIPTION_QUERY_KEY,
        updated,
      );
      void queryClient.invalidateQueries({ queryKey: ALERTS_SUBSCRIPTION_QUERY_KEY });
    },
  });
}

export function useRegisterPushDeviceMutation(): UseMutationResult<
  PushDeviceItem,
  Error,
  PushDeviceRegisterRequest
> {
  const queryClient = useQueryClient();
  return useMutation<PushDeviceItem, Error, PushDeviceRegisterRequest>({
    mutationFn: registerPushDevice,
    onSuccess: (created) => {
      queryClient.setQueryData<PushDevicesListResponse>(ALERTS_DEVICES_QUERY_KEY, (prev) => {
        if (!prev) {
          return { devices: [created] };
        }
        const filtered = prev.devices.filter((d) => d.device_id !== created.device_id);
        return { devices: [created, ...filtered] };
      });
      void queryClient.invalidateQueries({ queryKey: ALERTS_DEVICES_QUERY_KEY });
    },
  });
}

export function useDeletePushDeviceMutation(): UseMutationResult<
  PushDeviceDeleteResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  return useMutation<PushDeviceDeleteResponse, Error, string>({
    mutationFn: deletePushDevice,
    onSuccess: (_res, deviceId) => {
      queryClient.setQueryData<PushDevicesListResponse>(ALERTS_DEVICES_QUERY_KEY, (prev) => {
        if (!prev) return prev;
        return {
          devices: prev.devices.filter((d) => d.device_id !== deviceId),
        };
      });
      void queryClient.invalidateQueries({ queryKey: ALERTS_DEVICES_QUERY_KEY });
    },
  });
}

export function useTestWebhookMutation(): UseMutationResult<
  WebhookTestResponse,
  Error,
  WebhookTestRequest
> {
  return useMutation<WebhookTestResponse, Error, WebhookTestRequest>({
    mutationFn: testAlertWebhook,
  });
}

export function useUpdateAlertConsentMutation(): UseMutationResult<
  UserProfileResponse,
  Error,
  boolean
> {
  const queryClient = useQueryClient();
  const session = useSession();

  return useMutation<UserProfileResponse, Error, boolean>({
    mutationFn: (granted) => patchAuthMeConsents({ ALERT_NOTIFICATIONS: granted }),
    onSuccess: async (updatedProfile) => {
      queryClient.setQueryData<UserProfileResponse>(AUTH_ME_QUERY_KEY, updatedProfile);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ALERTS_SUBSCRIPTION_QUERY_KEY }),
        session.refreshProfile(),
      ]);
    },
  });
}

export function hasActiveAlertConsent(
  profile: UserProfileResponse | null | undefined,
  subscription?: AlertSubscriptionResponse | null,
): boolean {
  if (profile?.consents && profile.consents.length > 0) {
    const match = profile.consents.find((item) => item.purpose === "ALERT_NOTIFICATIONS");
    if (match) {
      return Boolean(match.active && match.granted);
    }
  }
  return Boolean(subscription?.has_alert_consent);
}

export function buildAlertItemHref(item: AlertNotificationItem): string {
  const fromCompanyUrl = resolveNotificationTargetHref({ route: item.company_url });
  if (fromCompanyUrl) {
    return fromCompanyUrl;
  }

  const cleanedTicker = item.ticker.trim().toUpperCase();
  if (/^[A-Z0-9]{1,10}$/.test(cleanedTicker)) {
    const defaultTab = ALERT_EVENT_TYPE_META[item.event_type]?.defaultTab ?? "overview";
    return `/companies/${encodeURIComponent(cleanedTicker)}?tab=${defaultTab}`;
  }
  return "/alerts";
}
