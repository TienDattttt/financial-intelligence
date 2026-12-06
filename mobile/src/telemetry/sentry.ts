import { Platform } from "react-native";
import * as Sentry from "@sentry/react-native";
import type { Breadcrumb, Event, User } from "@sentry/react-native";

type RequestPayload = NonNullable<Event["request"]>;

const REDACTED = "[REDACTED]";
const REDACTED_EMAIL = "[REDACTED_EMAIL]";
const MAX_SCRUB_DEPTH = 16;

const SENSITIVE_KEY_EXACT = new Set([
  "authorization",
  "x-confirm-password",
  "x_confirm_password",
  "cookie",
  "set-cookie",
  "set_cookie",
  "cookies",
  "email",
  "expo_push_token",
  "expopushtoken",
  "password",
  "confirm_password",
  "confirmpassword",
  "current_password",
  "currentpassword",
  "new_password",
  "newpassword",
  "token",
  "access_token",
  "accesstoken",
  "refresh_token",
  "refreshtoken",
  "session_token",
  "sessiontoken",
  "id_token",
  "idtoken",
  "auth_token",
  "authtoken",
  "csrf_token",
  "csrftoken",
  "plaintext_key",
  "plaintextkey",
  "secret",
  "secret_key",
  "secretkey",
  "secret_hmac",
  "secrethmac",
  "webhook_secret",
  "webhooksecret",
  "ip_address",
  "ipaddress",
  "x-api-key",
  "x_api_key",
  "apikey",
  "api_key",
]);

const SENSITIVE_QUERY_PARAM_RE =
  /([?&]|^)(authorization|x-confirm-password|x_confirm_password|cookie|set-cookie|email|expo_push_token|password|confirm_password|current_password|new_password|token|access_token|refresh_token|session_token|id_token|auth_token|csrf_token|plaintext_key|secret|secret_key|secretkey|secret_hmac|webhook_secret|ip_address|x-api-key|x_api_key|api_key|apikey)=([^&#\s'")\]]*)/gi;

const BEARER_TOKEN_RE = /\bBearer\s+[A-Za-z0-9._~+/=-]+/gi;
const EXPO_PUSH_TOKEN_RE = /\bExpo(?:nent)?PushToken\[[^\]]+\]/gi;
const INLINE_EMAIL_RE = /\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/gi;

let sentryInitialized = false;

function isSensitiveKey(rawKey: string): boolean {
  const normalized = rawKey.trim().toLowerCase();
  if (!normalized) return false;
  if (SENSITIVE_KEY_EXACT.has(normalized)) {
    return true;
  }
  const snakeNormalized = normalized.replace(/-/g, "_");
  return SENSITIVE_KEY_EXACT.has(snakeNormalized);
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return false;
  }
  const proto = Object.getPrototypeOf(value) as unknown;
  return proto === Object.prototype || proto === null;
}

function scrubStringInline(raw: string): string {
  const paramsScrubbed = scrubUrlSensitiveParams(raw);
  const bearerScrubbed = paramsScrubbed.replace(
    BEARER_TOKEN_RE,
    `Bearer ${REDACTED}`,
  );
  const pushTokenScrubbed = bearerScrubbed.replace(EXPO_PUSH_TOKEN_RE, REDACTED);
  return pushTokenScrubbed.replace(INLINE_EMAIL_RE, REDACTED_EMAIL);
}

/**
 * Redacts sensitive query parameters (`?token=...`, `?email=...`, `?secret=...`, etc.)
 * from full URLs, relative paths, and bare query strings while preserving non-sensitive params.
 */
export function scrubUrlSensitiveParams(rawUrl: string): string {
  if (!rawUrl) return rawUrl;
  return rawUrl.replace(
    SENSITIVE_QUERY_PARAM_RE,
    (_full, prefix: string, key: string) => `${prefix}${key}=${REDACTED}`,
  );
}

/**
 * Recursively redacts sensitive keys, inline email addresses, Bearer tokens,
 * and sensitive query strings from arbitrary telemetry payloads.
 */
export function scrubSentryValue(
  value: unknown,
  seen: WeakSet<object> = new WeakSet(),
  depth = 0,
): unknown {
  if (value === null || value === undefined) {
    return value;
  }
  if (typeof value === "string") {
    return scrubStringInline(value);
  }
  if (typeof value !== "object") {
    return value;
  }
  if (depth >= MAX_SCRUB_DEPTH) {
    return "[TRUNCATED]";
  }
  if (seen.has(value)) {
    return "[Circular]";
  }
  seen.add(value);

  try {
    if (Array.isArray(value)) {
      return value.map((item) => scrubSentryValue(item, seen, depth + 1));
    }

    if (value instanceof Error) {
      return {
        name: value.name,
        message: scrubStringInline(value.message),
      };
    }

    if (!isPlainRecord(value)) {
      const fallback: Record<string, unknown> = {};
      for (const key of Object.keys(value)) {
        const entryValue = (value as Record<string, unknown>)[key];
        fallback[key] = isSensitiveKey(key)
          ? REDACTED
          : scrubSentryValue(entryValue, seen, depth + 1);
      }
      return fallback;
    }

    const out: Record<string, unknown> = {};
    for (const [key, entryValue] of Object.entries(value)) {
      if (isSensitiveKey(key)) {
        out[key] = REDACTED;
      } else {
        out[key] = scrubSentryValue(entryValue, seen, depth + 1);
      }
    }
    return out;
  } finally {
    seen.delete(value);
  }
}

function scrubRequestData(data: unknown): unknown {
  if (typeof data === "string") {
    const trimmed = data.trim();
    if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
      try {
        const parsed: unknown = JSON.parse(trimmed);
        return JSON.stringify(scrubSentryValue(parsed));
      } catch {
        // Fall through to inline string scrubbing if body is truncated or non-JSON.
      }
    }
    return scrubStringInline(data);
  }
  return scrubSentryValue(data);
}

function scrubRequestPayload(
  request: RequestPayload | undefined,
): RequestPayload | undefined {
  if (!request) return undefined;
  const nextRequest: RequestPayload = { ...request };

  if (typeof request.url === "string") {
    nextRequest.url = scrubStringInline(request.url);
  }
  if (request.query_string !== undefined) {
    if (typeof request.query_string === "string") {
      nextRequest.query_string = scrubStringInline(request.query_string);
    } else if (Array.isArray(request.query_string)) {
      nextRequest.query_string = request.query_string.map(
        ([k, v]: [string, string]) => [
          k,
          isSensitiveKey(k) ? REDACTED : scrubStringInline(String(v)),
        ],
      );
    } else {
      nextRequest.query_string = scrubSentryValue(
        request.query_string,
      ) as RequestPayload["query_string"];
    }
  }
  if (request.headers) {
    nextRequest.headers = scrubSentryValue(
      request.headers,
    ) as Record<string, string>;
  }
  if (request.cookies !== undefined) {
    nextRequest.cookies = REDACTED as unknown as Record<string, string>;
  }
  if (request.env) {
    nextRequest.env = scrubSentryValue(request.env) as Record<string, string>;
  }
  if (request.data !== undefined) {
    nextRequest.data = scrubRequestData(request.data);
  }

  return nextRequest;
}

function scrubUserPayload(user: User | undefined): User | undefined {
  if (!user) return undefined;
  const nextUser: User = { ...user };
  delete nextUser.email;
  delete nextUser.username;
  delete nextUser.ip_address;

  const extraScrubbed = scrubSentryValue(nextUser) as User;
  delete extraScrubbed.email;
  delete extraScrubbed.username;
  delete extraScrubbed.ip_address;
  return extraScrubbed;
}

/**
 * Scrubs all PII and secret fields from a Sentry breadcrumb before attachment.
 */
export function scrubSentryBreadcrumb(breadcrumb: Breadcrumb): Breadcrumb | null {
  const next: Breadcrumb = { ...breadcrumb };
  if (typeof breadcrumb.message === "string") {
    next.message = scrubStringInline(breadcrumb.message);
  }
  if (breadcrumb.data) {
    next.data = scrubSentryValue(breadcrumb.data) as Record<string, unknown>;
  }
  return next;
}

/**
 * Scrubs all PII and secret fields from an outgoing Sentry event (`beforeSend`).
 */
export function scrubSentryEvent<T extends Event>(event: T): T | null {
  const next: T = { ...event };

  if (typeof event.message === "string") {
    next.message = scrubStringInline(event.message);
  }
  if (typeof event.server_name === "string") {
    next.server_name = scrubStringInline(event.server_name);
  }
  if (event.request) {
    next.request = scrubRequestPayload(event.request);
  }
  if (event.user) {
    next.user = scrubUserPayload(event.user);
  }
  if (event.extra) {
    next.extra = scrubSentryValue(event.extra) as Event["extra"];
  }
  if (event.contexts) {
    next.contexts = scrubSentryValue(event.contexts) as Event["contexts"];
  }
  if (event.tags) {
    next.tags = scrubSentryValue(event.tags) as Event["tags"];
  }
  if (event.exception?.values) {
    next.exception = {
      ...event.exception,
      values: event.exception.values.map((item) => ({
        ...item,
        value:
          typeof item.value === "string"
            ? scrubStringInline(item.value)
            : item.value,
      })),
    };
  }
  if (Array.isArray(event.breadcrumbs)) {
    next.breadcrumbs = event.breadcrumbs
      .map((crumb) => scrubSentryBreadcrumb(crumb))
      .filter((crumb): crumb is Breadcrumb => crumb !== null);
  }

  return next;
}

function isValidSentryDsn(dsn: string): boolean {
  if (!dsn) return false;
  try {
    const parsed = new URL(dsn);
    return (
      (parsed.protocol === "https:" || parsed.protocol === "http:") &&
      parsed.username.length > 0 &&
      parsed.hostname.length > 0 &&
      parsed.pathname.length > 1
    );
  } catch {
    return false;
  }
}

export interface InitSentryTelemetryOptions {
  readonly dsn?: string;
  readonly environment?: string;
}

/**
 * Initializes Sentry telemetry once when a valid non-empty `EXPO_PUBLIC_SENTRY_DSN`
 * is present. Always forces `sendDefaultPii: false` and attaches recursive PII scrubbers.
 */
export function initSentryTelemetry(
  options?: InitSentryTelemetryOptions,
): boolean {
  if (sentryInitialized) {
    return false;
  }

  const rawDsn = (options?.dsn ?? process.env.EXPO_PUBLIC_SENTRY_DSN ?? "").trim();
  if (!isValidSentryDsn(rawDsn)) {
    return false;
  }

  try {
    Sentry.init({
      dsn: rawDsn,
      environment:
        options?.environment ??
        (typeof __DEV__ !== "undefined" && __DEV__ ? "development" : "production"),
      sendDefaultPii: false,
      enableNative: Platform.OS !== "web",
      beforeSend: scrubSentryEvent,
      beforeBreadcrumb: scrubSentryBreadcrumb,
    });
    sentryInitialized = true;
    return true;
  } catch {
    return false;
  }
}

/**
 * Test-only helper to reset the one-time initialization guard between unit tests.
 */
export function resetSentryTelemetryForTests(): void {
  sentryInitialized = false;
}
