import { useEffect, useRef, useState } from "react";
import { AppState, type AppStateStatus } from "react-native";
import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import { ApiError, apiRequest } from "@/api/client";
import { useSession } from "@/auth/session-provider";
import type {
  CreateInvestigationRequest,
  CreateInvestigationResponse,
  InvestigationDetailResponse,
  InvestigationListResponse,
  ListEscalationsParams,
  ListInvestigationsParams,
  OpsEscalationItem,
  OpsEscalationListResponse,
  PatchEscalationRequest,
  ResumeInvestigationRequest,
  ResumeInvestigationResponse,
  RunStatus,
  UserRole,
} from "./forensic-agent-types";

export * from "./forensic-agent-types";

// Strictly private non-persistable keys under PRIVATE_QUERY_PREFIXES ("forensic-agent")
export const FORENSIC_AGENT_ROOT_KEY = ["forensic-agent"] as const;
export const FORENSIC_INVESTIGATIONS_KEY = ["forensic-agent", "investigations"] as const;
export const FORENSIC_INVESTIGATION_DETAIL_KEY = ["forensic-agent", "investigation"] as const;
export const FORENSIC_ESCALATIONS_KEY = ["forensic-agent", "escalations"] as const;

export const FORENSIC_POLL_STOP_STATUSES: ReadonlySet<RunStatus> = new Set<RunStatus>([
  "COMPLETED",
  "ABSTAINED",
  "FAILED",
  "CANCELLED",
  "AWAITING_HUMAN",
]);

export const FORENSIC_FAST_POLL_MS = 2_000;
export const FORENSIC_SLOW_POLL_MS = 4_000;
export const FORENSIC_FAST_POLL_WINDOW_MS = 30_000;
export const FORENSIC_ANALYST_ROLES: readonly UserRole[] = [
  "USER",
  "RESEARCHER",
  "INTERNAL_OPS",
];
export const FORENSIC_OPS_ROLES: readonly UserRole[] = ["INTERNAL_OPS"];

export function hasAllowedRole(
  role: UserRole | string | null | undefined,
  allowed: readonly UserRole[],
): boolean {
  return Boolean(role && allowed.includes(role as UserRole));
}

export function generateIdempotencyKey(prefix = "mob"): string {
  const randomUuid = globalThis.crypto?.randomUUID?.();
  if (typeof randomUuid === "string" && randomUuid.length > 0) {
    return `${prefix}-${randomUuid}`;
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export function computeForensicPollIntervalMs(
  status: RunStatus | undefined,
  error: unknown,
  elapsedMs: number,
  isAppActive: boolean,
): number | false {
  if (!isAppActive) return false;
  if (error instanceof ApiError && (error.status === 0 || (error.status >= 400 && error.status < 500))) {
    return false;
  }
  if (status && FORENSIC_POLL_STOP_STATUSES.has(status)) return false;
  return elapsedMs < FORENSIC_FAST_POLL_WINDOW_MS ? FORENSIC_FAST_POLL_MS : FORENSIC_SLOW_POLL_MS;
}

export async function startForensicInvestigation(
  payload: CreateInvestigationRequest,
): Promise<CreateInvestigationResponse> {
  return apiRequest<CreateInvestigationResponse>(
    "/api/v4/agents/investigations",
    { method: "POST", body: JSON.stringify(payload) },
    { strictSnapshotPin: true, noRetry: true },
  );
}

export async function fetchForensicInvestigation(
  runId: string,
  signal?: AbortSignal,
): Promise<InvestigationDetailResponse> {
  return apiRequest<InvestigationDetailResponse>(
    `/api/v4/agents/investigations/${encodeURIComponent(runId)}`,
    { method: "GET", signal },
    { skipSnapshotPin: true, noRetry: true },
  );
}

export async function fetchForensicInvestigations(
  params?: ListInvestigationsParams,
  signal?: AbortSignal,
): Promise<InvestigationListResponse> {
  const qs = new URLSearchParams();
  if (params?.ticker?.trim()) qs.set("ticker", params.ticker.trim().toUpperCase());
  if (params?.status) qs.set("status", params.status);
  if (params?.triggerType) qs.set("trigger_type", params.triggerType);
  if (params?.runSnapshotId?.trim()) qs.set("run_snapshot_id", params.runSnapshotId.trim());
  if (params?.triggerEventId?.trim()) qs.set("trigger_event_id", params.triggerEventId.trim());
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString();
  return apiRequest<InvestigationListResponse>(
    `/api/v4/agents/investigations${suffix ? `?${suffix}` : ""}`,
    { method: "GET", signal },
    { skipSnapshotPin: true, noRetry: true },
  );
}

export async function resumeForensicInvestigation(
  runId: string,
  payload: ResumeInvestigationRequest,
  idempotencyKey?: string,
): Promise<ResumeInvestigationResponse> {
  return apiRequest<ResumeInvestigationResponse>(
    `/api/v4/agents/investigations/${encodeURIComponent(runId)}/resume`,
    { method: "POST", body: JSON.stringify(payload) },
    {
      skipSnapshotPin: true,
      noRetry: true,
      idempotencyKey: idempotencyKey?.trim() || generateIdempotencyKey("resume"),
    },
  );
}

export async function fetchForensicEscalations(
  params?: ListEscalationsParams,
  signal?: AbortSignal,
): Promise<OpsEscalationListResponse> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.ticker?.trim()) qs.set("ticker", params.ticker.trim().toUpperCase());
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString();
  return apiRequest<OpsEscalationListResponse>(
    `/api/v4/agents/escalations${suffix ? `?${suffix}` : ""}`,
    { method: "GET", signal },
    { skipSnapshotPin: true, noRetry: true },
  );
}

export async function patchForensicEscalation(
  escalationId: string,
  payload: PatchEscalationRequest,
): Promise<OpsEscalationItem> {
  return apiRequest<OpsEscalationItem>(
    `/api/v4/agents/escalations/${encodeURIComponent(escalationId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
    { skipSnapshotPin: true, noRetry: true },
  );
}

function useAppIsActive(): boolean {
  const [isActive, setIsActive] = useState<boolean>(
    () => (AppState.currentState ?? "active") === "active",
  );
  useEffect(() => {
    const sub = AppState.addEventListener("change", (nextState: AppStateStatus) => {
      setIsActive(nextState === "active");
    });
    return () => sub.remove();
  }, []);
  return isActive;
}

export function useForensicInvestigationsQuery(
  params?: ListInvestigationsParams,
  options?: { readonly enabled?: boolean },
): UseQueryResult<InvestigationListResponse> {
  const session = useSession();
  const canAccess =
    session.status === "authenticated" && hasAllowedRole(session.user?.role, FORENSIC_ANALYST_ROLES);
  return useQuery<InvestigationListResponse>({
    queryKey: [
      ...FORENSIC_INVESTIGATIONS_KEY,
      params?.ticker?.trim().toUpperCase() ?? "",
      params?.status ?? "",
      params?.triggerType ?? "",
      params?.runSnapshotId ?? "",
      params?.triggerEventId ?? "",
      params?.limit ?? 20,
      params?.offset ?? 0,
    ],
    queryFn: ({ signal }) => fetchForensicInvestigations(params, signal),
    staleTime: 15_000,
    retry: false,
    enabled: canAccess && (options?.enabled ?? true),
  });
}

export function useForensicInvestigationQuery(
  runId: string | null | undefined,
  options?: { readonly enabled?: boolean },
): UseQueryResult<InvestigationDetailResponse> {
  const session = useSession();
  const isAppActive = useAppIsActive();
  const canAccess =
    session.status === "authenticated" && hasAllowedRole(session.user?.role, FORENSIC_ANALYST_ROLES);
  const cleanRunId = typeof runId === "string" ? runId.trim() : "";
  const pollStartAtRef = useRef<number>(0);
  const lastStatusRef = useRef<RunStatus | undefined>(undefined);
  useEffect(() => {
    pollStartAtRef.current = Date.now();
    lastStatusRef.current = undefined;
  }, [cleanRunId]);

  return useQuery<InvestigationDetailResponse>({
    queryKey: [...FORENSIC_INVESTIGATION_DETAIL_KEY, cleanRunId],
    queryFn: ({ signal }) => fetchForensicInvestigation(cleanRunId, signal),
    enabled: canAccess && Boolean(cleanRunId) && (options?.enabled ?? true),
    retry: false,
    staleTime: 0,
    refetchInterval: (query) => {
      const now = Date.now();
      if (pollStartAtRef.current === 0) {
        pollStartAtRef.current = now;
      }
      const status = query.state.data?.status;
      if (
        status &&
        status !== lastStatusRef.current &&
        (status === "PENDING" || status === "RESUME_PENDING")
      ) {
        pollStartAtRef.current = now;
      }
      if (status) {
        lastStatusRef.current = status;
      }
      return computeForensicPollIntervalMs(
        status,
        query.state.error,
        now - pollStartAtRef.current,
        isAppActive,
      );
    },
  });
}

export function useStartForensicInvestigationMutation(): UseMutationResult<
  CreateInvestigationResponse,
  Error,
  CreateInvestigationRequest
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: startForensicInvestigation,
    retry: false,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: FORENSIC_INVESTIGATIONS_KEY });
    },
  });
}

export function useResumeForensicInvestigationMutation(): UseMutationResult<
  ResumeInvestigationResponse,
  Error,
  { readonly runId: string; readonly payload: ResumeInvestigationRequest; readonly idempotencyKey?: string }
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ runId, payload, idempotencyKey }) =>
      resumeForensicInvestigation(runId, payload, idempotencyKey),
    retry: false,
    onSuccess: (_res, vars) => {
      void queryClient.invalidateQueries({ queryKey: [...FORENSIC_INVESTIGATION_DETAIL_KEY, vars.runId] });
      void queryClient.invalidateQueries({ queryKey: FORENSIC_INVESTIGATIONS_KEY });
      if (vars.payload.approve_ops_qa_ticket) {
        void queryClient.invalidateQueries({ queryKey: FORENSIC_ESCALATIONS_KEY });
      }
    },
  });
}

export function useForensicEscalationsQuery(
  params?: ListEscalationsParams,
  options?: { readonly enabled?: boolean },
): UseQueryResult<OpsEscalationListResponse> {
  const session = useSession();
  const isOps =
    session.status === "authenticated" && hasAllowedRole(session.user?.role, FORENSIC_OPS_ROLES);
  return useQuery<OpsEscalationListResponse>({
    queryKey: [
      ...FORENSIC_ESCALATIONS_KEY,
      params?.status ?? "ALL",
      params?.ticker?.trim().toUpperCase() ?? "",
      params?.limit ?? 25,
      params?.offset ?? 0,
    ],
    queryFn: ({ signal }) => fetchForensicEscalations(params, signal),
    staleTime: 15_000,
    retry: false,
    enabled: isOps && (options?.enabled ?? true),
  });
}

export function useUpdateForensicEscalationMutation(): UseMutationResult<
  OpsEscalationItem,
  Error,
  { readonly escalationId: string; readonly payload: PatchEscalationRequest }
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ escalationId, payload }) => patchForensicEscalation(escalationId, payload),
    retry: false,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: FORENSIC_ESCALATIONS_KEY });
    },
  });
}
