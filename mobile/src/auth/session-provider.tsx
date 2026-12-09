import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { AppState, type AppStateStatus, Platform } from "react-native";
import type { QueryClient } from "@tanstack/react-query";
import * as SplashScreen from "expo-splash-screen";

import {
  ApiError,
  advanceApiAuthEpoch,
  apiRequest,
  configureApiAuthHandlers,
  refreshAccessTokenSingleFlight,
} from "@/api/client";
import {
  clearGuestWatchlistTickers,
  getGuestWatchlistTickers,
} from "@/cache/guest-watchlist-store";
import { PRIVATE_QUERY_PREFIXES } from "@/cache/public-cache-policy";
import { purgeAllClientCaches } from "@/cache/sqlite-persister";
import { CURRENT_CONSENT_POLICY_VERSION } from "@/compliance/legal";
import type { components } from "@/types/api.generated";
import { buildNonPiiDeviceLabel } from "./auth-validation";
import { authenticateWithBiometrics, type BiometricAuthResult } from "./biometrics";
import {
  bootstrapTokenStorage,
  clearStoredSession,
  isSessionExpired,
  isSessionExpiringSoon,
  writeStoredSession,
  type StoredSessionRecord,
  type StoredUserSummary,
} from "./token-storage";

export const BACKGROUND_RELOCK_TIMEOUT_MS = 60_000;

type Schemas = components["schemas"];
export type UserProfileResponse = Schemas["UserProfileResponse"] & {
  readonly has_password?: boolean;
};
export type MobileLoginResponse = Schemas["MobileLoginResponse"];
export type MobileRefreshResponse = Schemas["MobileRefreshResponse"];
export type AuthActionMessageResponse = Schemas["AuthActionMessageResponse"];
export type EmailVerificationConfirmResponse = Schemas["EmailVerificationConfirmResponse"];
export type ImportLocalWatchlistResponse = Schemas["ImportLocalWatchlistResponse"];

export type SessionStatus = "loading" | "guest" | "locked" | "authenticated";

export interface LoginCredentials {
  readonly email: string;
  readonly password: string;
  readonly deviceLabel?: string | null;
}

export interface RegisterPayload {
  readonly displayName: string;
  readonly email: string;
  readonly password: string;
  readonly acceptAccountCore: boolean;
  readonly acceptAlertNotifications: boolean;
}

export interface LoginResultSummary {
  readonly user: UserProfileResponse;
  readonly importedGuestTickersCount: number;
}

export interface SessionContextValue {
  readonly status: SessionStatus;
  readonly user: UserProfileResponse | null;
  readonly lockedEmail: string | null;
  readonly isPrivacyShieldVisible: boolean;
  readonly isLoading: boolean;
  readonly isAuthenticated: boolean;
  readonly login: (credentials: LoginCredentials) => Promise<LoginResultSummary>;
  readonly register: (payload: RegisterPayload) => Promise<LoginResultSummary>;
  readonly signOut: (options?: { revokeRemote?: boolean }) => Promise<void>;
  readonly resetToGuestAfterAccountDeletion?: () => Promise<void>;
  readonly unlockWithBiometrics: () => Promise<BiometricAuthResult>;
  readonly refreshProfile: () => Promise<UserProfileResponse | null>;
  readonly requestPasswordReset: (email: string) => Promise<AuthActionMessageResponse>;
  readonly confirmPasswordReset: (
    token: string,
    newPassword: string,
  ) => Promise<AuthActionMessageResponse>;
  readonly completeGoogleLogin?: (
    ticket: string,
    deviceLabel?: string | null,
  ) => Promise<LoginResultSummary>;
  readonly requestEmailVerification?: () => Promise<AuthActionMessageResponse>;
  readonly confirmEmailVerification?: (
    token: string,
  ) => Promise<EmailVerificationConfirmResponse>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

export interface SessionProviderProps {
  readonly children?: React.ReactNode;
  readonly queryClient?: QueryClient;
  readonly autoHideSplash?: boolean;
}

function toUserSummary(user: UserProfileResponse): StoredUserSummary {
  return {
    user_id: user.user_id,
    email: user.email,
    display_name: user.display_name,
    role: user.role,
  };
}

function fallbackProfileFromSummary(summary: StoredUserSummary): UserProfileResponse {
  return {
    user_id: summary.user_id,
    email: summary.email,
    display_name: summary.display_name,
    role: summary.role,
    consents: [],
    active_sessions_count: 1,
    created_at: "",
    email_verified: false,
    email_verified_at: null,
  };
}

const PRIVATE_QUERY_PREFIX_SET = new Set<string>(PRIVATE_QUERY_PREFIXES);

async function clearPrivateQueryCache(qc: QueryClient | undefined): Promise<void> {
  if (!qc) return;
  const isPrivateQuery = (query: { readonly queryKey: readonly unknown[] }): boolean =>
    query.queryKey.some(
      (segment) =>
        typeof segment === "string" &&
        PRIVATE_QUERY_PREFIX_SET.has(segment.trim().toLowerCase()),
    );
  await qc.cancelQueries({ predicate: isPrivateQuery });
  qc.removeQueries({ predicate: isPrivateQuery });
}

let activeProviderInstanceId = 0;

export function SessionProvider({
  children,
  queryClient,
  autoHideSplash = false,
}: SessionProviderProps): React.ReactElement {
  const [status, setStatus] = useState<SessionStatus>("loading");
  const [user, setUser] = useState<UserProfileResponse | null>(null);
  const [lockedEmail, setLockedEmail] = useState<string | null>(null);
  const [isPrivacyShieldVisible, setIsPrivacyShieldVisible] = useState<boolean>(false);

  const instanceIdRef = useRef<number>(0);
  const sessionEpochRef = useRef<number>(0);
  const statusRef = useRef<SessionStatus>("loading");
  const tokenRef = useRef<string | null>(null);
  const expiresAtRef = useRef<string | null>(null);
  const maxExpiresAtRef = useRef<string | null>(null);
  const userSummaryRef = useRef<StoredUserSummary | null>(null);
  const queryClientRef = useRef<QueryClient | undefined>(queryClient);
  const backgroundEnteredAtRef = useRef<number | null>(null);
  const wasInBackgroundRef = useRef<boolean>(false);
  const splashPreventedRef = useRef<boolean>(false);

  useEffect(() => {
    queryClientRef.current = queryClient;
  }, [queryClient]);

  const setSessionStatus = useCallback((next: SessionStatus) => {
    statusRef.current = next;
    setStatus(next);
  }, []);

  const clearLocalSessionState = useCallback(async () => {
    sessionEpochRef.current += 1;
    advanceApiAuthEpoch();
    tokenRef.current = null;
    expiresAtRef.current = null;
    maxExpiresAtRef.current = null;
    userSummaryRef.current = null;
    backgroundEnteredAtRef.current = null;
    wasInBackgroundRef.current = false;
    setIsPrivacyShieldVisible(false);
    setUser(null);
    setLockedEmail(null);
    setSessionStatus("guest");
    await clearStoredSession();
    await purgeAllClientCaches(queryClientRef.current);
  }, [setSessionStatus]);

  const persistCurrentEnvelope = useCallback(
    async (nextToken: string, nextExpiresAt?: string) => {
      const effectiveExpiresAt =
        nextExpiresAt ?? expiresAtRef.current ?? new Date(Date.now() + 7 * 86_400_000).toISOString();
      const effectiveMaxExpiresAt = maxExpiresAtRef.current ?? effectiveExpiresAt;
      tokenRef.current = nextToken;
      expiresAtRef.current = effectiveExpiresAt;
      maxExpiresAtRef.current = effectiveMaxExpiresAt;

      const envelope: StoredSessionRecord = {
        sessionToken: nextToken,
        expiresAt: effectiveExpiresAt,
        maxExpiresAt: effectiveMaxExpiresAt,
        userSummary: userSummaryRef.current,
      };
      await writeStoredSession(envelope);
    },
    [],
  );

  // Wire single-flight HTTP client auth handlers immediately on mount
  useEffect(() => {
    activeProviderInstanceId += 1;
    const myInstanceId = activeProviderInstanceId;
    instanceIdRef.current = myInstanceId;

    configureApiAuthHandlers({
      getAccessToken: () =>
        statusRef.current === "authenticated" ? tokenRef.current : null,
      shouldRefreshBeforeRequest: () =>
        statusRef.current === "authenticated" &&
        Boolean(tokenRef.current) &&
        isSessionExpiringSoon(expiresAtRef.current, maxExpiresAtRef.current),
      refreshAccessToken: async () => {
        const currentToken = tokenRef.current;
        if (!currentToken || statusRef.current === "guest") {
          return null;
        }
        const epochAtStart = sessionEpochRef.current;
        const res = await apiRequest<MobileRefreshResponse>(
          "/api/v3/auth/mobile/refresh",
          {
            method: "POST",
            headers: {
              Authorization: `Bearer ${currentToken}`,
            },
          },
          { skipAuthRefresh: true, skipSnapshotPin: true },
        );
        if (
          sessionEpochRef.current !== epochAtStart ||
          (statusRef.current as SessionStatus) === "guest"
        ) {
          return null;
        }
        await persistCurrentEnvelope(res.session_token, res.expires_at);
        return res.session_token;
      },
      onTokensRotated: async (newToken: string) => {
        if (statusRef.current === "guest" || !tokenRef.current) {
          return;
        }
        if (tokenRef.current !== newToken) {
          await persistCurrentEnvelope(newToken);
        }
      },
      onAuthFailure: async () => {
        await clearLocalSessionState();
      },
    });

    return () => {
      if (activeProviderInstanceId === myInstanceId) {
        configureApiAuthHandlers({});
      }
    };
  }, [clearLocalSessionState, persistCurrentEnvelope]);

  const fetchUserProfile = useCallback(async (): Promise<UserProfileResponse | null> => {
    if (!tokenRef.current) {
      return null;
    }
    try {
      const profile = await apiRequest<UserProfileResponse>(
        "/api/v3/auth/me",
        { method: "GET" },
        { skipSnapshotPin: true },
      );
      userSummaryRef.current = toUserSummary(profile);
      setUser(profile);
      setLockedEmail(profile.email);
      if (tokenRef.current && expiresAtRef.current && maxExpiresAtRef.current) {
        await persistCurrentEnvelope(tokenRef.current, expiresAtRef.current);
      }
      return profile;
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        return null;
      }
      if (userSummaryRef.current) {
        const offlineProfile = fallbackProfileFromSummary(userSummaryRef.current);
        setUser((prev) => prev ?? offlineProfile);
        return offlineProfile;
      }
      return null;
    }
  }, [persistCurrentEnvelope]);

  // Cold-start bootstrap: check install_marker BEFORE trusting Keychain/Web storage
  useEffect(() => {
    let active = true;
    if (autoHideSplash && !splashPreventedRef.current) {
      splashPreventedRef.current = true;
      void SplashScreen.preventAutoHideAsync().catch(() => {
        // Ignore if native splash screen is unavailable in test/web environment.
      });
    }

    (async () => {
      try {
        const stored = await bootstrapTokenStorage();
        if (!active) {
          return;
        }
        if (!stored) {
          tokenRef.current = null;
          expiresAtRef.current = null;
          maxExpiresAtRef.current = null;
          userSummaryRef.current = null;
          setUser(null);
          setLockedEmail(null);
          setSessionStatus("guest");
          return;
        }

        tokenRef.current = stored.sessionToken;
        expiresAtRef.current = stored.expiresAt;
        maxExpiresAtRef.current = stored.maxExpiresAt;
        userSummaryRef.current = stored.userSummary ?? null;
        setLockedEmail(stored.userSummary?.email ?? null);

        if (Platform.OS === "web") {
          statusRef.current = "authenticated";
          setStatus("authenticated");
          if (stored.userSummary) {
            setUser(fallbackProfileFromSummary(stored.userSummary));
          }
          if (isSessionExpiringSoon(stored.expiresAt, stored.maxExpiresAt)) {
            void refreshAccessTokenSingleFlight();
          }
          void fetchUserProfile();
        } else {
          // Native builds gate returning signed-in launches behind S01 Biometrics/PIN
          setSessionStatus("locked");
        }
      } catch {
        if (active) {
          await clearLocalSessionState();
        }
      } finally {
        if (active && autoHideSplash) {
          void SplashScreen.hideAsync().catch(() => {
            // Ignore splash hide errors in non-native environments.
          });
        }
      }
    })();

    return () => {
      active = false;
    };
  }, [autoHideSplash, clearLocalSessionState, fetchUserProfile, setSessionStatus]);

  // AppState lifecycle: Privacy Shield when AppState !== "active" & signed-in, re-lock after >60s background
  useEffect(() => {
    const subscription = AppState.addEventListener("change", (nextState: AppStateStatus) => {
      const signedIn =
        statusRef.current === "authenticated" || statusRef.current === "locked";

      if (nextState !== "active") {
        setIsPrivacyShieldVisible(signedIn);
        if (nextState === "background") {
          if (backgroundEnteredAtRef.current === null) {
            backgroundEnteredAtRef.current = Date.now();
          }
          wasInBackgroundRef.current = true;
        }
        return;
      }

      setIsPrivacyShieldVisible(false);
      const enteredAt = backgroundEnteredAtRef.current;
      const wasBackground = wasInBackgroundRef.current;
      backgroundEnteredAtRef.current = null;
      wasInBackgroundRef.current = false;

      if (
        wasBackground &&
        enteredAt !== null &&
        Platform.OS !== "web" &&
        Date.now() - enteredAt > BACKGROUND_RELOCK_TIMEOUT_MS &&
        statusRef.current === "authenticated"
      ) {
        setSessionStatus("locked");
        return;
      }

      if (
        statusRef.current === "authenticated" &&
        isSessionExpiringSoon(expiresAtRef.current, maxExpiresAtRef.current)
      ) {
        void refreshAccessTokenSingleFlight();
      }
    });

    return () => {
      subscription.remove();
    };
  }, [setSessionStatus]);

  const importLocalGuestWatchlist = useCallback(async (accessToken: string): Promise<number> => {
    const guestTickers = await getGuestWatchlistTickers();
    if (guestTickers.length === 0) {
      return 0;
    }
    try {
      const importRes = await apiRequest<ImportLocalWatchlistResponse>(
        "/api/v3/workspace/watchlists/import-local",
        {
          method: "POST",
          headers: {
            Authorization: `Bearer ${accessToken}`,
          },
          body: JSON.stringify({ tickers: guestTickers }),
        },
        { skipSnapshotPin: true },
      );
      await clearGuestWatchlistTickers();
      return importRes.added_count;
    } catch {
      // Keep local guest tickers intact if import hits a transient network error.
      return 0;
    }
  }, []);

  const activateMobileSessionEnvelope = useCallback(
    async (res: MobileLoginResponse): Promise<LoginResultSummary> => {
      sessionEpochRef.current += 1;
      advanceApiAuthEpoch();
      await clearPrivateQueryCache(queryClientRef.current);

      tokenRef.current = res.session_token;
      expiresAtRef.current = res.expires_at;
      maxExpiresAtRef.current = res.max_expires_at;
      userSummaryRef.current = toUserSummary(res.user);
      backgroundEnteredAtRef.current = null;
      wasInBackgroundRef.current = false;

      await writeStoredSession({
        sessionToken: res.session_token,
        expiresAt: res.expires_at,
        maxExpiresAt: res.max_expires_at,
        userSummary: userSummaryRef.current,
      });

      setUser(res.user);
      setLockedEmail(res.user.email);
      setIsPrivacyShieldVisible(false);
      setSessionStatus("authenticated");

      const importedGuestTickersCount = await importLocalGuestWatchlist(res.session_token);
      if (queryClientRef.current) {
        void queryClientRef.current.invalidateQueries({ queryKey: ["workspace"] });
      }
      return {
        user: res.user,
        importedGuestTickersCount,
      };
    },
    [importLocalGuestWatchlist, setSessionStatus],
  );

  const login = useCallback(
    async (credentials: LoginCredentials): Promise<LoginResultSummary> => {
      const payload = {
        email: credentials.email.trim(),
        password: credentials.password,
        device_label: credentials.deviceLabel ?? buildNonPiiDeviceLabel(),
      };
      const res = await apiRequest<MobileLoginResponse>(
        "/api/v3/auth/mobile/login",
        {
          method: "POST",
          body: JSON.stringify(payload),
        },
        { skipAuthRefresh: true, skipSnapshotPin: true },
      );
      return activateMobileSessionEnvelope(res);
    },
    [activateMobileSessionEnvelope],
  );

  const completeGoogleLogin = useCallback(
    async (
      ticket: string,
      deviceLabel?: string | null,
    ): Promise<LoginResultSummary> => {
      const res = await apiRequest<MobileLoginResponse>(
        "/api/v3/auth/google/mobile-exchange",
        {
          method: "POST",
          body: JSON.stringify({
            ticket: ticket.trim(),
            device_label: deviceLabel ?? buildNonPiiDeviceLabel(),
          }),
        },
        { skipAuthRefresh: true, skipSnapshotPin: true },
      );
      return activateMobileSessionEnvelope(res);
    },
    [activateMobileSessionEnvelope],
  );

  const register = useCallback(
    async (payload: RegisterPayload): Promise<LoginResultSummary> => {
      await apiRequest<UserProfileResponse>(
        "/api/v3/auth/register",
        {
          method: "POST",
          body: JSON.stringify({
            email: payload.email.trim(),
            password: payload.password,
            display_name: payload.displayName.trim(),
            accepted_consent_version: CURRENT_CONSENT_POLICY_VERSION,
            accept_account_core: payload.acceptAccountCore,
            accept_alert_notifications: payload.acceptAlertNotifications,
          }),
        },
        { skipAuthRefresh: true, skipSnapshotPin: true },
      );

      return login({
        email: payload.email,
        password: payload.password,
      });
    },
    [login],
  );

  const signOut = useCallback(
    async (options?: { revokeRemote?: boolean }): Promise<void> => {
      sessionEpochRef.current += 1;
      advanceApiAuthEpoch();
      const currentToken = tokenRef.current;
      const shouldRevoke = options?.revokeRemote !== false;
      if (shouldRevoke && currentToken) {
        try {
          await apiRequest<AuthActionMessageResponse>(
            "/api/v3/auth/mobile/logout",
            {
              method: "POST",
              headers: {
                Authorization: `Bearer ${currentToken}`,
              },
            },
            { skipAuthRefresh: true, skipSnapshotPin: true },
          );
        } catch {
          // Best-effort remote revocation; local credentials & caches always wipe cleanly.
        }
      }
      await clearLocalSessionState();
    },
    [clearLocalSessionState],
  );

  const unlockWithBiometrics = useCallback(async (): Promise<BiometricAuthResult> => {
    if (
      !tokenRef.current ||
      isSessionExpired(expiresAtRef.current, maxExpiresAtRef.current)
    ) {
      await clearLocalSessionState();
      return { success: false, error: "session_expired" };
    }

    const authResult = await authenticateWithBiometrics();
    if (!authResult.success) {
      return authResult;
    }

    if (
      !tokenRef.current ||
      isSessionExpired(expiresAtRef.current, maxExpiresAtRef.current)
    ) {
      await clearLocalSessionState();
      return { success: false, error: "session_expired" };
    }

    setIsPrivacyShieldVisible(false);
    setSessionStatus("authenticated");
    setUser((prev) =>
      prev ?? (userSummaryRef.current ? fallbackProfileFromSummary(userSummaryRef.current) : null),
    );

    if (isSessionExpiringSoon(expiresAtRef.current, maxExpiresAtRef.current)) {
      void refreshAccessTokenSingleFlight();
    }
    void fetchUserProfile();

    return authResult;
  }, [clearLocalSessionState, fetchUserProfile, setSessionStatus]);

  const requestPasswordReset = useCallback(
    async (email: string): Promise<AuthActionMessageResponse> => {
      return apiRequest<AuthActionMessageResponse>(
        "/api/v3/auth/password-reset/request",
        {
          method: "POST",
          body: JSON.stringify({ email: email.trim() }),
        },
        { skipAuthRefresh: true, skipSnapshotPin: true },
      );
    },
    [],
  );

  const confirmPasswordReset = useCallback(
    async (token: string, newPassword: string): Promise<AuthActionMessageResponse> => {
      const response = await apiRequest<AuthActionMessageResponse>(
        "/api/v3/auth/password-reset/confirm",
        {
          method: "POST",
          body: JSON.stringify({
            token: token.trim(),
            new_password: newPassword,
          }),
        },
        { skipAuthRefresh: true, skipSnapshotPin: true },
      );
      await clearLocalSessionState();
      return response;
    },
    [clearLocalSessionState],
  );

  const requestEmailVerification = useCallback(async (): Promise<AuthActionMessageResponse> => {
    return apiRequest<AuthActionMessageResponse>(
      "/api/v3/auth/verify-email/request",
      { method: "POST" },
      { skipSnapshotPin: true },
    );
  }, []);

  const confirmEmailVerification = useCallback(
    async (token: string): Promise<EmailVerificationConfirmResponse> => {
      const res = await apiRequest<EmailVerificationConfirmResponse>(
        "/api/v3/auth/verify-email/confirm",
        {
          method: "POST",
          body: JSON.stringify({ token: token.trim() }),
        },
        { skipAuthRefresh: true, skipSnapshotPin: true },
      );
      if (tokenRef.current) {
        await fetchUserProfile();
      }
      return res;
    },
    [fetchUserProfile],
  );

  const value = useMemo<SessionContextValue>(
    () => ({
      status,
      user,
      lockedEmail,
      isPrivacyShieldVisible,
      isLoading: status === "loading",
      isAuthenticated: status === "authenticated",
      login,
      register,
      signOut,
      resetToGuestAfterAccountDeletion: clearLocalSessionState,
      unlockWithBiometrics,
      refreshProfile: fetchUserProfile,
      requestPasswordReset,
      confirmPasswordReset,
      completeGoogleLogin,
      requestEmailVerification,
      confirmEmailVerification,
    }),
    [
      clearLocalSessionState,
      completeGoogleLogin,
      confirmEmailVerification,
      confirmPasswordReset,
      fetchUserProfile,
      isPrivacyShieldVisible,
      lockedEmail,
      login,
      register,
      requestEmailVerification,
      requestPasswordReset,
      signOut,
      status,
      unlockWithBiometrics,
      user,
    ],
  );

  return React.createElement(SessionContext.Provider, { value }, children);
}

export function useSession(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) {
    throw new Error("useSession must be used within a SessionProvider");
  }
  return ctx;
}

export function useOptionalSession(): SessionContextValue | null {
  return useContext(SessionContext);
}
