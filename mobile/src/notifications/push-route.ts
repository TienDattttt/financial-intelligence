export const ANDROID_ALERT_CHANNEL_ID = "finintel-risk-alerts";

const CONTROL_OR_BACKSLASH_RE = /[\x00-\x1f\x7f\\]/;
const SCHEME_PREFIX_RE = /^[a-z][a-z0-9+.-]*:/i;
const SAFE_TAB_RE = /^[a-z0-9_-]{1,24}$/i;

const ALLOWED_DOSSIER_TABS = new Set<string>([
  "overview",
  "statements",
  "ratios",
  "quality",
  "model",
  "filings",
  "risk",
  "lineage",
]);
const ALLOWED_ALERTS_TABS = new Set<string>(["inbox", "channels"]);

function isAllowedTabForPathname(pathname: string, rawTab: string): boolean {
  const cleanTab = rawTab.trim();
  if (!cleanTab || !SAFE_TAB_RE.test(cleanTab)) {
    return false;
  }
  const normalized = cleanTab.toLowerCase();
  if (pathname === "/alerts") {
    return ALLOWED_ALERTS_TABS.has(normalized);
  }
  return ALLOWED_DOSSIER_TABS.has(normalized);
}

const ALLOWED_PATHNAME_PATTERNS: readonly RegExp[] = [
  /^\/$/,
  /^\/alerts$/,
  /^\/compare$/,
  /^\/stress-test$/,
  /^\/private-scoring$/,
  /^\/methodology$/,
  /^\/developers$/,
  /^\/profile$/,
  /^\/\(tabs\)(?:\/(?:index|screener|watchlist|more|company-entry))?$/,
  /^\/companies\/[A-Za-z0-9]{1,10}(?:\/tear-sheet)?$/,
  /^\/investigations$/,
  /^\/investigations\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i,
];

function splitRouteParts(rawRoute: string): {
  readonly pathname: string;
  readonly search: string;
} {
  const hashIdx = rawRoute.indexOf("#");
  const withoutHash = hashIdx >= 0 ? rawRoute.slice(0, hashIdx) : rawRoute;
  const qIdx = withoutHash.indexOf("?");
  const rawPathname = qIdx >= 0 ? withoutHash.slice(0, qIdx) : withoutHash;
  const search = qIdx >= 0 ? withoutHash.slice(qIdx + 1) : "";
  const normalizedPathname =
    rawPathname.length > 1 ? rawPathname.replace(/\/+$/, "") : rawPathname;
  return {
    pathname: normalizedPathname,
    search,
  };
}

/**
 * Strict allowlist validator for push notification deep-link payloads.
 * Rejects external HTTP(S) URLs, protocol-relative paths, `javascript:`/`data:` schemes,
 * traversal segments, and malformed `tab` parameters.
 */
export function isSafeInternalPushRoute(route: unknown, tab?: unknown): boolean {
  if (typeof route !== "string") {
    return false;
  }

  const trimmed = route.trim();
  if (!trimmed || !trimmed.startsWith("/") || trimmed.startsWith("//")) {
    return false;
  }

  if (CONTROL_OR_BACKSLASH_RE.test(trimmed) || SCHEME_PREFIX_RE.test(trimmed)) {
    return false;
  }

  if (trimmed.includes("..")) {
    return false;
  }

  const { pathname, search } = splitRouteParts(trimmed);
  if (!ALLOWED_PATHNAME_PATTERNS.some((pattern) => pattern.test(pathname))) {
    return false;
  }

  if (search) {
    if (/:\/\//i.test(search) || /javascript:/i.test(search) || /data:/i.test(search)) {
      return false;
    }
    const searchParams = new URLSearchParams(search);
    if (searchParams.has("tab")) {
      const inlineTabs = searchParams.getAll("tab");
      if (
        inlineTabs.length === 0 ||
        !inlineTabs.every((inlineTab) => isAllowedTabForPathname(pathname, inlineTab))
      ) {
        return false;
      }
    }
  }

  if (tab !== undefined && tab !== null) {
    if (typeof tab !== "string") {
      return false;
    }
    const cleanTab = tab.trim();
    if (cleanTab && !isAllowedTabForPathname(pathname, cleanTab)) {
      return false;
    }
  }

  return true;
}

/**
 * Resolves a validated internal Expo Router href from a notification `data` payload.
 * Returns `null` when missing or disallowed.
 */
export function resolveNotificationTargetHref(data: unknown): string | null {
  if (!data || typeof data !== "object") {
    return null;
  }

  const record = data as Record<string, unknown>;
  const route = record.route;
  const tab = record.tab;

  if (!isSafeInternalPushRoute(route, tab)) {
    return null;
  }

  const { pathname, search } = splitRouteParts(String(route).trim());
  const params = new URLSearchParams(search);
  const rawEventType = record.event_type ?? record.eventType;
  const normalizedEventType =
    typeof rawEventType === "string" ? rawEventType.trim().toUpperCase() : "";

  const effectiveTab =
    typeof tab === "string" && tab.trim()
      ? tab.trim()
      : (params.get("tab")?.trim() ?? "");

  if (effectiveTab) {
    const normalizedTab =
      normalizedEventType === "NEW_RED_FLAG_TRIGGERED" &&
      effectiveTab.toLowerCase() === "risk"
        ? "quality"
        : effectiveTab;
    params.set("tab", normalizedTab);
  }

  const qs = params.toString();
  return qs ? `${pathname}?${qs}` : pathname;
}

export function extractNotificationData(response: unknown): Record<string, unknown> | null {
  if (!response || typeof response !== "object") {
    return null;
  }
  const resp = response as {
    notification?: {
      request?: {
        identifier?: unknown;
        content?: {
          data?: unknown;
        };
      };
    };
  };
  const data = resp.notification?.request?.content?.data;
  if (!data || typeof data !== "object") {
    return null;
  }
  return data as Record<string, unknown>;
}
