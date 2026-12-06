import {
  MOBILE_CSRF_HEADER_NAME,
  MOBILE_CSRF_HEADER_VALUE,
  PIN_SNAPSHOT_HEADER_NAME,
  RESPONSE_SNAPSHOT_HEADER_NAME,
  resolveApiBaseUrl,
} from "./config";
import { sanitizeClientError } from "./sanitizer";

export const PROACTIVE_REFRESH_WINDOW_MS = 48 * 60 * 60 * 1000;

const UNPINNED_PATHS = new Set<string>([
  "/api/v1/health",
  "/api/v2/meta/periods",
  "/health/live",
  "/health/ready",
]);

const AUTH_NO_REFRESH_PATHS = new Set<string>([
  "/api/v3/auth/mobile/refresh",
  "/api/v3/auth/mobile/login",
]);

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly snapshotId?: string | null;

  constructor(
    status: number,
    message: string,
    code?: string,
    snapshotId?: string | null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.snapshotId = snapshotId;
  }
}

export interface ApiAuthHandlers {
  getAccessToken?: () => Promise<string | null> | string | null;
  shouldRefreshBeforeRequest?: () => Promise<boolean> | boolean;
  refreshAccessToken?: () => Promise<string | null>;
  onAuthFailure?: () => Promise<void> | void;
}

export interface ApiRequestOptions {
  skipSnapshotPin?: boolean;
  skipAuthRefresh?: boolean;
  baseUrl?: string;
}

interface SnapshotSubscriberRecord {
  callback: (snapshotId: string) => void;
  debounceMs: number;
  lastDelivered: string | null;
  pending: string | null;
  timer: ReturnType<typeof setTimeout> | null;
}

const snapshotSubscribers = new Set<SnapshotSubscriberRecord>();
let pinnedSnapshotId: string | null = null;
let authHandlers: ApiAuthHandlers = {};
let inFlightRefresh: Promise<string | null> | null = null;

export function configureApiAuthHandlers(handlers: ApiAuthHandlers): void {
  authHandlers = { ...handlers };
}

export function getPinnedSnapshotId(): string | null {
  return pinnedSnapshotId;
}

export function setPinnedSnapshotId(snapshotId: string | null): void {
  const cleaned = typeof snapshotId === "string" ? snapshotId.trim() : "";
  pinnedSnapshotId = cleaned || null;
}

export function subscribeObservedSnapshotId(
  callback: (snapshotId: string) => void,
  debounceMs = 150,
): () => void {
  const record: SnapshotSubscriberRecord = {
    callback,
    debounceMs: Math.max(0, debounceMs),
    lastDelivered: null,
    pending: null,
    timer: null,
  };
  snapshotSubscribers.add(record);
  return () => {
    if (record.timer !== null) {
      clearTimeout(record.timer);
      record.timer = null;
    }
    snapshotSubscribers.delete(record);
  };
}

export function resetApiClientForTests(): void {
  for (const record of snapshotSubscribers) {
    if (record.timer !== null) {
      clearTimeout(record.timer);
      record.timer = null;
    }
  }
  snapshotSubscribers.clear();
  pinnedSnapshotId = null;
  authHandlers = {};
  inFlightRefresh = null;
}

function normalizeRoutePath(path: string): string {
  const raw = path.trim();
  const qIndex = raw.indexOf("?");
  const withoutQuery = qIndex >= 0 ? raw.slice(0, qIndex) : raw;
  if (/^https?:\/\//i.test(withoutQuery)) {
    try {
      return new URL(withoutQuery).pathname;
    } catch {
      return withoutQuery;
    }
  }
  return withoutQuery.startsWith("/") ? withoutQuery : `/${withoutQuery}`;
}

function buildRequestUrl(path: string, explicitBaseUrl?: string): string {
  const trimmed = path.trim();
  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }
  const normalizedPath = trimmed.startsWith("/") ? trimmed : `/${trimmed}`;
  return `${resolveApiBaseUrl(explicitBaseUrl)}${normalizedPath}`;
}

function observeResponseSnapshotHeader(res: Response): string | null {
  const raw = res.headers.get(RESPONSE_SNAPSHOT_HEADER_NAME);
  if (!raw) return null;
  const cleaned = raw.trim();
  if (!cleaned) return null;
  pinnedSnapshotId = cleaned;

  for (const record of snapshotSubscribers) {
    if (cleaned === record.lastDelivered && record.timer === null) {
      continue;
    }
    record.pending = cleaned;
    if (record.timer !== null) {
      clearTimeout(record.timer);
    }
    record.timer = setTimeout(() => {
      record.timer = null;
      const next = record.pending;
      if (next && next !== record.lastDelivered) {
        record.lastDelivered = next;
        record.callback(next);
      }
    }, record.debounceMs);
  }
  return cleaned;
}

async function defaultMobileRefreshRequest(
  currentToken: string | null,
  explicitBaseUrl?: string,
): Promise<string | null> {
  if (!currentToken) {
    return null;
  }
  try {
    const res = await fetch(buildRequestUrl("/api/v3/auth/mobile/refresh", explicitBaseUrl), {
      method: "POST",
      credentials: "omit",
      headers: {
        Accept: "application/json",
        [MOBILE_CSRF_HEADER_NAME]: MOBILE_CSRF_HEADER_VALUE,
        Authorization: `Bearer ${currentToken}`,
      },
    });
    if (!res.ok) {
      return null;
    }
    const payload = (await res.json()) as { session_token?: unknown };
    if (typeof payload.session_token === "string" && payload.session_token.trim()) {
      return payload.session_token.trim();
    }
    return null;
  } catch {
    return null;
  }
}

export function refreshAccessTokenSingleFlight(
  failedToken?: string | null,
  explicitBaseUrl?: string,
): Promise<string | null> {
  if (inFlightRefresh) {
    return inFlightRefresh;
  }

  const flight: Promise<string | null> = (async (): Promise<string | null> => {
    const latestToken = (await authHandlers.getAccessToken?.()) ?? null;
    if (failedToken && latestToken && latestToken !== failedToken) {
      return latestToken;
    }

    try {
      const nextToken = authHandlers.refreshAccessToken
        ? await authHandlers.refreshAccessToken()
        : await defaultMobileRefreshRequest(latestToken ?? failedToken ?? null, explicitBaseUrl);

      if (typeof nextToken === "string" && nextToken.trim()) {
        return nextToken.trim();
      }
      await authHandlers.onAuthFailure?.();
      return null;
    } catch {
      await authHandlers.onAuthFailure?.();
      return null;
    }
  })().finally(() => {
    if (inFlightRefresh === flight) {
      inFlightRefresh = null;
    }
  });

  inFlightRefresh = flight;
  return flight;
}

async function parseErrorDetail(res: Response): Promise<string> {
  try {
    const payload = (await res.json()) as { detail?: unknown; message?: unknown };
    if (typeof payload.detail === "string") {
      return payload.detail;
    }
    if (typeof payload.message === "string") {
      return payload.message;
    }
  } catch {
    // Non-JSON or empty body falls back to status message in sanitizer.
  }
  return "";
}

async function executeRequest<T>(
  path: string,
  init: RequestInit | undefined,
  opts: ApiRequestOptions | undefined,
  state: {
    overrideToken?: string;
    hasRetriedAuth: boolean;
    hasRetriedSnapshotPin: boolean;
  },
): Promise<T> {
  const routePath = normalizeRoutePath(path);
  const skipRefresh =
    Boolean(opts?.skipAuthRefresh) || AUTH_NO_REFRESH_PATHS.has(routePath);

  let token = state.overrideToken ?? (await authHandlers.getAccessToken?.()) ?? null;
  if (
    !state.overrideToken &&
    !state.hasRetriedAuth &&
    !skipRefresh &&
    token &&
    authHandlers.shouldRefreshBeforeRequest
  ) {
    const shouldPreRefresh = await authHandlers.shouldRefreshBeforeRequest();
    if (shouldPreRefresh) {
      const refreshed = await refreshAccessTokenSingleFlight(token, opts?.baseUrl);
      if (refreshed) {
        token = refreshed;
      }
    }
  }

  const headers = new Headers(init?.headers);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  headers.set(MOBILE_CSRF_HEADER_NAME, MOBILE_CSRF_HEADER_VALUE);

  if (typeof init?.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const shouldPinSnapshot =
    !opts?.skipSnapshotPin &&
    !UNPINNED_PATHS.has(routePath) &&
    pinnedSnapshotId !== null;
  if (shouldPinSnapshot && pinnedSnapshotId) {
    headers.set(PIN_SNAPSHOT_HEADER_NAME, pinnedSnapshotId);
  } else {
    headers.delete(PIN_SNAPSHOT_HEADER_NAME);
  }

  let res: Response;
  try {
    res = await fetch(buildRequestUrl(path, opts?.baseUrl), {
      ...init,
      credentials: "omit",
      headers,
    });
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      throw err;
    }
    throw new ApiError(
      0,
      sanitizeClientError(err instanceof Error ? err.message : "", 0),
      "NETWORK_ERROR",
    );
  }

  const observedSnap = observeResponseSnapshotHeader(res);

  // Stale-snapshot GC rollover recovery: clear pin and retry once transparently.
  if (
    shouldPinSnapshot &&
    !state.hasRetriedSnapshotPin &&
    (res.status === 410 || res.status === 404)
  ) {
    pinnedSnapshotId = null;
    return executeRequest<T>(path, init, opts, {
      ...state,
      hasRetriedSnapshotPin: true,
    });
  }

  // Single-flight 401 refresh + replay.
  if (res.status === 401 && !state.hasRetriedAuth && !skipRefresh) {
    const refreshedToken = await refreshAccessTokenSingleFlight(token, opts?.baseUrl);
    if (refreshedToken) {
      return executeRequest<T>(path, init, opts, {
        overrideToken: refreshedToken,
        hasRetriedAuth: true,
        hasRetriedSnapshotPin: state.hasRetriedSnapshotPin,
      });
    }
  }

  if (!res.ok) {
    const detail = await parseErrorDetail(res);
    throw new ApiError(
      res.status,
      sanitizeClientError(detail, res.status),
      undefined,
      observedSnap,
    );
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return (await res.json()) as T;
}

/**
 * Canonical mobile HTTP client enforcing `credentials: "omit"`, CSRF protection,
 * snapshot pinning with rollover recovery, single-flight session refresh, and VN error sanitization.
 */
export async function apiRequest<T>(
  path: string,
  init?: RequestInit,
  opts?: ApiRequestOptions,
): Promise<T> {
  return executeRequest<T>(path, init, opts, {
    hasRetriedAuth: false,
    hasRetriedSnapshotPin: false,
  });
}
