import * as SecureStore from "expo-secure-store";
import { openDatabaseAsync, type SQLiteDatabase } from "expo-sqlite";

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

const INSTALL_STATE_DB_NAME = "finintel_install_state.db";

const SECURE_STORE_OPTIONS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
};

let dbPromise: Promise<SQLiteDatabase> | null = null;
let bootstrapFlight: Promise<StoredSessionRecord | null> | null = null;

async function getInstallDatabase(): Promise<SQLiteDatabase> {
  if (!dbPromise) {
    dbPromise = (async () => {
      const db = await openDatabaseAsync(INSTALL_STATE_DB_NAME);
      await db.execAsync(
        "CREATE TABLE IF NOT EXISTS install_state (" +
          "marker_key TEXT PRIMARY KEY NOT NULL, " +
          "marker_value TEXT NOT NULL, " +
          "updated_at INTEGER NOT NULL" +
          ");",
      );
      return db;
    })().catch((err) => {
      dbPromise = null;
      throw err;
    });
  }
  return dbPromise;
}

export function resetTokenStorageForTests(): void {
  dbPromise = null;
  bootstrapFlight = null;
}

export async function hasInstallMarker(): Promise<boolean> {
  const db = await getInstallDatabase();
  const row = await db.getFirstAsync<{ marker_value?: string }>(
    "SELECT marker_value FROM install_state WHERE marker_key = ? LIMIT 1;",
    [INSTALL_MARKER_KEY],
  );
  return typeof row?.marker_value === "string" && row.marker_value.length > 0;
}

export async function ensureInstallMarker(): Promise<void> {
  const db = await getInstallDatabase();
  await db.runAsync(
    "INSERT OR REPLACE INTO install_state (marker_key, marker_value, updated_at) VALUES (?, ?, ?);",
    [INSTALL_MARKER_KEY, "1", Date.now()],
  );
}

export async function readStoredSession(): Promise<StoredSessionRecord | null> {
  try {
    const raw = await SecureStore.getItemAsync(AUTH_SESSION_STORAGE_KEY, SECURE_STORE_OPTIONS);
    return parseStoredSessionRecord(raw);
  } catch {
    return null;
  }
}

export async function writeStoredSession(record: StoredSessionRecord): Promise<void> {
  const serialized = serializeStoredSessionRecord(record);
  await SecureStore.setItemAsync(AUTH_SESSION_STORAGE_KEY, serialized, SECURE_STORE_OPTIONS);
}

export async function clearStoredSession(): Promise<void> {
  try {
    await SecureStore.deleteItemAsync(AUTH_SESSION_STORAGE_KEY, SECURE_STORE_OPTIONS);
  } catch {
    // Best-effort cleanup if Keychain item was already absent or invalidated.
  }
}

/**
 * Fresh-install Keychain guard: verifies SQLite `install_marker` BEFORE trusting Keychain tokens.
 * On reinstall (SQLite wiped while iOS Keychain persisted), purges stale tokens, writes the marker,
 * and returns `null` so the app always boots cleanly into Guest (`S05`).
 */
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
