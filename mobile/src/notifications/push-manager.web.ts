import type { PushDeviceItem } from "@/api/queries/alerts";
import {
  ANDROID_ALERT_CHANNEL_ID,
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

export function configureForegroundNotificationHandler(): void {
  // Web browser does not use native expo-notifications foreground handler.
}

export function attachNotificationResponseListener(
  _onNavigate: (href: string) => void,
): () => void {
  return () => undefined;
}

export async function registerMobilePushDevice(
  _options: RegisterMobilePushOptions,
): Promise<PushRegistrationResult> {
  return {
    ok: false,
    reason: "web_unsupported",
    messageVi:
      "Thông báo đẩy gốc chỉ khả dụng trên ứng dụng iOS và Android. Trên trình duyệt Web, bạn có thể theo dõi qua Hộp thư cảnh báo hoặc Webhook HTTPS.",
  };
}
