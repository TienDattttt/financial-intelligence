import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import { apiRequest, apiRequestFormData } from "@/api/client";
import { useSession } from "@/auth/session-provider";
import type { components } from "@/types/api.generated";

type Schemas = components["schemas"];

export type UserRole = Schemas["UserRole"];

// S21 Private Credit types
export type PrivateScoreResponse = Schemas["PrivateScoreResponse"];
export type PrivateDossierPreviewResponse = Schemas["PrivateDossierPreviewResponse"] & {
  readonly latest_score?: PrivateScoreResponse | null;
};
export type PrivateDossierListResponse = Schemas["PrivateDossierListResponse"];
export type PrivateDossierSummaryItem = Schemas["PrivateDossierSummaryItem"];
export type PrivateDossierDeleteResponse = Schemas["PrivateDossierDeleteResponse"];
export type PrivateScoreRequest = Schemas["PrivateScoreRequest"];
export type PrivateParsedLineItem = Schemas["PrivateParsedLineItem"];
export type PrivateRedFlagItem = Schemas["PrivateRedFlagItem"];
export type Qg1DiscrepancyItem = Schemas["Qg1DiscrepancyItem"];
export type Qg1ReportResponse = Schemas["Qg1ReportResponse"];
export type PrivateTaxonomyOption = "VAS_TT200_2014" | "VAS_TT99_2025";

// S22 Methodology types
export type MetaDictionaryResponse = Schemas["MetaDictionaryResponse"];
export type RatioDictionaryItem = Schemas["RatioDictionaryItem"];
export type RedFlagDictionaryItem = Schemas["RedFlagDictionaryItem"];
export type ModelCardResponse = Schemas["ModelCardResponse"];
export type QualitySummaryPageResponse = Schemas["QualitySummaryPageResponse"];
export type QualitySummaryItem = Schemas["QualitySummaryItem"];

// S23 B2B Developers types
export type ApiKeyListResponse = Schemas["ApiKeyListResponse"];
export type ApiKeyMetadataItem = Schemas["ApiKeyMetadataItem"];
export type ApiKeyCreateRequest = Schemas["ApiKeyCreateRequest"];
export type ApiKeyCreateResponse = Schemas["ApiKeyCreateResponse"];
export type ApiKeyRevokeResponse = Schemas["ApiKeyRevokeResponse"];
export type ApiUsageSummaryResponse = Schemas["ApiUsageSummaryResponse"];
export type B2BWebhookListResponse = Schemas["B2BWebhookListResponse"];
export type B2BWebhookItem = Schemas["B2BWebhookItem"];
export type B2BWebhookCreateRequest = Schemas["B2BWebhookCreateRequest"];
export type B2BWebhookCreateResponse = Schemas["B2BWebhookCreateResponse"];
export type B2BWebhookDeleteResponse = Schemas["B2BWebhookDeleteResponse"];
export type B2BWebhookTestResponse = Schemas["B2BWebhookTestResponse"];

// S25 Ops QA & HITL types
export type AuditQuarantinePageResponse = Schemas["AuditQuarantinePageResponse"];
export type AuditQuarantineItem = Schemas["AuditQuarantineItem"];
export type OpsQaQueueResponse = Schemas["OpsQaQueueResponse"];
export type OpsQuarantineTicketItem = Schemas["OpsQuarantineTicketItem"];
export type OpsRevisionItem = Schemas["OpsRevisionItem"];
export type OpsQaSyncResponse = Schemas["OpsQaSyncResponse"];
export type OpsAssignTicketRequest = Schemas["OpsAssignTicketRequest"];
export type OpsSubmitRevisionRequest = Schemas["OpsSubmitRevisionRequest"];
export type OpsDecisionRequest = Schemas["OpsDecisionRequest"];
export type OpsTicketMutationResponse = Schemas["OpsTicketMutationResponse"];
export type OpsIssuerLifecycleResponse = Schemas["OpsIssuerLifecycleResponse"];
export type IssuerLifecycleItem = Schemas["IssuerLifecycleItem"];
export type IssuerLifecycleEventItem = Schemas["IssuerLifecycleEventItem"];
export type OpsIssuerSyncRequest = Schemas["OpsIssuerSyncRequest"];
export type OpsIssuerSyncResponse = Schemas["OpsIssuerSyncResponse"];
export type AuditLogsPageResponse = Schemas["AuditLogsPageResponse"];
export type AuditLogItemResponse = Schemas["AuditLogItemResponse"];
export type HitlSummaryResponse = Schemas["HitlSummaryResponse"];
export type HitlSummaryCell = Schemas["HitlSummaryCell"];
export type HitlFeedbackRequest = Schemas["HitlFeedbackRequest"];
export type HitlReasonCategory = HitlFeedbackRequest["reason_category"];
export type HitlFeedbackItem = Schemas["HitlFeedbackItem"];

export const PRIVATE_CREDIT_DOSSIERS_KEY = ["private-credit", "dossiers"] as const;
export const META_DICTIONARY_KEY = ["meta", "dictionary"] as const;
export const META_MODEL_CARD_KEY = ["meta", "model-card"] as const;
export const QUALITY_SUMMARY_KEY = ["methodology", "quality-summary"] as const;
export const PUBLIC_QUALITY_QUARANTINE_KEY = ["methodology", "quality-quarantine"] as const;
export const B2B_KEYS_QUERY_KEY = ["b2b", "keys"] as const;
export const B2B_USAGE_QUERY_KEY = ["b2b", "usage"] as const;
export const B2B_WEBHOOKS_QUERY_KEY = ["b2b", "webhooks"] as const;
export const OPS_QUARANTINE_QUERY_KEY = ["ops", "quarantine"] as const;
export const OPS_QA_QUEUE_QUERY_KEY = ["ops", "qa-queue"] as const;
export const OPS_ISSUER_LIFECYCLE_QUERY_KEY = ["ops", "issuer-lifecycle"] as const;
export const OPS_AUDIT_LOGS_QUERY_KEY = ["ops", "audit-logs"] as const;
export const HITL_SUMMARY_QUERY_KEY = ["hitl", "summary"] as const;

function hasAllowedRole(
  status: string,
  role: UserRole | undefined | null,
  allowed: readonly UserRole[],
): boolean {
  return status === "authenticated" && Boolean(role && allowed.includes(role));
}

export function buildPrivateCreditTemplatePath(
  taxonomy: PrivateTaxonomyOption = "VAS_TT99_2025",
): string {
  return `/api/v3/private-credit/template.xlsx?taxonomy=${encodeURIComponent(taxonomy)}`;
}

// ---------- S21 Private Credit Fetchers & Hooks ----------

export async function fetchPrivateCreditDossiers(
  signal?: AbortSignal,
): Promise<PrivateDossierListResponse> {
  return apiRequest<PrivateDossierListResponse>(
    "/api/v3/private-credit/dossiers",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function fetchPrivateCreditDossier(
  dossierId: string,
  signal?: AbortSignal,
): Promise<PrivateDossierPreviewResponse> {
  return apiRequest<PrivateDossierPreviewResponse>(
    `/api/v3/private-credit/dossiers/${encodeURIComponent(dossierId)}`,
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function parsePrivateCreditWorkbook(
  formData: FormData,
  signal?: AbortSignal,
): Promise<PrivateDossierPreviewResponse> {
  return apiRequestFormData<PrivateDossierPreviewResponse>(
    "/api/v3/private-credit/parse",
    formData,
    { skipSnapshotPin: true, signal },
  );
}

export async function scorePrivateCreditDossier(
  dossierId: string,
  body?: PrivateScoreRequest,
): Promise<PrivateScoreResponse> {
  return apiRequest<PrivateScoreResponse>(
    `/api/v3/private-credit/dossiers/${encodeURIComponent(dossierId)}/score`,
    {
      method: "POST",
      body: body ? JSON.stringify(body) : undefined,
    },
    { skipSnapshotPin: true },
  );
}

export async function deletePrivateCreditDossier(
  dossierId: string,
): Promise<PrivateDossierDeleteResponse> {
  return apiRequest<PrivateDossierDeleteResponse>(
    `/api/v3/private-credit/dossiers/${encodeURIComponent(dossierId)}`,
    { method: "DELETE" },
    { skipSnapshotPin: true },
  );
}

export function usePrivateCreditDossiersQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<PrivateDossierListResponse> {
  const session = useSession();
  const canAccess = hasAllowedRole(session.status, session.user?.role, [
    "USER",
    "RESEARCHER",
    "INTERNAL_OPS",
  ]);
  return useQuery<PrivateDossierListResponse>({
    queryKey: PRIVATE_CREDIT_DOSSIERS_KEY,
    queryFn: ({ signal }) => fetchPrivateCreditDossiers(signal),
    staleTime: 30_000,
    enabled: canAccess && (options?.enabled ?? true),
  });
}

export function usePrivateCreditDossierQuery(
  dossierId: string | null,
  options?: { readonly enabled?: boolean },
): UseQueryResult<PrivateDossierPreviewResponse> {
  const session = useSession();
  const canAccess = hasAllowedRole(session.status, session.user?.role, [
    "USER",
    "RESEARCHER",
    "INTERNAL_OPS",
  ]);
  return useQuery<PrivateDossierPreviewResponse>({
    queryKey: [...PRIVATE_CREDIT_DOSSIERS_KEY, dossierId ?? ""],
    queryFn: ({ signal }) => fetchPrivateCreditDossier(dossierId ?? "", signal),
    staleTime: 30_000,
    enabled: canAccess && Boolean(dossierId) && (options?.enabled ?? true),
  });
}

export function useParsePrivateCreditMutation(): UseMutationResult<
  PrivateDossierPreviewResponse,
  Error,
  FormData
> {
  const queryClient = useQueryClient();
  return useMutation<PrivateDossierPreviewResponse, Error, FormData>({
    mutationFn: (formData) => parsePrivateCreditWorkbook(formData),
    onSuccess: (created) => {
      queryClient.setQueryData<PrivateDossierPreviewResponse>(
        [...PRIVATE_CREDIT_DOSSIERS_KEY, created.dossier_id],
        created,
      );
      void queryClient.invalidateQueries({ queryKey: PRIVATE_CREDIT_DOSSIERS_KEY });
    },
  });
}

export function useScorePrivateCreditMutation(): UseMutationResult<
  PrivateScoreResponse,
  Error,
  { readonly dossierId: string; readonly body?: PrivateScoreRequest }
> {
  const queryClient = useQueryClient();
  return useMutation<
    PrivateScoreResponse,
    Error,
    { readonly dossierId: string; readonly body?: PrivateScoreRequest }
  >({
    mutationFn: ({ dossierId, body }) => scorePrivateCreditDossier(dossierId, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: PRIVATE_CREDIT_DOSSIERS_KEY });
    },
  });
}

export function useDeletePrivateCreditDossierMutation(): UseMutationResult<
  PrivateDossierDeleteResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  return useMutation<PrivateDossierDeleteResponse, Error, string>({
    mutationFn: deletePrivateCreditDossier,
    onSuccess: (_res, dossierId) => {
      queryClient.setQueryData<PrivateDossierListResponse>(
        PRIVATE_CREDIT_DOSSIERS_KEY,
        (prev) => {
          if (!prev) return prev;
          return {
            items: prev.items.filter((item) => item.dossier_id !== dossierId),
          };
        },
      );
      void queryClient.invalidateQueries({ queryKey: PRIVATE_CREDIT_DOSSIERS_KEY });
    },
  });
}

// ---------- S22 Methodology Public Fetchers & Hooks (Guest allowed) ----------

export async function fetchMetaDictionary(
  signal?: AbortSignal,
): Promise<MetaDictionaryResponse> {
  return apiRequest<MetaDictionaryResponse>("/api/v2/meta/dictionary", {
    method: "GET",
    signal,
  });
}

export async function fetchMetaModelCard(
  signal?: AbortSignal,
): Promise<ModelCardResponse> {
  return apiRequest<ModelCardResponse>("/api/v2/meta/model-card", {
    method: "GET",
    signal,
  });
}

export async function fetchQualitySummary(
  limit = 25,
  offset = 0,
  signal?: AbortSignal,
): Promise<QualitySummaryPageResponse> {
  return apiRequest<QualitySummaryPageResponse>(
    `/api/v1/quality/summary?limit=${limit}&offset=${offset}`,
    { method: "GET", signal },
  );
}

export function useMetaDictionaryQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<MetaDictionaryResponse> {
  return useQuery<MetaDictionaryResponse>({
    queryKey: META_DICTIONARY_KEY,
    queryFn: ({ signal }) => fetchMetaDictionary(signal),
    staleTime: 5 * 60_000,
    enabled: options?.enabled ?? true,
  });
}

export function useMetaModelCardQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<ModelCardResponse> {
  return useQuery<ModelCardResponse>({
    queryKey: META_MODEL_CARD_KEY,
    queryFn: ({ signal }) => fetchMetaModelCard(signal),
    staleTime: 5 * 60_000,
    enabled: options?.enabled ?? true,
  });
}

export function useQualitySummaryQuery(
  limit = 25,
  offset = 0,
  options?: { readonly enabled?: boolean },
): UseQueryResult<QualitySummaryPageResponse> {
  return useQuery<QualitySummaryPageResponse>({
    queryKey: [...QUALITY_SUMMARY_KEY, limit, offset],
    queryFn: ({ signal }) => fetchQualitySummary(limit, offset, signal),
    staleTime: 5 * 60_000,
    enabled: options?.enabled ?? true,
  });
}

export function usePublicQualityQuarantineQuery(
  limit = 15,
  offset = 0,
  options?: { readonly enabled?: boolean },
): UseQueryResult<AuditQuarantinePageResponse> {
  return useQuery<AuditQuarantinePageResponse>({
    queryKey: [...PUBLIC_QUALITY_QUARANTINE_KEY, limit, offset],
    queryFn: ({ signal }) => fetchOpsQuarantine(limit, offset, signal),
    staleTime: 5 * 60_000,
    enabled: options?.enabled ?? true,
  });
}

// ---------- S23 Developers B2B Fetchers & Hooks ----------

export async function fetchB2bKeys(signal?: AbortSignal): Promise<ApiKeyListResponse> {
  return apiRequest<ApiKeyListResponse>(
    "/api/v3/b2b/keys",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function createB2bKey(
  payload: ApiKeyCreateRequest,
): Promise<ApiKeyCreateResponse> {
  return apiRequest<ApiKeyCreateResponse>(
    "/api/v3/b2b/keys",
    { method: "POST", body: JSON.stringify(payload) },
    { skipSnapshotPin: true },
  );
}

export async function rotateB2bKey(keyId: string): Promise<ApiKeyCreateResponse> {
  return apiRequest<ApiKeyCreateResponse>(
    `/api/v3/b2b/keys/${encodeURIComponent(keyId)}/rotate`,
    { method: "POST" },
    { skipSnapshotPin: true },
  );
}

export async function revokeB2bKey(keyId: string): Promise<ApiKeyRevokeResponse> {
  return apiRequest<ApiKeyRevokeResponse>(
    `/api/v3/b2b/keys/${encodeURIComponent(keyId)}`,
    { method: "DELETE" },
    { skipSnapshotPin: true },
  );
}

export async function fetchB2bUsage(
  params?: { readonly from?: string | null; readonly to?: string | null },
  signal?: AbortSignal,
): Promise<ApiUsageSummaryResponse> {
  const qs = new URLSearchParams();
  if (params?.from) qs.set("from", params.from);
  if (params?.to) qs.set("to", params.to);
  const suffix = qs.toString();
  return apiRequest<ApiUsageSummaryResponse>(
    `/api/v3/b2b/usage${suffix ? `?${suffix}` : ""}`,
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function fetchB2bWebhooks(
  signal?: AbortSignal,
): Promise<B2BWebhookListResponse> {
  return apiRequest<B2BWebhookListResponse>(
    "/api/v3/b2b/webhooks",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function createB2bWebhook(
  payload: B2BWebhookCreateRequest,
): Promise<B2BWebhookCreateResponse> {
  return apiRequest<B2BWebhookCreateResponse>(
    "/api/v3/b2b/webhooks",
    { method: "POST", body: JSON.stringify(payload) },
    { skipSnapshotPin: true },
  );
}

export async function deleteB2bWebhook(
  endpointId: string,
): Promise<B2BWebhookDeleteResponse> {
  return apiRequest<B2BWebhookDeleteResponse>(
    `/api/v3/b2b/webhooks/${encodeURIComponent(endpointId)}`,
    { method: "DELETE" },
    { skipSnapshotPin: true },
  );
}

export async function testB2bWebhook(
  endpointId: string,
): Promise<B2BWebhookTestResponse> {
  return apiRequest<B2BWebhookTestResponse>(
    `/api/v3/b2b/webhooks/${encodeURIComponent(endpointId)}/test`,
    { method: "POST" },
    { skipSnapshotPin: true },
  );
}

export function useB2bKeysQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<ApiKeyListResponse> {
  const session = useSession();
  const canAccess = hasAllowedRole(session.status, session.user?.role, [
    "USER",
    "RESEARCHER",
    "INTERNAL_OPS",
  ]);
  return useQuery<ApiKeyListResponse>({
    queryKey: B2B_KEYS_QUERY_KEY,
    queryFn: ({ signal }) => fetchB2bKeys(signal),
    staleTime: 30_000,
    enabled: canAccess && (options?.enabled ?? true),
  });
}

export function useB2bUsageQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<ApiUsageSummaryResponse> {
  const session = useSession();
  const canAccess = hasAllowedRole(session.status, session.user?.role, [
    "USER",
    "RESEARCHER",
    "INTERNAL_OPS",
  ]);
  return useQuery<ApiUsageSummaryResponse>({
    queryKey: B2B_USAGE_QUERY_KEY,
    queryFn: ({ signal }) => fetchB2bUsage(undefined, signal),
    staleTime: 30_000,
    enabled: canAccess && (options?.enabled ?? true),
  });
}

export function useB2bWebhooksQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<B2BWebhookListResponse> {
  const session = useSession();
  const canAccess = hasAllowedRole(session.status, session.user?.role, [
    "USER",
    "RESEARCHER",
    "INTERNAL_OPS",
  ]);
  return useQuery<B2BWebhookListResponse>({
    queryKey: B2B_WEBHOOKS_QUERY_KEY,
    queryFn: ({ signal }) => fetchB2bWebhooks(signal),
    staleTime: 30_000,
    enabled: canAccess && (options?.enabled ?? true),
  });
}

export function useCreateB2bKeyMutation(): UseMutationResult<
  ApiKeyCreateResponse,
  Error,
  ApiKeyCreateRequest
> {
  const queryClient = useQueryClient();
  return useMutation<ApiKeyCreateResponse, Error, ApiKeyCreateRequest>({
    mutationFn: createB2bKey,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: B2B_KEYS_QUERY_KEY });
    },
  });
}

export function useRotateB2bKeyMutation(): UseMutationResult<
  ApiKeyCreateResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  return useMutation<ApiKeyCreateResponse, Error, string>({
    mutationFn: rotateB2bKey,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: B2B_KEYS_QUERY_KEY });
    },
  });
}

export function useRevokeB2bKeyMutation(): UseMutationResult<
  ApiKeyRevokeResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  return useMutation<ApiKeyRevokeResponse, Error, string>({
    mutationFn: revokeB2bKey,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: B2B_KEYS_QUERY_KEY });
    },
  });
}

export function useCreateB2bWebhookMutation(): UseMutationResult<
  B2BWebhookCreateResponse,
  Error,
  B2BWebhookCreateRequest
> {
  const queryClient = useQueryClient();
  return useMutation<B2BWebhookCreateResponse, Error, B2BWebhookCreateRequest>({
    mutationFn: createB2bWebhook,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: B2B_WEBHOOKS_QUERY_KEY });
    },
  });
}

export function useDeleteB2bWebhookMutation(): UseMutationResult<
  B2BWebhookDeleteResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  return useMutation<B2BWebhookDeleteResponse, Error, string>({
    mutationFn: deleteB2bWebhook,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: B2B_WEBHOOKS_QUERY_KEY });
    },
  });
}

export function useTestB2bWebhookMutation(): UseMutationResult<
  B2BWebhookTestResponse,
  Error,
  string
> {
  const queryClient = useQueryClient();
  return useMutation<B2BWebhookTestResponse, Error, string>({
    mutationFn: testB2bWebhook,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: B2B_WEBHOOKS_QUERY_KEY });
    },
  });
}

// ---------- S25 Ops QA & HITL Fetchers & Hooks ----------

export type OpsQaTicketStatusFilter = "OPEN" | "IN_REVIEW" | "RESOLVED" | null;

export async function fetchOpsQuarantine(
  limit = 25,
  offset = 0,
  signal?: AbortSignal,
): Promise<AuditQuarantinePageResponse> {
  return apiRequest<AuditQuarantinePageResponse>(
    `/api/v1/quality/quarantine?limit=${limit}&offset=${offset}`,
    { method: "GET", signal },
  );
}

export async function fetchOpsQaQueue(
  status?: OpsQaTicketStatusFilter,
  signal?: AbortSignal,
): Promise<OpsQaQueueResponse> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  return apiRequest<OpsQaQueueResponse>(
    `/api/v3/ops/qa-queue${qs}`,
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function syncOpsQaQueue(): Promise<OpsQaSyncResponse> {
  return apiRequest<OpsQaSyncResponse>(
    "/api/v3/ops/qa-queue/sync",
    { method: "POST" },
    { skipSnapshotPin: true },
  );
}

export async function assignOpsQaTicket(
  ticketId: string,
  payload: OpsAssignTicketRequest,
): Promise<OpsTicketMutationResponse> {
  return apiRequest<OpsTicketMutationResponse>(
    `/api/v3/ops/qa-queue/${encodeURIComponent(ticketId)}/assign`,
    { method: "POST", body: JSON.stringify(payload) },
    { skipSnapshotPin: true },
  );
}

export async function submitOpsQaRevision(
  ticketId: string,
  payload: OpsSubmitRevisionRequest,
): Promise<OpsTicketMutationResponse> {
  return apiRequest<OpsTicketMutationResponse>(
    `/api/v3/ops/qa-queue/${encodeURIComponent(ticketId)}/submit-revision`,
    { method: "POST", body: JSON.stringify(payload) },
    { skipSnapshotPin: true },
  );
}

export async function decideOpsQaTicket(
  ticketId: string,
  payload: OpsDecisionRequest,
): Promise<OpsTicketMutationResponse> {
  return apiRequest<OpsTicketMutationResponse>(
    `/api/v3/ops/qa-queue/${encodeURIComponent(ticketId)}/decision`,
    { method: "POST", body: JSON.stringify(payload) },
    { skipSnapshotPin: true },
  );
}

export async function fetchOpsAuditLogs(
  limit = 25,
  offset = 0,
  action?: string | null,
  signal?: AbortSignal,
): Promise<AuditLogsPageResponse> {
  const qs = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (action?.trim()) {
    qs.set("action", action.trim());
  }
  return apiRequest<AuditLogsPageResponse>(
    `/api/v3/ops/audit-logs?${qs.toString()}`,
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function fetchHitlSummary(
  signal?: AbortSignal,
): Promise<HitlSummaryResponse> {
  return apiRequest<HitlSummaryResponse>(
    "/api/v3/hitl/summary",
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function submitHitlFeedback(
  payload: HitlFeedbackRequest,
): Promise<HitlFeedbackItem> {
  return apiRequest<HitlFeedbackItem>(
    "/api/v3/hitl/feedback",
    { method: "POST", body: JSON.stringify(payload) },
    { skipSnapshotPin: true },
  );
}

export function useOpsQuarantineQuery(
  limit = 25,
  offset = 0,
  options?: { readonly enabled?: boolean },
): UseQueryResult<AuditQuarantinePageResponse> {
  const session = useSession();
  const isOps = hasAllowedRole(session.status, session.user?.role, ["INTERNAL_OPS"]);
  return useQuery<AuditQuarantinePageResponse>({
    queryKey: [...OPS_QUARANTINE_QUERY_KEY, limit, offset],
    queryFn: ({ signal }) => fetchOpsQuarantine(limit, offset, signal),
    staleTime: 30_000,
    enabled: isOps && (options?.enabled ?? true),
  });
}

export function useOpsQaQueueQuery(
  status: OpsQaTicketStatusFilter = null,
  options?: { readonly enabled?: boolean },
): UseQueryResult<OpsQaQueueResponse> {
  const session = useSession();
  const isOps = hasAllowedRole(session.status, session.user?.role, ["INTERNAL_OPS"]);
  return useQuery<OpsQaQueueResponse>({
    queryKey: [...OPS_QA_QUEUE_QUERY_KEY, status ?? "ALL"],
    queryFn: ({ signal }) => fetchOpsQaQueue(status, signal),
    staleTime: 15_000,
    enabled: isOps && (options?.enabled ?? true),
  });
}

export function useOpsAuditLogsQuery(
  limit = 25,
  offset = 0,
  action?: string | null,
  options?: { readonly enabled?: boolean },
): UseQueryResult<AuditLogsPageResponse> {
  const session = useSession();
  const isOps = hasAllowedRole(session.status, session.user?.role, ["INTERNAL_OPS"]);
  return useQuery<AuditLogsPageResponse>({
    queryKey: [...OPS_AUDIT_LOGS_QUERY_KEY, limit, offset, action ?? "ALL"],
    queryFn: ({ signal }) => fetchOpsAuditLogs(limit, offset, action, signal),
    staleTime: 15_000,
    enabled: isOps && (options?.enabled ?? true),
  });
}

export function useHitlSummaryQuery(options?: {
  readonly enabled?: boolean;
}): UseQueryResult<HitlSummaryResponse> {
  const session = useSession();
  const isOps = hasAllowedRole(session.status, session.user?.role, ["INTERNAL_OPS"]);
  return useQuery<HitlSummaryResponse>({
    queryKey: HITL_SUMMARY_QUERY_KEY,
    queryFn: ({ signal }) => fetchHitlSummary(signal),
    staleTime: 30_000,
    enabled: isOps && (options?.enabled ?? true),
  });
}

export function useOpsQaSyncMutation(): UseMutationResult<
  OpsQaSyncResponse,
  Error,
  void
> {
  const queryClient = useQueryClient();
  return useMutation<OpsQaSyncResponse, Error, void>({
    mutationFn: () => syncOpsQaQueue(),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: OPS_QA_QUEUE_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: OPS_QUARANTINE_QUERY_KEY });
    },
  });
}

export function useOpsAssignTicketMutation(): UseMutationResult<
  OpsTicketMutationResponse,
  Error,
  { readonly ticketId: string; readonly payload: OpsAssignTicketRequest }
> {
  const queryClient = useQueryClient();
  return useMutation<
    OpsTicketMutationResponse,
    Error,
    { readonly ticketId: string; readonly payload: OpsAssignTicketRequest }
  >({
    mutationFn: ({ ticketId, payload }) => assignOpsQaTicket(ticketId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: OPS_QA_QUEUE_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: OPS_AUDIT_LOGS_QUERY_KEY });
    },
  });
}

export function useOpsSubmitRevisionMutation(): UseMutationResult<
  OpsTicketMutationResponse,
  Error,
  { readonly ticketId: string; readonly payload: OpsSubmitRevisionRequest }
> {
  const queryClient = useQueryClient();
  return useMutation<
    OpsTicketMutationResponse,
    Error,
    { readonly ticketId: string; readonly payload: OpsSubmitRevisionRequest }
  >({
    mutationFn: ({ ticketId, payload }) => submitOpsQaRevision(ticketId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: OPS_QA_QUEUE_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: OPS_AUDIT_LOGS_QUERY_KEY });
    },
  });
}

export function useOpsDecideTicketMutation(): UseMutationResult<
  OpsTicketMutationResponse,
  Error,
  { readonly ticketId: string; readonly payload: OpsDecisionRequest }
> {
  const queryClient = useQueryClient();
  return useMutation<
    OpsTicketMutationResponse,
    Error,
    { readonly ticketId: string; readonly payload: OpsDecisionRequest }
  >({
    mutationFn: ({ ticketId, payload }) => decideOpsQaTicket(ticketId, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: OPS_QA_QUEUE_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: OPS_AUDIT_LOGS_QUERY_KEY });
    },
  });
}

export function useSubmitHitlFeedbackMutation(): UseMutationResult<
  HitlFeedbackItem,
  Error,
  HitlFeedbackRequest
> {
  const queryClient = useQueryClient();
  return useMutation<HitlFeedbackItem, Error, HitlFeedbackRequest>({
    mutationFn: submitHitlFeedback,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: HITL_SUMMARY_QUERY_KEY });
    },
  });
}

export interface OpsIssuerLifecycleQueryParams {
  readonly exchange?: string | null;
  readonly q?: string | null;
  readonly limit?: number;
  readonly offset?: number;
}

export async function fetchOpsIssuerLifecycle(
  params?: OpsIssuerLifecycleQueryParams,
  signal?: AbortSignal,
): Promise<OpsIssuerLifecycleResponse> {
  const qs = new URLSearchParams();
  if (params?.exchange?.trim()) qs.set("exchange", params.exchange.trim());
  if (params?.q?.trim()) qs.set("q", params.q.trim());
  qs.set("limit", String(params?.limit ?? 30));
  qs.set("offset", String(params?.offset ?? 0));
  return apiRequest<OpsIssuerLifecycleResponse>(
    `/api/v3/ops/issuers/lifecycle?${qs.toString()}`,
    { method: "GET", signal },
    { skipSnapshotPin: true },
  );
}

export async function createOpsIssuerSyncRequest(
  payload: OpsIssuerSyncRequest,
): Promise<OpsIssuerSyncResponse> {
  return apiRequest<OpsIssuerSyncResponse>(
    "/api/v3/ops/issuers/sync-request",
    { method: "POST", body: JSON.stringify(payload) },
    { skipSnapshotPin: true },
  );
}

export function useOpsIssuerLifecycleQuery(
  params?: OpsIssuerLifecycleQueryParams,
  options?: { readonly enabled?: boolean },
): UseQueryResult<OpsIssuerLifecycleResponse> {
  const session = useSession();
  const isOps = hasAllowedRole(session.status, session.user?.role, ["INTERNAL_OPS"]);
  return useQuery<OpsIssuerLifecycleResponse>({
    queryKey: [
      ...OPS_ISSUER_LIFECYCLE_QUERY_KEY,
      params?.exchange ?? "ALL",
      params?.q?.trim() ?? "",
      params?.limit ?? 30,
      params?.offset ?? 0,
    ],
    queryFn: ({ signal }) => fetchOpsIssuerLifecycle(params, signal),
    staleTime: 15_000,
    enabled: isOps && (options?.enabled ?? true),
  });
}

export function useCreateIssuerSyncRequestMutation(): UseMutationResult<
  OpsIssuerSyncResponse,
  Error,
  OpsIssuerSyncRequest
> {
  const queryClient = useQueryClient();
  return useMutation<OpsIssuerSyncResponse, Error, OpsIssuerSyncRequest>({
    mutationFn: createOpsIssuerSyncRequest,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: OPS_ISSUER_LIFECYCLE_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: OPS_AUDIT_LOGS_QUERY_KEY });
    },
  });
}
