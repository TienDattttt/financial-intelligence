export const DEFAULT_API_BASE_URL = "http://127.0.0.1:8010";

export const MOBILE_CSRF_HEADER_NAME = "X-Requested-With";
export const MOBILE_CSRF_HEADER_VALUE = "FinIntel-Mobile";
export const PIN_SNAPSHOT_HEADER_NAME = "X-Pin-Snapshot-ID";
export const PIN_SNAPSHOT_STRICT_HEADER_NAME = "X-Pin-Snapshot-Strict";
export const IDEMPOTENCY_KEY_HEADER_NAME = "Idempotency-Key";
export const RESPONSE_SNAPSHOT_HEADER_NAME = "X-Snapshot-ID";

/**
 * Resolves the backend API base URL from explicit override, `EXPO_PUBLIC_API_BASE_URL`,
 * or the local Stage D serving default (`http://127.0.0.1:8010`).
 */
export function resolveApiBaseUrl(explicitBaseUrl?: string): string {
  const candidate =
    typeof explicitBaseUrl === "string"
      ? explicitBaseUrl
      : process.env.EXPO_PUBLIC_API_BASE_URL;
  const trimmed = typeof candidate === "string" ? candidate.trim() : "";
  if (!trimmed) {
    return DEFAULT_API_BASE_URL;
  }
  return trimmed.replace(/\/+$/, "") || DEFAULT_API_BASE_URL;
}
