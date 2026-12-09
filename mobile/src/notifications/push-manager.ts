import { Platform } from "react-native";
import Constants from "expo-constants";
import * as Notifications from "expo-notifications";
import { AndroidImportance } from "expo-notifications";

import { ApiError } from "@/api/client";
import { registerPushDevice, type PushDeviceItem } from "@/api/queries/alerts";
import { sanitizeClientError } from "@/api/sanitizer";
import { buildNonPiiDeviceLabel } from "@/auth/auth-validation";
import {
  ANDROID_ALERT_CHANNEL_ID,
  extractNotificationData,
  isSafeInternalPushRoute,
  resolveNotificationTargetHref,
} from "./push-route";

export {
  ANDROID_ALERT_CHANNEL_ID,
  isSafeInternalPushRoute,
  resolveNotificationTargetHref,
};

export interface RegisterMobilePushOptions {
  readonly hasAlertConsent: boolean;
  readonly deviceLabel?: string | null;
}

export type PushRegistrationResult =
  | {
      readonly ok: true;
      readonly device: PushDeviceItem;
      readonly expoPushToken: string;
    }
  | {
      readonly ok: false;
      readonly reason:
        | "consent_required"
        | "permission_denied"
        | "unsupported_platform"
        | "web_unsupported"
        | "token_unavailable"
        | "api_error";
      readonly messageVi: string;
    };

const handledColdStartIds = new Set<string>();
const UUID_V4_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function resolveEasProjectId(): string | undefined {
  const expoExtra = Constants.expoConfig?.extra as
    | { eas?: { projectId?: unknown } }
    | undefined;
  const candidates: readonly unknown[] = [
    expoExtra?.eas?.projectId,
    Constants.easConfig?.projectId,
    process.env.EXPO_PUBLIC_EAS_PROJECT_ID,
  ];
  for (const candidate of candidates) {
    if (typeof candidate === "string") {
      const trimmed = candidate.trim();
      if (UUID_V4_RE.test(trimmed)) {
        return trimmed.toLowerCase();
      }
    }
  }
  return undefined;
}

/**
 * Configures foreground notification presentation (`D6`) so alerts display
 * banners/lists while the app is open. Never prompts for permissions.
 */
export function configureForegroundNotificationHandler(): void {
  try {
    if (typeof Notifications.setNotificationHandler === "function") {
      Notifications.setNotificationHandler({
        handleNotification: async () => ({
          shouldShowBanner: true,
          shouldShowList: true,
          shouldPlaySound: true,
          shouldSetBadge: false,
        }),
      });
    }
  } catch {
    // Ignore foreground handler setup errors in headless/web test environments.
  }
}

/**
 * Attaches ONLY the push notification tap-response listener (used in `_layout.tsx`).
 * NEVER calls `Notifications.requestPermissionsAsync()`.
 */
export function attachNotificationResponseListener(
  onNavigate: (href: string) => void,
): () => void {
  let active = true;
  let removeSubscription: (() => void) | null = null;

  const handleResponse = (response: unknown, trackColdStartId: boolean) => {
    if (!active) return;

    if (trackColdStartId && response && typeof response === "object") {
      const id = (
        response as { notification?: { request?: { identifier?: unknown } } }
      ).notification?.request?.identifier;
      if (typeof id === "string" && id.trim()) {
        if (handledColdStartIds.has(id)) {
          return;
        }
        handledColdStartIds.add(id);
        if (handledColdStartIds.size > 50) {
          const oldest = handledColdStartIds.values().next().value;
          if (typeof oldest === "string") {
            handledColdStartIds.delete(oldest);
          }
        }
      }
    }

    const data = extractNotificationData(response);
    const href = resolveNotificationTargetHref(data);
    if (href) {
      onNavigate(href);
    }
  };

  try {
    if (typeof Notifications.addNotificationResponseReceivedListener === "function") {
      const subscription = Notifications.addNotificationResponseReceivedListener(
        (response) => {
          handleResponse(response, false);
        },
      );
      removeSubscription = () => {
        try {
          subscription?.remove?.();
        } catch {
          // Ignore listener cleanup errors in non-native environments.
        }
      };
    }

    if (typeof Notifications.getLastNotificationResponseAsync === "function") {
      void Notifications.getLastNotificationResponseAsync()
        .then((lastResponse) => {
          if (lastResponse) {
            handleResponse(lastResponse, true);
            if (typeof Notifications.clearLastNotificationResponseAsync === "function") {
              void Notifications.clearLastNotificationResponseAsync().catch(() => undefined);
            }
          }
        })
        .catch(() => undefined);
    }
  } catch {
    return () => {
      active = false;
    };
  }

  return () => {
    active = false;
    removeSubscription?.();
  };
}

/**
 * Deferred, PDPL-gated mobile push device registration.
 * MUST ONLY be invoked from S18 after active `ConsentPurpose.ALERT_NOTIFICATIONS` opt-in.
 */
export async function registerMobilePushDevice(
  options: RegisterMobilePushOptions,
): Promise<PushRegistrationResult> {
  if (!options.hasAlertConsent) {
    return {
      ok: false,
      reason: "consent_required",
      messageVi:
        "Bạn cần đồng ý điều khoản nhận thông báo cảnh báo (Luật 91/2025/QH15) trước khi đăng ký thiết bị.",
    };
  }

  const platform =
    Platform.OS === "ios" ? "ios" : Platform.OS === "android" ? "android" : null;
  if (!platform) {
    return {
      ok: false,
      reason: "unsupported_platform",
      messageVi: "Thiết bị hiện tại không hỗ trợ đăng ký thông báo đẩy gốc.",
    };
  }

  try {
    if (
      platform === "android" &&
      typeof Notifications.setNotificationChannelAsync === "function"
    ) {
      await Notifications.setNotificationChannelAsync(ANDROID_ALERT_CHANNEL_ID, {
        name: "Cảnh báo rủi ro FinIntel",
        importance: AndroidImportance.HIGH,
        vibrationPattern: [0, 250, 250, 250],
        sound: "default",
      });
    }

    let granted = false;
    if (typeof Notifications.getPermissionsAsync === "function") {
      const existing = await Notifications.getPermissionsAsync();
      granted = existing.status === "granted" || Boolean(existing.granted);
    }

    if (!granted) {
      const requested = await Notifications.requestPermissionsAsync();
      granted = requested.status === "granted" || Boolean(requested.granted);
    }

    if (!granted) {
      return {
        ok: false,
        reason: "permission_denied",
        messageVi:
          "Quyền thông báo trên thiết bị chưa được cấp. Vui lòng cho phép trong Cài đặt hệ thống.",
      };
    }

    const projectId = resolveEasProjectId();
    let expoPushToken = "";
    try {
      const tokenRes = await Notifications.getExpoPushTokenAsync(
        projectId ? { projectId } : undefined,
      );
      expoPushToken = typeof tokenRes?.data === "string" ? tokenRes.data.trim() : "";
    } catch {
      expoPushToken = "";
    }
    if (!expoPushToken) {
      return {
        ok: false,
        reason: "token_unavailable",
        messageVi:
          "Không thể đăng ký thông báo đẩy trên thiết bị này. Vui lòng thử lại trên điện thoại có kết nối mạng hoặc kiểm tra quyền thông báo trong Cài đặt.",
      };
    }

    const device = await registerPushDevice({
      expo_push_token: expoPushToken,
      platform,
      device_label: options.deviceLabel ?? buildNonPiiDeviceLabel(),
    });

    return {
      ok: true,
      device,
      expoPushToken,
    };
  } catch (err) {
    if (err instanceof ApiError) {
      return {
        ok: false,
        reason: "api_error",
        messageVi: sanitizeClientError(err.message, err.status),
      };
    }
    return {
      ok: false,
      reason: "token_unavailable",
      messageVi:
        "Không thể đăng ký thông báo đẩy trên thiết bị này. Vui lòng thử lại trên điện thoại có kết nối mạng hoặc kiểm tra quyền thông báo trong Cài đặt.",
    };
  }
}
