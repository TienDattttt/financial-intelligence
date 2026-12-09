"use client";

import * as React from "react";
import { QueryClient, useMutation, useQuery } from "@tanstack/react-query";
import {
  AUTH_SESSION_QUERY_KEY,
  useAuthSession,
  useOptionalQueryClient,
} from "@/hooks/use-auth-workspace";
import {
  AgentApiError,
  agentsApi,
  type CreateInvestigationInput,
  type ListEscalationsFilters,
  type ListInvestigationsFilters,
  type PatchEscalationInput,
  type ResumeInvestigationInput,
  type RunStatus,
} from "@/lib/agents-api";

export const FORENSIC_AGENT_QUERY_KEY = ["forensic-agent"] as const;

const FALLBACK_QUERY_CLIENT = new QueryClient({
  defaultOptions: {
    queries: { retry: false, enabled: false },
    mutations: { retry: false },
  },
});

const STOP_POLLING_STATUSES: ReadonlySet<RunStatus> = new Set([
  "COMPLETED",
  "ABSTAINED",
  "FAILED",
  "CANCELLED",
  "AWAITING_HUMAN",
]);

export function canUseForensicAgent(role: string | null | undefined): boolean {
  return role === "USER" || role === "RESEARCHER" || role === "INTERNAL_OPS";
}

export function isInternalOps(role: string | null | undefined): boolean {
  return role === "INTERNAL_OPS";
}

export function isTerminalInvestigationStatus(
  status: RunStatus | null | undefined,
): boolean {
  return (
    status === "COMPLETED" ||
    status === "ABSTAINED" ||
    status === "FAILED" ||
    status === "CANCELLED"
  );
}

/**
 * Conditional polling schedule:
 * - 2000ms during the first 30s, then 4000ms.
 * - Immediately stops (`false`) on terminal states, `AWAITING_HUMAN`, or any `4xx` error.
 */
export function computeForensicPollInterval(
  status: RunStatus | null | undefined,
  error: unknown,
  pollStartedAtMs: number,
  nowMs: number,
): number | false {
  if (error instanceof AgentApiError && error.status >= 400 && error.status < 500) {
    return false;
  }
  if (!status || STOP_POLLING_STATUSES.has(status)) {
    return false;
  }
  return nowMs - pollStartedAtMs < 30_000 ? 2000 : 4000;
}

function useInvalidateSessionOn401(error: unknown, client: QueryClient | undefined) {
  React.useEffect(() => {
    if (error instanceof AgentApiError && error.status === 401 && client) {
      void client.invalidateQueries({ queryKey: AUTH_SESSION_QUERY_KEY });
    }
  }, [client, error]);
}

export function useForensicInvestigations(
  filters: ListInvestigationsFilters,
  options?: { enabled?: boolean },
) {
  const client = useOptionalQueryClient();
  const session = useAuthSession();
  const allowed =
    session.data?.authenticated === true &&
    canUseForensicAgent(session.data?.user?.role);

  const query = useQuery(
    {
      queryKey: [
        ...FORENSIC_AGENT_QUERY_KEY,
        "investigations",
        filters.ticker ?? null,
        filters.status ?? null,
        filters.trigger_type ?? null,
        filters.run_snapshot_id ?? null,
        filters.trigger_event_id ?? null,
        filters.limit ?? 20,
        filters.offset ?? 0,
      ],
      queryFn: ({ signal }) => agentsApi.listInvestigations(filters, signal),
      enabled: Boolean(client) && allowed && (options?.enabled ?? true),
      retry: false,
      staleTime: 10_000,
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
  useInvalidateSessionOn401(query.error, client);
  return query;
}

export function useForensicInvestigation(
  runId: string | null,
  options?: { enabled?: boolean },
) {
  const client = useOptionalQueryClient();
  const session = useAuthSession();
  const allowed =
    session.data?.authenticated === true &&
    canUseForensicAgent(session.data?.user?.role);

  const pollStartedAtRef = React.useRef<number>(0);
  const lastStatusRef = React.useRef<RunStatus | null>(null);

  React.useEffect(() => {
    pollStartedAtRef.current = Date.now();
    lastStatusRef.current = null;
  }, [runId]);

  const query = useQuery(
    {
      queryKey: [...FORENSIC_AGENT_QUERY_KEY, "investigation", runId],
      queryFn: ({ signal }) => agentsApi.getInvestigation(runId as string, signal),
      enabled:
        Boolean(client) &&
        allowed &&
        Boolean(runId) &&
        (options?.enabled ?? true),
      retry: false,
      refetchIntervalInBackground: false,
      refetchInterval: (q) => {
        const now = Date.now();
        if (pollStartedAtRef.current === 0) {
          pollStartedAtRef.current = now;
        }
        const status = q.state.data?.status;
        if (
          status &&
          status !== lastStatusRef.current &&
          (status === "PENDING" || status === "RESUME_PENDING")
        ) {
          pollStartedAtRef.current = now;
        }
        if (status) {
          lastStatusRef.current = status;
        }
        return computeForensicPollInterval(
          status,
          q.state.error,
          pollStartedAtRef.current,
          now,
        );
      },
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
  useInvalidateSessionOn401(query.error, client);
  return query;
}

export function useStartForensicInvestigation() {
  const client = useOptionalQueryClient();
  return useMutation(
    {
      mutationFn: (input: CreateInvestigationInput) =>
        agentsApi.createInvestigation(input),
      retry: false,
      onSuccess: async () => {
        await client?.invalidateQueries({
          queryKey: [...FORENSIC_AGENT_QUERY_KEY, "investigations"],
        });
      },
      onError: (err) => {
        if (err instanceof AgentApiError && err.status === 401 && client) {
          void client.invalidateQueries({ queryKey: AUTH_SESSION_QUERY_KEY });
        }
      },
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}

export function useResumeForensicInvestigation() {
  const client = useOptionalQueryClient();
  return useMutation(
    {
      mutationFn: (args: {
        runId: string;
        payload: ResumeInvestigationInput;
        idempotencyKey: string;
      }) =>
        agentsApi.resumeInvestigation(
          args.runId,
          args.payload,
          args.idempotencyKey,
        ),
      retry: false,
      onSuccess: async (data) => {
        await Promise.all([
          client?.invalidateQueries({
            queryKey: [...FORENSIC_AGENT_QUERY_KEY, "investigation", data.run_id],
          }),
          client?.invalidateQueries({
            queryKey: [...FORENSIC_AGENT_QUERY_KEY, "investigations"],
          }),
          client?.invalidateQueries({
            queryKey: [...FORENSIC_AGENT_QUERY_KEY, "escalations"],
          }),
        ]);
      },
      onError: (err) => {
        if (err instanceof AgentApiError && err.status === 401 && client) {
          void client.invalidateQueries({ queryKey: AUTH_SESSION_QUERY_KEY });
        }
      },
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}

export function useForensicEscalations(
  filters: ListEscalationsFilters,
  options?: { enabled?: boolean },
) {
  const client = useOptionalQueryClient();
  const session = useAuthSession();
  const allowed =
    session.data?.authenticated === true &&
    isInternalOps(session.data?.user?.role);

  const query = useQuery(
    {
      queryKey: [
        ...FORENSIC_AGENT_QUERY_KEY,
        "escalations",
        filters.status ?? null,
        filters.ticker ?? null,
        filters.limit ?? 20,
        filters.offset ?? 0,
      ],
      queryFn: ({ signal }) => agentsApi.listEscalations(filters, signal),
      enabled: Boolean(client) && allowed && (options?.enabled ?? true),
      retry: false,
      staleTime: 10_000,
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
  useInvalidateSessionOn401(query.error, client);
  return query;
}

export function usePatchForensicEscalation() {
  const client = useOptionalQueryClient();
  return useMutation(
    {
      mutationFn: (args: { escalationId: string; payload: PatchEscalationInput }) =>
        agentsApi.patchEscalation(args.escalationId, args.payload),
      retry: false,
      onSuccess: async () => {
        await client?.invalidateQueries({
          queryKey: [...FORENSIC_AGENT_QUERY_KEY, "escalations"],
        });
      },
      onError: (err) => {
        if (err instanceof AgentApiError && err.status === 401 && client) {
          void client.invalidateQueries({ queryKey: AUTH_SESSION_QUERY_KEY });
        }
      },
    },
    client ?? FALLBACK_QUERY_CLIENT,
  );
}
