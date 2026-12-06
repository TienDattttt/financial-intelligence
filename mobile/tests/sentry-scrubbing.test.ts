import fs from "node:fs";
import path from "node:path";
import { Platform } from "react-native";
import type { Breadcrumb, Event } from "@sentry/react-native";

const mockSentryInit = jest.fn();

jest.mock("@sentry/react-native", () => ({
  init: (...args: unknown[]) => mockSentryInit(...args),
}));

import {
  initSentryTelemetry,
  resetSentryTelemetryForTests,
  scrubSentryBreadcrumb,
  scrubSentryEvent,
  scrubSentryValue,
  scrubUrlSensitiveParams,
} from "@/telemetry/sentry";

const MOBILE_ROOT = path.resolve(__dirname, "..");

describe("PII-scrubbed Sentry telemetry & scrubbing helpers", () => {
  const originalDsn = process.env.EXPO_PUBLIC_SENTRY_DSN;

  beforeEach(() => {
    mockSentryInit.mockClear();
    resetSentryTelemetryForTests();
    delete process.env.EXPO_PUBLIC_SENTRY_DSN;
  });

  afterAll(() => {
    if (originalDsn === undefined) {
      delete process.env.EXPO_PUBLIC_SENTRY_DSN;
    } else {
      process.env.EXPO_PUBLIC_SENTRY_DSN = originalDsn;
    }
  });

  it("scrubUrlSensitiveParams redacts sensitive query parameters while preserving benign params", () => {
    expect(
      scrubUrlSensitiveParams(
        "https://app.finintel.vn/auth/reset-password?token=secret-reset-123&email=analyst@finintel.vn&next=/companies/DGC",
      ),
    ).toBe(
      "https://app.finintel.vn/auth/reset-password?token=[REDACTED]&email=[REDACTED]&next=/companies/DGC",
    );

    expect(
      scrubUrlSensitiveParams(
        "?access_token=abc&refresh_token=def&session_token=sess123&secret=ghi&secret_key=my_secret_val&x-api-key=k1&x_api_key=k2&secretkey=k3&tab=ratios",
      ),
    ).toBe(
      "?access_token=[REDACTED]&refresh_token=[REDACTED]&session_token=[REDACTED]&secret=[REDACTED]&secret_key=[REDACTED]&x-api-key=[REDACTED]&x_api_key=[REDACTED]&secretkey=[REDACTED]&tab=ratios",
    );

    expect(scrubUrlSensitiveParams("token=tok_1&email=u@test.vn&page=2")).toBe(
      "token=[REDACTED]&email=[REDACTED]&page=2",
    );

    expect(scrubUrlSensitiveParams("/companies/DGC?tab=ratios")).toBe(
      "/companies/DGC?tab=ratios",
    );
  });

  it("scrubSentryValue recursively redacts sensitive keys, inline emails, Bearer tokens, and circular refs", () => {
    const circular: Record<string, unknown> = { ticker: "DGC" };
    circular.self = circular;

    const input = {
      Authorization: "Bearer super.secret.jwt",
      "X-Confirm-Password": "MyPassword!23",
      Cookie: "finintel_refresh=abc123",
      "Set-Cookie": "finintel_csrf=xyz",
      nested: {
        email: "user@finintel.vn",
        expo_push_token: "ExponentPushToken[secret123]",
        password: "p1",
        confirm_password: "p1",
        current_password: "p0",
        new_password: "p2",
        token: "tok_999",
        access_token: "acc_999",
        refresh_token: "ref_999",
        plaintext_key: "fi_live_plaintext_secret",
        secret: "s_1",
        secret_hmac: "hmac_1",
        webhook_secret: "whsec_1",
        ip_address: "203.113.1.10",
        items: [
          {
            note: "Contact admin@finintel.vn with Bearer abc.def.ghi",
            ticker: "HPG",
          },
        ],
      },
      circular,
    };

    const scrubbed = scrubSentryValue(input) as Record<string, unknown>;
    expect(scrubbed.Authorization).toBe("[REDACTED]");
    expect(scrubbed["X-Confirm-Password"]).toBe("[REDACTED]");
    expect(scrubbed.Cookie).toBe("[REDACTED]");
    expect(scrubbed["Set-Cookie"]).toBe("[REDACTED]");

    const nested = scrubbed.nested as Record<string, unknown>;
    expect(nested.email).toBe("[REDACTED]");
    expect(nested.expo_push_token).toBe("[REDACTED]");
    expect(nested.password).toBe("[REDACTED]");
    expect(nested.confirm_password).toBe("[REDACTED]");
    expect(nested.current_password).toBe("[REDACTED]");
    expect(nested.new_password).toBe("[REDACTED]");
    expect(nested.token).toBe("[REDACTED]");
    expect(nested.access_token).toBe("[REDACTED]");
    expect(nested.refresh_token).toBe("[REDACTED]");
    expect(nested.plaintext_key).toBe("[REDACTED]");
    expect(nested.secret).toBe("[REDACTED]");
    expect(nested.secret_hmac).toBe("[REDACTED]");
    expect(nested.webhook_secret).toBe("[REDACTED]");
    expect(nested.ip_address).toBe("[REDACTED]");

    const items = nested.items as Array<Record<string, unknown>>;
    expect(items[0]?.ticker).toBe("HPG");
    expect(items[0]?.note).toBe(
      "Contact [REDACTED_EMAIL] with Bearer [REDACTED]",
    );

    expect(
      scrubSentryValue(
        "Push failed for ExponentPushToken[abc123XYZ] and ExpoPushToken[def456]",
      ),
    ).toBe("Push failed for [REDACTED] and [REDACTED]");

    const scrubbedCircular = scrubbed.circular as Record<string, unknown>;
    expect(scrubbedCircular.ticker).toBe("DGC");
    expect(scrubbedCircular.self).toBe("[Circular]");
  });

  it("scrubSentryEvent strips user PII and scrubs request, extra, contexts, tags, and exceptions", () => {
    const rawEvent: Event = {
      message: "Request failed for user@finintel.vn with Bearer header.payload.sig",
      user: {
        id: "usr_42",
        email: "analyst@finintel.vn",
        username: "analyst_vn",
        ip_address: "10.0.0.5",
      },
      request: {
        url: "https://api.finintel.vn/api/v3/auth/login?token=abc&email=analyst@finintel.vn",
        query_string: "token=abc&email=analyst@finintel.vn&scope=CONSOLIDATED",
        headers: {
          Authorization: "Bearer raw.jwt.token",
          "X-Confirm-Password": "DeletePass99",
          "X-Api-Key": "fi_api_key_header",
          Cookie: "session=secret",
          "X-Client-Platform": "mobile",
        },
        data: JSON.stringify({
          email: "analyst@finintel.vn",
          password: "SecretPassword",
          plaintext_key: "fi_live_abc",
          secretkey: "sk_body",
          ticker: "DGC",
        }),
      },
      extra: {
        expo_push_token: "ExponentPushToken[xyz]",
        webhook_secret: "whsec_secret",
      },
      contexts: {
        device_push: {
          expo_push_token: "ExponentPushToken[ctx]",
        },
      },
      tags: {
        email: "analyst@finintel.vn",
        ticker: "DGC",
      },
      breadcrumbs: [
        {
          category: "push",
          message: "Sent ExponentPushToken[abc123XYZ]",
        },
      ],
      exception: {
        values: [
          {
            type: "ApiError",
            value:
              "401 for https://api.finintel.vn/reset?token=secret_tok with Bearer jwt.1.2 and ExponentPushToken[abc123XYZ] by dev@finintel.vn",
          },
        ],
      },
    };

    const scrubbed = scrubSentryEvent(rawEvent);
    expect(scrubbed).not.toBeNull();
    expect(scrubbed?.message).toBe(
      "Request failed for [REDACTED_EMAIL] with Bearer [REDACTED]",
    );

    expect(scrubbed?.user).toEqual({ id: "usr_42" });
    expect(scrubbed?.user?.email).toBeUndefined();
    expect(scrubbed?.user?.username).toBeUndefined();
    expect(scrubbed?.user?.ip_address).toBeUndefined();

    expect(scrubbed?.request?.url).toBe(
      "https://api.finintel.vn/api/v3/auth/login?token=[REDACTED]&email=[REDACTED]",
    );
    expect(scrubbed?.request?.query_string).toBe(
      "token=[REDACTED]&email=[REDACTED]&scope=CONSOLIDATED",
    );
    expect(scrubbed?.request?.headers).toEqual({
      Authorization: "[REDACTED]",
      "X-Confirm-Password": "[REDACTED]",
      "X-Api-Key": "[REDACTED]",
      Cookie: "[REDACTED]",
      "X-Client-Platform": "mobile",
    });

    const parsedBody = JSON.parse(String(scrubbed?.request?.data)) as Record<
      string,
      unknown
    >;
    expect(parsedBody).toEqual({
      email: "[REDACTED]",
      password: "[REDACTED]",
      plaintext_key: "[REDACTED]",
      secretkey: "[REDACTED]",
      ticker: "DGC",
    });

    expect(scrubbed?.extra).toEqual({
      expo_push_token: "[REDACTED]",
      webhook_secret: "[REDACTED]",
    });
    expect(scrubbed?.contexts).toEqual({
      device_push: {
        expo_push_token: "[REDACTED]",
      },
    });
    expect(scrubbed?.tags).toEqual({
      email: "[REDACTED]",
      ticker: "DGC",
    });
    expect(scrubbed?.breadcrumbs?.[0]?.message).toBe("Sent [REDACTED]");
    expect(scrubbed?.exception?.values?.[0]?.value).toBe(
      "401 for https://api.finintel.vn/reset?token=[REDACTED] with Bearer [REDACTED] and [REDACTED] by [REDACTED_EMAIL]",
    );
  });

  it("scrubSentryBreadcrumb scrubs breadcrumb message and data fields", () => {
    const rawCrumb: Breadcrumb = {
      category: "http",
      message: "POST /api/v3/devices?token=tok_abc by owner@finintel.vn",
      data: {
        url: "https://api.finintel.vn/api/v3/alerts/test?secret=123",
        expo_push_token: "ExponentPushToken[12345]",
        secret_hmac: "hmac_secret_value",
        status_code: 200,
      },
    };

    const scrubbed = scrubSentryBreadcrumb(rawCrumb);
    expect(scrubbed).not.toBeNull();
    expect(scrubbed?.message).toBe(
      "POST /api/v3/devices?token=[REDACTED] by [REDACTED_EMAIL]",
    );
    expect(scrubbed?.data).toEqual({
      url: "https://api.finintel.vn/api/v3/alerts/test?secret=[REDACTED]",
      expo_push_token: "[REDACTED]",
      secret_hmac: "[REDACTED]",
      status_code: 200,
    });
  });

  it("initSentryTelemetry skips Sentry.init when EXPO_PUBLIC_SENTRY_DSN is unset, empty, or invalid", () => {
    expect(initSentryTelemetry()).toBe(false);
    expect(mockSentryInit).not.toHaveBeenCalled();

    process.env.EXPO_PUBLIC_SENTRY_DSN = "   ";
    expect(initSentryTelemetry()).toBe(false);
    expect(mockSentryInit).not.toHaveBeenCalled();

    process.env.EXPO_PUBLIC_SENTRY_DSN = "not-a-valid-dsn";
    expect(initSentryTelemetry()).toBe(false);
    expect(mockSentryInit).not.toHaveBeenCalled();
  });

  it("initSentryTelemetry initializes Sentry once with sendDefaultPii=false and scrubbing hooks when valid DSN is configured", () => {
    process.env.EXPO_PUBLIC_SENTRY_DSN =
      "https://publickey@o12345.ingest.sentry.io/67890";

    expect(initSentryTelemetry()).toBe(true);
    expect(mockSentryInit).toHaveBeenCalledTimes(1);
    expect(mockSentryInit).toHaveBeenCalledWith(
      expect.objectContaining({
        dsn: "https://publickey@o12345.ingest.sentry.io/67890",
        sendDefaultPii: false,
        beforeSend: scrubSentryEvent,
        beforeBreadcrumb: scrubSentryBreadcrumb,
      }),
    );

    // Calling a second time is idempotent
    expect(initSentryTelemetry()).toBe(false);
    expect(mockSentryInit).toHaveBeenCalledTimes(1);
  });

  it("RootLayout wires initSentryTelemetry cleanly at startup", () => {
    const rootLayoutSrc = fs.readFileSync(
      path.join(MOBILE_ROOT, "app", "_layout.tsx"),
      "utf8",
    );
    expect(rootLayoutSrc).toContain("initSentryTelemetry");
    expect(rootLayoutSrc).toContain("@/telemetry/sentry");
  });

  it("scrubs session_token/auth keys, request.env, request.cookies, malformed JSON request.data, and deep recursion", () => {
    const storedSession = {
      session_token: "sess_tok_live",
      sessionToken: "sess_camel_live",
      id_token: "id_tok_live",
      auth_token: "auth_tok_live",
      csrf_token: "csrf_tok_live",
      ticker: "VNM",
    };
    expect(scrubSentryValue(storedSession)).toEqual({
      session_token: "[REDACTED]",
      sessionToken: "[REDACTED]",
      id_token: "[REDACTED]",
      auth_token: "[REDACTED]",
      csrf_token: "[REDACTED]",
      ticker: "VNM",
    });

    // Build depth 18 object to trigger MAX_SCRUB_DEPTH truncation at depth 16
    let deepNode: Record<string, unknown> = { leaf: "ok" };
    for (let i = 0; i < 18; i += 1) {
      deepNode = { child: deepNode };
    }
    const scrubbedDeep = scrubSentryValue(deepNode) as Record<string, unknown>;
    let cursor: unknown = scrubbedDeep;
    for (let i = 0; i < 16; i += 1) {
      cursor = (cursor as Record<string, unknown>).child;
    }
    expect(cursor).toBe("[TRUNCATED]");

    const eventWithEnvAndMalformedBody: Event = {
      request: {
        cookies: { finintel_sid: "raw_cookie" },
        env: {
          REMOTE_ADDR: "203.113.0.1",
          SECRET_KEY: "env_secret_value",
          USER_EMAIL: "owner@finintel.vn",
        },
        data: '{"password":"raw", invalid_json Bearer jwt.abc.def user@finintel.vn ?session_token=st1',
      },
    };

    const scrubbedEvent = scrubSentryEvent(eventWithEnvAndMalformedBody);
    expect(scrubbedEvent?.request?.cookies).toBe("[REDACTED]");
    expect(scrubbedEvent?.request?.env).toEqual({
      REMOTE_ADDR: "203.113.0.1",
      SECRET_KEY: "[REDACTED]",
      USER_EMAIL: "[REDACTED_EMAIL]",
    });
    expect(scrubbedEvent?.request?.data).toBe(
      '{"password":"raw", invalid_json Bearer [REDACTED] [REDACTED_EMAIL] ?session_token=[REDACTED]',
    );
  });

  it("initSentryTelemetry disables native bridge on web platform", () => {
    const originalOs = Platform.OS;
    Platform.OS = "web";
    try {
      process.env.EXPO_PUBLIC_SENTRY_DSN =
        "https://publickey@o12345.ingest.sentry.io/67890";
      expect(initSentryTelemetry()).toBe(true);
      expect(mockSentryInit).toHaveBeenCalledWith(
        expect.objectContaining({
          enableNative: false,
          sendDefaultPii: false,
        }),
      );
    } finally {
      Platform.OS = originalOs;
    }
  });
});
