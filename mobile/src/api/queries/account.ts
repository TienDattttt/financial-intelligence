import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import { apiRequest } from "@/api/client";
import {
  ALERTS_SUBSCRIPTION_QUERY_KEY,
  AUTH_ME_QUERY_KEY,
} from "@/api/queries/alerts";
import { useSession, type UserProfileResponse } from "@/auth/session-provider";
import type { components } from "@/types/api.generated";

type Schemas = components["schemas"];

export type UpdateProfileRequest = Schemas["UpdateProfileRequest"];
export type ConsentPurpose = Schemas["ConsentPurpose"];
export type ConsentStatusItem = Schemas["ConsentStatusItem"];
export type SessionsListResponse = Schemas["SessionsListResponse"];
export type SessionSummaryItem = Schemas["SessionSummaryItem"];
export type MyQuotaResponse = Schemas["MyQuotaResponse"];
export type QuotaMeterStatus = Schemas["QuotaMeterStatus"];
export type AuditLogsPageResponse = Schemas["AuditLogsPageResponse"];
export type AuditLogItemResponse = Schemas["AuditLogItemResponse"];
export type PasswordChangeBody = Omit<Schemas["PasswordChangeBody"], "current_password"> & {
  readonly current_password?: string;
};
export type AuthActionMessageResponse = Schemas["AuthActionMessageResponse"];
export type DataDeletionReceiptResponse = Schemas["DataDeletionReceiptResponse"];

export const ACCOUNT_PROFILE_QUERY_KEY = ["auth", "account-profile"] as const;
export const ACCOUNT_SESSIONS_QUERY_KEY = ["auth", "sessions"] as const;
export const ACCOUNT_QUOTA_QUERY_KEY = ["quota", "me"] as const;
export const ACCOUNT_AUDIT_QUERY_KEY = ["auth", "my-activity"] as const;

export async function fetchAccountProfile(
  signal?: AbortSignal,
): Promise<UserProfileResponse> {
  return apiRequest<UserProfileResponse>(
    "/api/v3/auth/me",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function updateAccountProfile(
  payload: UpdateProfileRequest,
): Promise<UserProfileResponse> {
  return apiRequest<UserProfileResponse>(
    "/api/v3/auth/me",
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
    { skipSnapshotPin: true },
  );
}

export async function fetchAccountQuota(
  signal?: AbortSignal,
): Promise<MyQuotaResponse> {
  return apiRequest<MyQuotaResponse>(
    "/api/v3/quota/me",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function fetchMyActivity(
  limit = 15,
  offset = 0,
  signal?: AbortSignal,
): Promise<AuditLogsPageResponse> {
  const qs = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  }).toString();
  return apiRequest<AuditLogsPageResponse>(
    `/api/v3/audit/my-activity?${qs}`,
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function fetchAccountSessions(
  signal?: AbortSignal,
): Promise<SessionsListResponse> {
  return apiRequest<SessionsListResponse>(
    "/api/v3/auth/sessions",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function revokeAccountSession(
  sessionId: string,
): Promise<AuthActionMessageResponse> {
  return apiRequest<AuthActionMessageResponse>(
    `/api/v3/auth/sessions/${encodeURIComponent(sessionId)}`,
    { method: "DELETE" },
    { skipSnapshotPin: true },
  );
}

export async function logoutAllSessions(): Promise<AuthActionMessageResponse> {
  return apiRequest<AuthActionMessageResponse>(
    "/api/v3/auth/logout-all",
    { method: "POST" },
    { skipSnapshotPin: true },
  );
}

export async function changeAccountPassword(
  payload: PasswordChangeBody,
): Promise<AuthActionMessageResponse> {
  return apiRequest<AuthActionMessageResponse>(
    "/api/v3/auth/password-change",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    { skipSnapshotPin: true, skipAuthRefresh: true },
  );
}

export async function fetchPdplExportData(): Promise<Record<string, unknown>> {
  return apiRequest<Record<string, unknown>>(
    "/api/v3/auth/me/export",
    { method: "GET" },
    { skipSnapshotPin: true },
  );
}

/**
 * Deletes the authenticated user account via `X-Confirm-Password` header ONLY
 * with `body: undefined` (never attaching a JSON body or Content-Type).
 */
export async function deleteAccountWithPassword(
  password: string,
): Promise<DataDeletionReceiptResponse> {
  return apiRequest<DataDeletionReceiptResponse>(
    "/api/v3/auth/me",
    {
      method: "DELETE",
      headers: {
        "X-Confirm-Password": password,
      },
      body: undefined,
    },
    { skipSnapshotPin: true, skipAuthRefresh: true },
  );
}

export async function deleteAccountWithEmail(
  confirmEmail: string,
): Promise<DataDeletionReceiptResponse> {
  return apiRequest<DataDeletionReceiptResponse>(
    "/api/v3/auth/me",
    {
      method: "DELETE",
      body: JSON.stringify({
        current_password: "",
        confirm_email: confirmEmail.trim(),
      }),
    },
    { skipSnapshotPin: true, skipAuthRefresh: true },
  );
}

export function useAccountProfileQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<UserProfileResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  return useQuery<UserProfileResponse>({
    queryKey: ACCOUNT_PROFILE_QUERY_KEY,
    queryFn: ({ signal }) => fetchAccountProfile(signal),
    staleTime: 30_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useAccountQuotaQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<MyQuotaResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  return useQuery<MyQuotaResponse>({
    queryKey: ACCOUNT_QUOTA_QUERY_KEY,
    queryFn: ({ signal }) => fetchAccountQuota(signal),
    staleTime: 30_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useMyActivityQuery(options?: {
  readonly limit?: number;
  readonly offset?: number;
  readonly enabled?: boolean;
}): UseQueryResult<AuditLogsPageResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";
  const limit = options?.limit ?? 15;
  const offset = options?.offset ?? 0;

  return useQuery<AuditLogsPageResponse>({
    queryKey: [...ACCOUNT_AUDIT_QUERY_KEY, { limit, offset }],
    queryFn: ({ signal }) => fetchMyActivity(limit, offset, signal),
    staleTime: 30_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useAccountSessionsQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<SessionsListResponse> {
  const session = useSession();
  const isAuthenticated = session.status === "authenticated";

  return useQuery<SessionsListResponse>({
    queryKey: ACCOUNT_SESSIONS_QUERY_KEY,
    queryFn: ({ signal }) => fetchAccountSessions(signal),
    staleTime: 20_000,
    enabled: isAuthenticated && (options?.enabled ?? true),
  });
}

export function useUpdateAccountProfileMutation(): UseMutationResult<
  UserProfileResponse,
  Error,
  UpdateProfileRequest
> {
  const queryClient = useQueryClient();
  const session = useSession();

  return useMutation<UserProfileResponse, Error, UpdateProfileRequest>({
    mutationFn: updateAccountProfile,
    onSuccess: async (updated) => {
      queryClient.setQueryData<UserProfileResponse>(ACCOUNT_PROFILE_QUERY_KEY, updated);
      queryClient.setQueryData<UserProfileResponse>(AUTH_ME_QUERY_KEY, updated);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ALERTS_SUBSCRIPTION_QUERY_KEY }),
        session.refreshProfile(),
      ]);
    },
  });
}

export function useRevokeSessionMutation(): UseMutationResult<
  AuthActionMessageResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  const session = useSession();

  return useMutation<AuthActionMessageResponse, Error, string>({
    mutationFn: revokeAccountSession,
    onSuccess: async (_res, sessionId) => {
      queryClient.setQueryData<SessionsListResponse>(
        ACCOUNT_SESSIONS_QUERY_KEY,
        (prev) => {
          if (!prev) return prev;
          return {
            sessions: prev.sessions.filter((item) => item.session_id !== sessionId),
          };
        },
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ACCOUNT_SESSIONS_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ACCOUNT_PROFILE_QUERY_KEY }),
        session.refreshProfile(),
      ]);
    },
  });
}

export function useLogoutAllSessionsMutation(): UseMutationResult<
  AuthActionMessageResponse,
  Error,
  void
> {
  const session = useSession();

  return useMutation<AuthActionMessageResponse, Error, void>({
    mutationFn: () => logoutAllSessions(),
    onSuccess: async () => {
      if (session.resetToGuestAfterAccountDeletion) {
        await session.resetToGuestAfterAccountDeletion();
      } else {
        await session.signOut({ revokeRemote: false });
      }
    },
  });
}

export function useChangePasswordMutation(): UseMutationResult<
  AuthActionMessageResponse,
  Error,
  PasswordChangeBody
> {
  const queryClient = useQueryClient();

  return useMutation<AuthActionMessageResponse, Error, PasswordChangeBody>({
    mutationFn: changeAccountPassword,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ACCOUNT_PROFILE_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: AUTH_ME_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: ACCOUNT_SESSIONS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: ACCOUNT_AUDIT_QUERY_KEY });
    },
  });
}

export function useExportPdplDataMutation(): UseMutationResult<
  Record<string, unknown>,
  Error,
  void
> {
  const queryClient = useQueryClient();

  return useMutation<Record<string, unknown>, Error, void>({
    mutationFn: () => fetchPdplExportData(),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ACCOUNT_AUDIT_QUERY_KEY });
    },
  });
}

export type DeleteAccountInput =
  | string
  | { readonly password?: string; readonly confirmEmail?: string };

export function useDeleteAccountMutation(): UseMutationResult<
  DataDeletionReceiptResponse,
  Error,
  DeleteAccountInput
> {
  const session = useSession();

  return useMutation<DataDeletionReceiptResponse, Error, DeleteAccountInput>({
    mutationFn: (input) => {
      if (typeof input === "string") {
        return deleteAccountWithPassword(input);
      }
      if (input.confirmEmail) {
        return deleteAccountWithEmail(input.confirmEmail);
      }
      return deleteAccountWithPassword(input.password ?? "");
    },
    onSuccess: async () => {
      if (session.resetToGuestAfterAccountDeletion) {
        await session.resetToGuestAfterAccountDeletion();
      } else {
        await session.signOut({ revokeRemote: false });
      }
    },
  });
}
