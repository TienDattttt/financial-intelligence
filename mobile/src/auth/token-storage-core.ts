import { PROACTIVE_REFRESH_WINDOW_MS } from "@/api/client";
import type { components } from "@/types/api.generated";

export type UserRole = components["schemas"]["UserRole"];

export const AUTH_SESSION_STORAGE_KEY = "finintel_mobile_session_v1";
export const INSTALL_MARKER_KEY = "install_marker";

export interface StoredUserSummary {
  readonly user_id: string;
  readonly email: string;
  readonly display_name: string;
  readonly role: UserRole;
}

export interface StoredSessionRecord {
  readonly sessionToken: string;
  readonly expiresAt: string;
  readonly maxExpiresAt: string;
  readonly userSummary?: StoredUserSummary | null;
}

function isValidRole(value: unknown): value is UserRole {
  return value === "USER" || value === "RESEARCHER" || value === "INTERNAL_OPS";
}

export function parseStoredSessionRecord(raw: string | null): StoredSessionRecord | null {
  if (!raw) {
    return null;
  }
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    if (
      typeof parsed !== "object" ||
      parsed === null ||
      typeof parsed.sessionToken !== "string" ||
      !parsed.sessionToken.trim() ||
      typeof parsed.expiresAt !== "string" ||
      typeof parsed.maxExpiresAt !== "string"
    ) {
      return null;
    }
    let userSummary: StoredUserSummary | null = null;
    if (parsed.userSummary && typeof parsed.userSummary === "object") {
      const summary = parsed.userSummary as Record<string, unknown>;
      if (
        typeof summary.user_id === "string" &&
        typeof summary.email === "string" &&
        typeof summary.display_name === "string" &&
        isValidRole(summary.role)
      ) {
        userSummary = {
          user_id: summary.user_id,
          email: summary.email,
          display_name: summary.display_name,
          role: summary.role,
        };
      }
    }
    return {
      sessionToken: parsed.sessionToken.trim(),
      expiresAt: parsed.expiresAt,
      maxExpiresAt: parsed.maxExpiresAt,
      userSummary,
    };
  } catch {
    return null;
  }
}

export function serializeStoredSessionRecord(record: StoredSessionRecord): string {
  const compact: StoredSessionRecord = {
    sessionToken: record.sessionToken.trim(),
    expiresAt: record.expiresAt,
    maxExpiresAt: record.maxExpiresAt,
    userSummary: record.userSummary
      ? {
          user_id: record.userSummary.user_id,
          email: record.userSummary.email,
          display_name: record.userSummary.display_name.slice(0, 80),
          role: record.userSummary.role,
        }
      : null,
  };
  return JSON.stringify(compact);
}

/**
 * Returns true if either `expiresAt` or `maxExpiresAt` is invalid or already elapsed.
 */
export function isSessionExpired(
  expiresAtIso: string | null | undefined,
  maxExpiresAtIso?: string | null,
  nowMs: number = Date.now(),
): boolean {
  if (!expiresAtIso) {
    return true;
  }
  const expiresMs = Date.parse(expiresAtIso);
  if (!Number.isFinite(expiresMs) || expiresMs <= nowMs) {
    return true;
  }
  if (maxExpiresAtIso) {
    const maxExpiresMs = Date.parse(maxExpiresAtIso);
    if (!Number.isFinite(maxExpiresMs) || maxExpiresMs <= nowMs) {
      return true;
    }
  }
  return false;
}

/**
 * Returns true when an active session is within the < 48-hour proactive silent refresh window
 * and has not already reached its `maxExpiresAt` ceiling (avoiding refresh loops on days 29–30).
 */
export function isSessionExpiringSoon(
  expiresAtIso: string | null | undefined,
  maxExpiresAtIso?: string | null,
  nowMs: number = Date.now(),
): boolean {
  if (!expiresAtIso) {
    return false;
  }
  const expiresMs = Date.parse(expiresAtIso);
  if (!Number.isFinite(expiresMs)) {
    return false;
  }
  if (maxExpiresAtIso) {
    const maxExpiresMs = Date.parse(maxExpiresAtIso);
    if (Number.isFinite(maxExpiresMs) && expiresMs >= maxExpiresMs - 60_000) {
      return false;
    }
  }
  const remainingMs = expiresMs - nowMs;
  return remainingMs > 0 && remainingMs < PROACTIVE_REFRESH_WINDOW_MS;
}
