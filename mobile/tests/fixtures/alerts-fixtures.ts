import type { SessionContextValue } from "@/auth/session-provider";
import type { components } from "@/types/api.generated";

type Schemas = components["schemas"];

export function makeMockSession(
  overrides: Partial<SessionContextValue> = {},
): SessionContextValue {
  return {
    status: "guest",
    user: null,
    lockedEmail: null,
    isPrivacyShieldVisible: false,
    isLoading: false,
    isAuthenticated: false,
    login: jest.fn(),
    register: jest.fn(),
    signOut: jest.fn(),
    unlockWithBiometrics: jest.fn(),
    refreshProfile: jest.fn(async () => null),
    requestPasswordReset: jest.fn(),
    confirmPasswordReset: jest.fn(),
    ...overrides,
  };
}

export function makeJsonResponse(status: number, body: unknown): Response {
  const text = JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: {
      get: (name: string) =>
        name.toLowerCase() === "content-type" ? "application/json" : null,
    },
    json: async () => body,
    text: async () => text,
  } as unknown as Response;
}

export function createProfile(alertConsent: boolean): Schemas["UserProfileResponse"] {
  return {
    user_id: "00000000-0000-4000-8000-000000000001",
    email: "analyst@finintel.vn",
    display_name: "Chuyên viên Phân tích",
    role: "USER",
    email_verified: true,
    consents: [
      {
        purpose: "ACCOUNT_CORE",
        policy_version: "2026.01",
        granted: true,
        active: true,
        recorded_at: "2026-10-01T00:00:00Z",
        withdrawn_at: null,
      },
      {
        purpose: "ALERT_NOTIFICATIONS",
        policy_version: "2026.01",
        granted: alertConsent,
        active: alertConsent,
        recorded_at: "2026-10-01T00:00:00Z",
        withdrawn_at: alertConsent ? null : "2026-10-02T00:00:00Z",
      },
    ],
    active_sessions_count: 1,
    created_at: "2026-10-01T00:00:00Z",
  };
}

export function makeNotificationsPayload(): Schemas["NotificationsListResponse"] {
  return {
    items: [
      {
        notification_id: "11111111-1111-4111-8111-111111111111",
        ticker: "HPG",
        event_type: "MERTON_DTD_BREACH",
        severity: "CRITICAL",
        title_vi: "HPG: Khoảng cách vỡ nợ Merton DTD giảm dưới ngưỡng 1,50σ",
        company_url: "/companies/HPG?tab=model",
        evidence: { dtd: 1.32, threshold: 1.5 },
        is_read: false,
        read_at: null,
        created_at: "2026-10-28T08:30:00Z",
      },
      {
        notification_id: "22222222-2222-4222-8222-222222222222",
        ticker: "VNM",
        event_type: "NEW_FILING_PUBLISHED",
        severity: "INFO",
        title_vi: "VNM: Đã công bố BCTC Quý 3/2026 (Đã soát xét)",
        company_url: "/companies/VNM?tab=filings",
        evidence: { period_end_date: "2026-09-30" },
        is_read: false,
        read_at: null,
        created_at: "2026-10-27T09:15:00Z",
      },
    ],
    total: 2,
    unread_count: 2,
    limit: 50,
    offset: 0,
  };
}

export function makeSubscriptionPayload(
  overrides: Partial<Schemas["AlertSubscriptionResponse"]> = {},
): Schemas["AlertSubscriptionResponse"] {
  return {
    subscription_id: "33333333-3333-4333-8333-333333333333",
    watchlist_id: null,
    event_types: [
      "NEW_FILING_PUBLISHED",
      "RISK_TIER_UPGRADE",
      "NEW_RED_FLAG_TRIGGERED",
      "REGULATORY_EVENT_ISSUED",
      "MERTON_DTD_BREACH",
    ],
    in_app_enabled: true,
    email_digest_enabled: false,
    email_frequency: "DAILY_DIGEST",
    telegram_enabled: false,
    telegram_chat_id: null,
    webhook_enabled: false,
    webhook_url: "https://hooks.finintel.vn/risk",
    webhook_secret_configured: false,
    merton_dtd_threshold: 1.5,
    is_active: true,
    has_alert_consent: false,
    updated_at: "2026-10-28T08:00:00Z",
    push_enabled: false,
    ...overrides,
  };
}
