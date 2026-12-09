import {
  IDEMPOTENCY_KEY_HEADER_NAME,
  MOBILE_CSRF_HEADER_NAME,
  MOBILE_CSRF_HEADER_VALUE,
  PIN_SNAPSHOT_HEADER_NAME,
  PIN_SNAPSHOT_STRICT_HEADER_NAME,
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
  "/api/v3/auth/google/mobile-exchange",
  "/api/v3/auth/google/status",
]);

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly errorCode?: string;
  readonly retryAfterSec?: number | null;
  readonly snapshotId?: string | null;

  constructor(
    status: number,
    message: string,
    code?: string,
    snapshotId?: string | null,
    retryAfterSec?: number | null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.errorCode = code;
    this.snapshotId = snapshotId;
    this.retryAfterSec = retryAfterSec ?? null;
  }
}

export const ApiClientError = ApiError;

export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  if (
    error instanceof ApiError &&
    error.status >= 400 &&
    error.status < 500 &&
    error.status !== 408 &&
    error.status !== 429
  ) {
    return false;
  }
  return failureCount < 2;
}

export interface ApiAuthHandlers {
  getAccessToken?: () => Promise<string | null> | string | null;
  shouldRefreshBeforeRequest?: () => Promise<boolean> | boolean;
  refreshAccessToken?: () => Promise<string | null>;
  onTokensRotated?: (newToken: string) => Promise<void> | void;
  onAuthFailure?: () => Promise<void> | void;
}

export interface ApiRequestOptions {
  skipSnapshotPin?: boolean;
  strictSnapshotPin?: boolean;
  noRetry?: boolean;
  idempotencyKey?: string;
  skipAuthRefresh?: boolean;
  baseUrl?: string;
}

export interface BinaryResponse {
  readonly data: ArrayBuffer;
  readonly contentType: string | null;
  readonly contentDisposition: string | null;
  readonly filename: string | null;
  readonly snapshotId: string | null;
}

interface SnapshotSubscriberRecord {
  callback: (snapshotId: string) => void;
  debounceMs: number;
  lastDelivered: string | null;
  pending: string | null;
  timer: ReturnType<typeof setTimeout> | null;
}

interface RefreshOutcome {
  token: string | null;
  authRejected: boolean;
  transientError: boolean;
}

const snapshotSubscribers = new Set<SnapshotSubscriberRecord>();
let pinnedSnapshotId: string | null = null;
let authHandlers: ApiAuthHandlers = {};
let inFlightRefresh: Promise<RefreshOutcome> | null = null;
let authEpoch = 0;
let refreshEpoch = 0;
let lastRefreshedToken: { epoch: number; token: string } | null = null;

export function advanceApiAuthEpoch(): number {
  authEpoch += 1;
  lastRefreshedToken = null;
  inFlightRefresh = null;
  return authEpoch;
}

export function configureApiAuthHandlers(handlers: ApiAuthHandlers): void {
  authEpoch += 1;
  authHandlers = { ...handlers };
  lastRefreshedToken = null;
  inFlightRefresh = null;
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
  authEpoch = 0;
  refreshEpoch = 0;
  lastRefreshedToken = null;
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
): Promise<RefreshOutcome> {
  if (!currentToken) {
    return { token: null, authRejected: true, transientError: false };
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
    if (res.status === 401 || res.status === 403) {
      return { token: null, authRejected: true, transientError: false };
    }
    if (!res.ok) {
      return { token: null, authRejected: false, transientError: true };
    }
    const payload = (await res.json()) as { session_token?: unknown };
    if (typeof payload.session_token === "string" && payload.session_token.trim()) {
      return {
        token: payload.session_token.trim(),
        authRejected: false,
        transientError: false,
      };
    }
    return { token: null, authRejected: true, transientError: false };
  } catch {
    return { token: null, authRejected: false, transientError: true };
  }
}

async function notifyAuthFailure(expectedAuthEpoch?: number): Promise<void> {
  if (expectedAuthEpoch !== undefined && expectedAuthEpoch !== authEpoch) {
    return;
  }
  lastRefreshedToken = null;
  await authHandlers.onAuthFailure?.();
}

async function recordRotatedToken(nextToken: string): Promise<string> {
  const trimmedToken = nextToken.trim();
  const nextEpoch = refreshEpoch + 1;
  refreshEpoch = nextEpoch;
  lastRefreshedToken = { epoch: nextEpoch, token: trimmedToken };
  try {
    await authHandlers.onTokensRotated?.(trimmedToken);
  } catch {
    // Best-effort rotation hook; never leave refreshEpoch half-mutated or abort valid replay.
  }
  return trimmedToken;
}

function runSingleFlightRefreshOutcome(
  failedToken?: string | null,
  explicitBaseUrl?: string,
  epochAtRequestStart?: number,
  authEpochAtRequestStart?: number,
): Promise<RefreshOutcome> {
  if (authEpochAtRequestStart !== undefined && authEpochAtRequestStart !== authEpoch) {
    return Promise.resolve({ token: null, authRejected: true, transientError: false });
  }
  if (inFlightRefresh) {
    return inFlightRefresh;
  }

  const flightAuthEpoch = authEpochAtRequestStart ?? authEpoch;

  const flight: Promise<RefreshOutcome> = (async (): Promise<RefreshOutcome> => {
    const hasTokenGetter = typeof authHandlers.getAccessToken === "function";
    const latestToken = (await authHandlers.getAccessToken?.()) ?? null;
    if (epochAtRequestStart !== undefined && refreshEpoch > epochAtRequestStart) {
      if (latestToken && (!failedToken || latestToken !== failedToken)) {
        return { token: latestToken, authRejected: false, transientError: false };
      }
      // Never resurrect lastRefreshedToken if getAccessToken() explicitly cleared to null/empty.
      if (
        (!hasTokenGetter || Boolean(latestToken)) &&
        lastRefreshedToken &&
        lastRefreshedToken.epoch > epochAtRequestStart &&
        (!failedToken || lastRefreshedToken.token !== failedToken)
      ) {
        return {
          token: lastRefreshedToken.token,
          authRejected: false,
          transientError: false,
        };
      }
    }

    if (authHandlers.refreshAccessToken) {
      try {
        const nextToken = await authHandlers.refreshAccessToken();
        if (flightAuthEpoch !== authEpoch) {
          return { token: null, authRejected: true, transientError: false };
        }
        if (typeof nextToken === "string" && nextToken.trim()) {
          const trimmedToken = await recordRotatedToken(nextToken);
          return {
            token: trimmedToken,
            authRejected: false,
            transientError: false,
          };
        }
        await notifyAuthFailure(flightAuthEpoch);
        return { token: null, authRejected: true, transientError: false };
      } catch (err) {
        const isConfirmedAuthError =
          err instanceof ApiError && (err.status === 401 || err.status === 403);
        if (isConfirmedAuthError) {
          await notifyAuthFailure(flightAuthEpoch);
          return { token: null, authRejected: true, transientError: false };
        }
        return { token: null, authRejected: false, transientError: true };
      }
    }

    const outcome = await defaultMobileRefreshRequest(
      failedToken ?? latestToken ?? null,
      explicitBaseUrl,
    );
    if (flightAuthEpoch !== authEpoch) {
      return { token: null, authRejected: true, transientError: false };
    }
    if (outcome.token) {
      const trimmedToken = await recordRotatedToken(outcome.token);
      return {
        token: trimmedToken,
        authRejected: false,
        transientError: false,
      };
    }
    if (outcome.authRejected) {
      await notifyAuthFailure(flightAuthEpoch);
    }
    return outcome;
  })().finally(() => {
    if (inFlightRefresh === flight) {
      inFlightRefresh = null;
    }
  });

  inFlightRefresh = flight;
  return flight;
}

export async function refreshAccessTokenSingleFlight(
  failedToken?: string | null,
  explicitBaseUrl?: string,
): Promise<string | null> {
  const outcome = await runSingleFlightRefreshOutcome(failedToken, explicitBaseUrl);
  return outcome.token;
}

function parseRetryAfterHeader(res: Response): number | null {
  const raw = res.headers.get("Retry-After");
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (/^\d+$/.test(trimmed)) {
    const secs = Number.parseInt(trimmed, 10);
    return Number.isFinite(secs) && secs >= 0 ? secs : null;
  }
  const parsedDate = Date.parse(trimmed);
  if (Number.isFinite(parsedDate)) {
    return Math.max(0, Math.ceil((parsedDate - Date.now()) / 1000));
  }
  return null;
}

async function parseErrorPayload(res: Response): Promise<{
  readonly detail: string;
  readonly errorCode?: string;
  readonly retryAfterSec: number | null;
}> {
  let detail = "";
  let errorCode: string | undefined;
  let retryAfterSec = parseRetryAfterHeader(res);
  try {
    const payload = (await res.json()) as {
      detail?: unknown;
      message?: unknown;
      error_code?: unknown;
      retry_after_seconds?: unknown;
    };
    if (typeof payload.detail === "string") {
      detail = payload.detail;
    } else if (typeof payload.message === "string") {
      detail = payload.message;
    }
    if (typeof payload.error_code === "string" && payload.error_code.trim()) {
      errorCode = payload.error_code.trim();
    }
    if (
      retryAfterSec === null &&
      typeof payload.retry_after_seconds === "number" &&
      Number.isFinite(payload.retry_after_seconds) &&
      payload.retry_after_seconds >= 0
    ) {
      retryAfterSec = Math.ceil(payload.retry_after_seconds);
    }
  } catch {
    // Non-JSON or empty body falls back to status message in sanitizer.
  }
  return { detail, errorCode, retryAfterSec };
}

function parseContentDispositionFilename(header: string | null): string | null {
  if (!header) return null;
  const utf8Match = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header);
  const rawMatch = utf8Match ?? /filename\s*=\s*"?([^";]+)"?/i.exec(header);
  if (!rawMatch?.[1]) return null;
  let decoded = rawMatch[1].trim();
  try {
    decoded = decodeURIComponent(decoded);
  } catch {
    // Keep raw token if percent-decoding fails.
  }
  const safeBase = decoded.replace(/[\\/]+/g, "_").replace(/\.\.+/g, ".").trim();
  return safeBase || null;
}

async function readBinaryBody(res: Response): Promise<ArrayBuffer> {
  if (typeof res.arrayBuffer === "function") {
    return res.arrayBuffer();
  }
  if (typeof res.blob === "function") {
    const blob = await res.blob();
    if (typeof blob.arrayBuffer === "function") {
      return blob.arrayBuffer();
    }
  }
  throw new ApiError(0, sanitizeClientError("", 0), "BINARY_UNSUPPORTED");
}

async function executeRequest<T>(
  path: string,
  init: RequestInit | undefined,
  opts: ApiRequestOptions | undefined,
  state: {
    overrideToken?: string;
    hasRetriedAuth: boolean;
    hasRetriedSnapshotPin: boolean;
    responseMode: "json" | "binary";
  },
): Promise<T> {
  const routePath = normalizeRoutePath(path);
  const skipRefresh =
    Boolean(opts?.skipAuthRefresh) || AUTH_NO_REFRESH_PATHS.has(routePath);

  let token = state.overrideToken ?? (await authHandlers.getAccessToken?.()) ?? null;
  const epochAtRequestStart = refreshEpoch;
  const authEpochAtRequestStart = authEpoch;
  let preRefreshRejected = false;
  let preRefreshTransientError = false;

  if (
    !state.overrideToken &&
    !state.hasRetriedAuth &&
    !skipRefresh &&
    token &&
    authHandlers.shouldRefreshBeforeRequest
  ) {
    const shouldPreRefresh = await authHandlers.shouldRefreshBeforeRequest();
    if (shouldPreRefresh) {
      const outcome = await runSingleFlightRefreshOutcome(
        token,
        opts?.baseUrl,
        epochAtRequestStart,
        authEpochAtRequestStart,
      );
      if (outcome.token) {
        token = outcome.token;
      } else if (outcome.authRejected) {
        preRefreshRejected = true;
        throw new ApiError(401, sanitizeClientError("", 401));
      } else if (outcome.transientError) {
        preRefreshTransientError = true;
      }
      // On transient network/5xx errors during <48h pre-refresh, proceed with unexpired token.
    }
  }

  const headers = new Headers(init?.headers);
  if (!headers.has("Accept")) {
    headers.set(
      "Accept",
      state.responseMode === "binary"
        ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/octet-stream, application/json"
        : "application/json",
    );
  }
  headers.set(MOBILE_CSRF_HEADER_NAME, MOBILE_CSRF_HEADER_VALUE);
  const cleanedIdempotencyKey = opts?.idempotencyKey?.trim();
  if (cleanedIdempotencyKey) {
    headers.set(IDEMPOTENCY_KEY_HEADER_NAME, cleanedIdempotencyKey);
  }

  if (typeof FormData !== "undefined" && init?.body instanceof FormData) {
    headers.delete("Content-Type");
  } else if (typeof init?.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  if (state.overrideToken) {
    headers.set("Authorization", `Bearer ${state.overrideToken}`);
  } else if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const sentAuthHeader = headers.get("Authorization")?.trim() ?? "";
  const hadAuthToken = /^Bearer\s+\S+/i.test(sentAuthHeader);
  const usedToken =
    state.overrideToken ??
    (hadAuthToken ? sentAuthHeader.replace(/^Bearer\s+/i, "").trim() : null);

  const sentPinnedSnapshotId =
    !opts?.skipSnapshotPin &&
    !UNPINNED_PATHS.has(routePath) &&
    pinnedSnapshotId !== null
      ? pinnedSnapshotId
      : null;
  if (sentPinnedSnapshotId) {
    headers.set(PIN_SNAPSHOT_HEADER_NAME, sentPinnedSnapshotId);
  } else {
    headers.delete(PIN_SNAPSHOT_HEADER_NAME);
  }
  if (opts?.strictSnapshotPin) {
    headers.set(PIN_SNAPSHOT_STRICT_HEADER_NAME, "1");
  }
  const requestMethod = (init?.method ?? "GET").trim().toUpperCase();
  const isIdempotentRead = requestMethod === "GET" || requestMethod === "HEAD";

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
  // Restrict 404 rollover retry to idempotent GET/HEAD reads; disable entirely when
  // `strictSnapshotPin` or `noRetry` is requested (fail-closed V4 snapshot pinning).
  if (
    !opts?.strictSnapshotPin &&
    !opts?.noRetry &&
    sentPinnedSnapshotId !== null &&
    !state.hasRetriedSnapshotPin &&
    (res.status === 410 || (res.status === 404 && isIdempotentRead))
  ) {
    if (pinnedSnapshotId === sentPinnedSnapshotId) {
      pinnedSnapshotId = null;
    }
    return executeRequest<T>(path, init, opts, {
      ...state,
      hasRetriedSnapshotPin: true,
    });
  }

  // Single-flight 401 refresh + replay (only when an auth token was actually sent).
  if (
    res.status === 401 &&
    hadAuthToken &&
    !state.hasRetriedAuth &&
    !skipRefresh
  ) {
    if (authEpochAtRequestStart !== authEpoch) {
      throw new ApiError(401, sanitizeClientError("", 401), undefined, observedSnap);
    }
    if (preRefreshRejected) {
      await notifyAuthFailure(authEpochAtRequestStart);
    } else {
      const outcome = await runSingleFlightRefreshOutcome(
        usedToken,
        opts?.baseUrl,
        epochAtRequestStart,
        authEpochAtRequestStart,
      );
      if (outcome.token) {
        return executeRequest<T>(path, init, opts, {
          overrideToken: outcome.token,
          hasRetriedAuth: true,
          hasRetriedSnapshotPin: state.hasRetriedSnapshotPin,
          responseMode: state.responseMode,
        });
      }
      void preRefreshTransientError;
    }
  }

  if (!res.ok) {
    const parsedError = await parseErrorPayload(res);
    throw new ApiError(
      res.status,
      sanitizeClientError(parsedError.detail, res.status),
      parsedError.errorCode,
      observedSnap,
      parsedError.retryAfterSec,
    );
  }

  if (state.responseMode === "binary") {
    const contentType = res.headers.get("Content-Type");
    if (contentType && /text\/html/i.test(contentType)) {
      throw new ApiError(
        res.status,
        sanitizeClientError("", 503),
        "INVALID_BINARY_CONTENT",
        observedSnap,
      );
    }
    const data = await readBinaryBody(res);
    if (data.byteLength === 0) {
      throw new ApiError(
        res.status,
        sanitizeClientError("", 0),
        "EMPTY_BINARY_EXPORT",
        observedSnap,
      );
    }
    const contentDisposition = res.headers.get("Content-Disposition");
    const result: BinaryResponse = {
      data,
      contentType,
      contentDisposition,
      filename: parseContentDispositionFilename(contentDisposition),
      snapshotId: observedSnap,
    };
    return result as T;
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
    responseMode: "json",
  });
}

/**
 * Authenticated binary download client for `.xlsx` exports, preserving single-flight
 * Bearer token refresh, CSRF headers, snapshot pinning, and status sanitization (401/429/503).
 */
export async function apiRequestBinary(
  path: string,
  init?: RequestInit,
  opts?: ApiRequestOptions,
): Promise<BinaryResponse> {
  return executeRequest<BinaryResponse>(path, init, opts, {
    hasRetriedAuth: false,
    hasRetriedSnapshotPin: false,
    responseMode: "binary",
  });
}

/**
 * Authenticated `multipart/form-data` upload client (e.g. private SME `.xlsx` upload).
 * Preserves `credentials: "omit"`, CSRF header, Bearer auth, single-flight refresh,
 * and omits `Content-Type` so `fetch` generates the multipart boundary automatically.
 */
export async function apiRequestFormData<T>(
  path: string,
  formData: FormData,
  opts?: ApiRequestOptions & { readonly signal?: AbortSignal },
): Promise<T> {
  return executeRequest<T>(
    path,
    {
      method: "POST",
      body: formData,
      signal: opts?.signal,
    },
    {
      skipSnapshotPin: opts?.skipSnapshotPin ?? true,
      skipAuthRefresh: opts?.skipAuthRefresh,
      baseUrl: opts?.baseUrl,
    },
    {
      hasRetriedAuth: false,
      hasRetriedSnapshotPin: false,
      responseMode: "json",
    },
  );
}
