/**
 * Typed HTTP client for FinIntel V4 Forensic Early-Warning Agent (`/api/v4/agents/*`).
 */
import type { z } from "zod";
import { getPinnedSnapshotId } from "@/lib/api-client";
import {
  AgentErrorCodeSchema,
  CreateInvestigationResponseSchema,
  InvestigationDetailResponseSchema,
  InvestigationListResponseSchema,
  OpsEscalationItemSchema,
  OpsEscalationListResponseSchema,
  ResumeInvestigationResponseSchema,
  type AgentErrorCode,
  type CreateInvestigationInput,
  type CreateInvestigationResponse,
  type InvestigationDetailResponse,
  type InvestigationListResponse,
  type ListEscalationsFilters,
  type ListInvestigationsFilters,
  type OpsEscalationItem,
  type OpsEscalationListResponse,
  type PatchEscalationInput,
  type ResumeInvestigationInput,
  type ResumeInvestigationResponse,
} from "@/lib/agents-schemas";

export * from "@/lib/agents-schemas";

export const AGENT_DISCLOSURE_ALLOWED_HOSTS: ReadonlySet<string> = new Set([
  "cafefnew.mediacdn.vn", "staticfile.hsx.vn", "hsx.vn", "www.hsx.vn",
  "hnx.vn", "www.hnx.vn", "congbothongtin.ssc.gov.vn", "rdp.ssc.gov.vn",
  "static2.vietstock.vn", "s.cafef.vn", "cafef.vn", "iq.vietcap.com.vn",
]);

const INTERNAL_LEAK_RE =
  /([A-Za-z]:\\|\/(?:src|data|Users)\/|\.(?:parquet|sqlite|ducklake|py)\b|Traceback|\b(?:postgres|postgresql|redis|valkey):\/\/|\bValkey\b|look-ahead|\b(?:REGIME_FALLBACK|audit_quarantine|quality_summary|issuer_id|snapshot_id|SCREENING_INDICATOR|DERIVED_Q4_INPUT|BS_IDENTITY_MISMATCH)\b|\b(?:BS|IS|CF)_[A-Z0-9_]+\b|\bRF_(?:0[1-9]|10)(?:_[A-Z0-9_]+)?\b|\bducklake_[A-Za-z0-9_]*\b|\bfinintel_[A-Za-z0-9_]*\b)/i;

const ERROR_FALLBACK_VI: Record<AgentErrorCode, string> = {
  SNAPSHOT_EXPIRED: "Bản dữ liệu đã ghim không còn khả dụng hoặc đã hết hạn. Vui lòng tải lại dữ liệu mới nhất.",
  DAILY_BUDGET_EXCEEDED: "Ngân sách xử lý phân tích tự động trong ngày đã đạt giới hạn.",
  MONTHLY_BUDGET_EXCEEDED: "Ngân sách xử lý phân tích tự động trong tháng đã đạt giới hạn.",
  USER_QUOTA_EXCEEDED: "Tài khoản đã đạt giới hạn lượt điều tra trong khung thời gian hiện tại.",
  TICKER_COOLDOWN: "Mã chứng khoán này đang trong thời gian chờ trước khi tạo phiên điều tra mới.",
  RUN_NOT_AWAITING_HUMAN: "Phiên điều tra hiện không còn ở trạng thái chờ chuyên viên phê duyệt.",
  IDEMPOTENCY_CONFLICT: "Yêu cầu phê duyệt bị trùng khóa với tham số khác. Vui lòng đồng bộ lại trạng thái.",
  ROLE_FORBIDDEN: "Vai trò tài khoản hiện tại không có quyền thực hiện thao tác điều tra này.",
  EVENT_TICKER_MISMATCH: "Sự kiện cảnh báo không khớp với mã chứng khoán đang yêu cầu.",
  LEASE_EXHAUSTED: "Phiên điều tra đã vượt quá số lần thử lại cho phép trên hệ thống xử lý.",
  HITL_TIMEOUT: "Phiên điều tra đã quá thời hạn 24 giờ chờ chuyên viên thẩm định.",
  TICKER_NOT_FOUND: "Không tìm thấy mã chứng khoán này trong bộ dữ liệu hiện hành.",
  RUN_NOT_FOUND: "Không tìm thấy phiên điều tra phân tích.",
  ESCALATION_NOT_FOUND: "Không tìm thấy mục giám sát vận hành tương ứng.",
  FORCE_REFRESH_ACTIVE_RUN: "Đã có phiên điều tra đang xử lý. Chỉ có thể làm mới sau khi phiên trước kết thúc.",
  COMPLIANCE_VIOLATION: "Nội dung chứa cụm từ không phù hợp quy định công bố thông tin.",
  SERVICE_UNAVAILABLE: "Dịch vụ điều tra cảnh báo sớm hiện tạm thời chưa sẵn sàng.",
};

export function getAgentErrorDetailVi(errorCode: string | null | undefined): string {
  const parsed = AgentErrorCodeSchema.safeParse(errorCode);
  return parsed.success
    ? ERROR_FALLBACK_VI[parsed.data]
    : "Phiên điều tra gặp sự cố xử lý trên máy chủ phân tích.";
}

export class AgentApiError extends Error {
  readonly status: number;
  readonly errorCode: AgentErrorCode | null;
  readonly detail: string;
  readonly retryAfterSec: number | null;
  constructor(opts: { status: number; errorCode?: AgentErrorCode | null; detail: string; retryAfterSec?: number | null }) {
    super(opts.detail);
    this.name = "AgentApiError";
    this.status = opts.status;
    this.errorCode = opts.errorCode ?? null;
    this.detail = opts.detail;
    this.retryAfterSec = opts.retryAfterSec ?? null;
  }
}

export function isSafeDisclosureUrl(url: string | null | undefined): boolean {
  if (typeof url !== "string") return false;
  const trimmed = url.trim();
  if (!trimmed || /[\s\u0000-\u001F\u007F]/.test(trimmed)) return false;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "https:" || parsed.username || parsed.password) return false;
    if (parsed.port !== "" && parsed.port !== "443") return false;
    return AGENT_DISCLOSURE_ALLOWED_HOSTS.has(parsed.hostname.toLowerCase());
  } catch {
    return false;
  }
}

export function createIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

function parseRetryAfter(res: Response, payloadRetryAfter: unknown): number | null {
  const headerVal = res.headers.get("Retry-After");
  if (headerVal) {
    const asNum = Number(headerVal.trim());
    if (Number.isFinite(asNum) && asNum > 0) return Math.max(1, Math.ceil(asNum));
    const asDate = Date.parse(headerVal);
    if (Number.isFinite(asDate)) {
      const diffSec = Math.ceil((asDate - Date.now()) / 1000);
      if (diffSec > 0) return diffSec;
    }
  }
  if (typeof payloadRetryAfter === "number" && Number.isFinite(payloadRetryAfter) && payloadRetryAfter > 0) {
    return Math.max(1, Math.ceil(payloadRetryAfter));
  }
  return null;
}

function sanitizeAgentDetail(raw: string, status: number, errorCode: AgentErrorCode | null): string {
  const cleaned = raw.replace(/\s+/g, " ").trim();
  if (cleaned && !INTERNAL_LEAK_RE.test(cleaned)) return cleaned.slice(0, 240);
  if (errorCode && errorCode in ERROR_FALLBACK_VI) return ERROR_FALLBACK_VI[errorCode];
  if (status === 401) return "Vui lòng đăng nhập để sử dụng tính năng điều tra AI.";
  if (status === 403) return ERROR_FALLBACK_VI.ROLE_FORBIDDEN;
  if (status === 404) return ERROR_FALLBACK_VI.RUN_NOT_FOUND;
  if (status === 409) return ERROR_FALLBACK_VI.RUN_NOT_AWAITING_HUMAN;
  if (status === 410) return ERROR_FALLBACK_VI.SNAPSHOT_EXPIRED;
  if (status === 422) return "Tham số yêu cầu điều tra chưa hợp lệ.";
  if (status === 429) return ERROR_FALLBACK_VI.USER_QUOTA_EXCEEDED;
  if (status === 503) return ERROR_FALLBACK_VI.SERVICE_UNAVAILABLE;
  return "Không thể xử lý yêu cầu điều tra với máy chủ phân tích.";
}

function withQuery(path: string, params: Record<string, string | number | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== "") sp.set(k, String(v));
  }
  const qs = sp.toString();
  return qs ? `${path}?${qs}` : path;
}

async function agentFetchParsed<T>(
  input: string,
  schema: z.ZodType<T>,
  init?: RequestInit & { mutating?: boolean },
): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const isMutating = init?.mutating ?? method !== "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init?.body !== undefined) headers["Content-Type"] = "application/json";
  if (isMutating) headers["X-Requested-With"] = "FinIntel-Web";

  const res = await fetch(input, {
    ...init,
    credentials: "include",
    headers: { ...headers, ...(init?.headers as Record<string, string> | undefined) },
  });

  if (!res.ok) {
    let rawDetail = "";
    let errorCode: AgentErrorCode | null = null;
    let payloadRetryAfter: unknown = null;
    try {
      const errBody = (await res.json()) as {
        detail?: unknown; error_code?: unknown; retry_after_seconds?: unknown;
      };
      if (typeof errBody.detail === "string") rawDetail = errBody.detail;
      else if (Array.isArray(errBody.detail) && typeof errBody.detail[0]?.msg === "string") {
        rawDetail = errBody.detail[0].msg;
      }
      const parsedCode = AgentErrorCodeSchema.safeParse(errBody.error_code);
      if (parsedCode.success) errorCode = parsedCode.data;
      payloadRetryAfter = errBody.retry_after_seconds;
    } catch {
      rawDetail = "";
    }
    throw new AgentApiError({
      status: res.status,
      errorCode,
      detail: sanitizeAgentDetail(rawDetail, res.status, errorCode),
      retryAfterSec: parseRetryAfter(res, payloadRetryAfter),
    });
  }

  const parsed = schema.safeParse(await res.json());
  if (!parsed.success) {
    throw new AgentApiError({
      status: 502,
      detail: "Dữ liệu phản hồi từ dịch vụ điều tra không đúng định dạng kỳ vọng.",
    });
  }
  return parsed.data;
}

export const agentsApi = {
  createInvestigation: (
    input: CreateInvestigationInput,
    signal?: AbortSignal,
  ): Promise<CreateInvestigationResponse> => {
    const pin = input.skipPinnedSnapshot
      ? null
      : (input.snapshot_id?.trim() || getPinnedSnapshotId());
    const headers: Record<string, string> = { "X-Pin-Snapshot-Strict": "1" };
    if (pin) headers["X-Pin-Snapshot-ID"] = pin;
    return agentFetchParsed("/api/v4/agents/investigations", CreateInvestigationResponseSchema, {
      method: "POST",
      headers,
      signal,
      body: JSON.stringify({
        ticker: input.ticker.trim().toUpperCase(),
        snapshot_id: pin,
        trigger_event_id: input.trigger_event_id ?? null,
        include_pdf: input.include_pdf ?? true,
        hitl_enabled: input.hitl_enabled ?? true,
        force_refresh: input.force_refresh ?? false,
      }),
    });
  },

  listInvestigations: (
    filters?: ListInvestigationsFilters,
    signal?: AbortSignal,
  ): Promise<InvestigationListResponse> =>
    agentFetchParsed(
      withQuery("/api/v4/agents/investigations", {
        ticker: filters?.ticker?.trim().toUpperCase(),
        status: filters?.status,
        trigger_type: filters?.trigger_type,
        run_snapshot_id: filters?.run_snapshot_id,
        trigger_event_id: filters?.trigger_event_id,
        limit: filters?.limit,
        offset: filters?.offset,
      }),
      InvestigationListResponseSchema,
      { signal, mutating: false },
    ),

  getInvestigation: (runId: string, signal?: AbortSignal): Promise<InvestigationDetailResponse> =>
    agentFetchParsed(
      `/api/v4/agents/investigations/${encodeURIComponent(runId)}`,
      InvestigationDetailResponseSchema,
      { signal, mutating: false },
    ),

  resumeInvestigation: (
    runId: string,
    payload: ResumeInvestigationInput,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ResumeInvestigationResponse> =>
    agentFetchParsed(
      `/api/v4/agents/investigations/${encodeURIComponent(runId)}/resume`,
      ResumeInvestigationResponseSchema,
      {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: JSON.stringify({
          action: payload.action,
          stress_overrides: payload.stress_overrides ?? null,
          approve_ops_qa_ticket: Boolean(payload.approve_ops_qa_ticket),
        }),
        signal,
      },
    ),

  listEscalations: (
    filters?: ListEscalationsFilters,
    signal?: AbortSignal,
  ): Promise<OpsEscalationListResponse> =>
    agentFetchParsed(
      withQuery("/api/v4/agents/escalations", {
        status: filters?.status,
        ticker: filters?.ticker?.trim().toUpperCase(),
        limit: filters?.limit,
        offset: filters?.offset,
      }),
      OpsEscalationListResponseSchema,
      { signal, mutating: false },
    ),

  patchEscalation: (
    escalationId: string,
    payload: PatchEscalationInput,
    signal?: AbortSignal,
  ): Promise<OpsEscalationItem> =>
    agentFetchParsed(
      `/api/v4/agents/escalations/${encodeURIComponent(escalationId)}`,
      OpsEscalationItemSchema,
      {
        method: "PATCH",
        body: JSON.stringify({
          status: payload.status,
          resolution_note: payload.resolution_note?.trim() || null,
        }),
        signal,
      },
    ),
};
