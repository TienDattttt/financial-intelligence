import {
  AUTH_SESSION_STORAGE_KEY,
  INSTALL_MARKER_KEY,
  isSessionExpired,
  isSessionExpiringSoon,
  parseStoredSessionRecord,
  serializeStoredSessionRecord,
  type StoredSessionRecord,
  type StoredUserSummary,
} from "./token-storage-core";

export {
  AUTH_SESSION_STORAGE_KEY,
  INSTALL_MARKER_KEY,
  isSessionExpired,
  isSessionExpiringSoon,
};
export type { StoredSessionRecord, StoredUserSummary };

const WEB_INSTALL_MARKER_STORAGE_KEY = "finintel_install_marker_v1";

let memoryInstallMarker: string | null = null;
let memorySessionRaw: string | null = null;
let bootstrapFlight: Promise<StoredSessionRecord | null> | null = null;

function getSafeLocalStorage(): Storage | null {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      return window.localStorage;
    }
  } catch {
    // Restricted storage falls back to in-memory marker.
  }
  return null;
}

function getSafeSessionStorage(): Storage | null {
  try {
    if (typeof window !== "undefined" && window.sessionStorage) {
      return window.sessionStorage;
    }
  } catch {
    // Restricted storage falls back to in-memory session state.
  }
  return null;
}

export function resetTokenStorageForTests(): void {
  memoryInstallMarker = null;
  memorySessionRaw = null;
  bootstrapFlight = null;
}

export async function hasInstallMarker(): Promise<boolean> {
  const storage = getSafeLocalStorage();
  if (storage) {
    try {
      const value = storage.getItem(WEB_INSTALL_MARKER_STORAGE_KEY);
      if (value) {
        memoryInstallMarker = value;
        return true;
      }
      return false;
    } catch {
      // Fall through to memory fallback.
    }
  }
  return Boolean(memoryInstallMarker);
}

export async function ensureInstallMarker(): Promise<void> {
  memoryInstallMarker = "1";
  const storage = getSafeLocalStorage();
  if (storage) {
    try {
      storage.setItem(WEB_INSTALL_MARKER_STORAGE_KEY, "1");
    } catch {
      // Ignore restricted web storage errors.
    }
  }
}

export async function readStoredSession(): Promise<StoredSessionRecord | null> {
  const storage = getSafeSessionStorage();
  if (storage) {
    try {
      const raw = storage.getItem(AUTH_SESSION_STORAGE_KEY);
      if (raw !== null) {
        memorySessionRaw = raw;
        return parseStoredSessionRecord(raw);
      }
      return null;
    } catch {
      // Fall through to memory fallback.
    }
  }
  return parseStoredSessionRecord(memorySessionRaw);
}

export async function writeStoredSession(record: StoredSessionRecord): Promise<void> {
  const serialized = serializeStoredSessionRecord(record);
  memorySessionRaw = serialized;
  const storage = getSafeSessionStorage();
  if (storage) {
    try {
      storage.setItem(AUTH_SESSION_STORAGE_KEY, serialized);
    } catch {
      // Ignore restricted web storage errors.
    }
  }
}

export async function clearStoredSession(): Promise<void> {
  memorySessionRaw = null;
  const storage = getSafeSessionStorage();
  if (storage) {
    try {
      storage.removeItem(AUTH_SESSION_STORAGE_KEY);
    } catch {
      // Ignore restricted web storage errors.
    }
  }
}

export async function bootstrapTokenStorage(): Promise<StoredSessionRecord | null> {
  if (bootstrapFlight) {
    return bootstrapFlight;
  }

  const run = (async (): Promise<StoredSessionRecord | null> => {
    const markerExists = await hasInstallMarker();
    if (!markerExists) {
      await clearStoredSession();
      await ensureInstallMarker();
      return null;
    }

    const stored = await readStoredSession();
    if (!stored) {
      return null;
    }

    if (isSessionExpired(stored.expiresAt, stored.maxExpiresAt)) {
      await clearStoredSession();
      return null;
    }

    return stored;
  })().finally(() => {
    if (bootstrapFlight === run) {
      bootstrapFlight = null;
    }
  });

  bootstrapFlight = run;
  return run;
}
