import { ApiError } from "@/api/client";
import type {
  ClaimCategory,
  ClaimUnit,
  EscalationCategory,
  EscalationStatus,
  ExecutionMode,
  RunStatus,
  VerifierStatus,
} from "@/api/queries/forensic-agent-types";
import { sanitizeClientError } from "@/api/sanitizer";
import { DEFAULT_SAFE_FALLBACK_VI, sanitizeTextVi } from "@/compliance/legal";
import {
  formatDateVi,
  formatDaysVi,
  formatIntegerVi,
  formatMultipleVi,
  formatNumberVi,
  formatPercentPointsVi,
  formatPercentVi,
  formatVndBillionsVi,
} from "@/utils/format-vn";

export type SemanticTone = "low" | "mid" | "high" | "accent" | "neutral";

export const ALLOWED_FORENSIC_LINK_HOSTS: ReadonlySet<string> = new Set<string>([
  "cafefnew.mediacdn.vn",
  "staticfile.hsx.vn",
  "hsx.vn",
  "www.hsx.vn",
  "hnx.vn",
  "www.hnx.vn",
  "congbothongtin.ssc.gov.vn",
  "rdp.ssc.gov.vn",
  "static2.vietstock.vn",
  "s.cafef.vn",
  "cafef.vn",
  "iq.vietcap.com.vn",
]);

const EXTRA_TECH_TOKEN_RE =
  /\b(?:snapshot_id|valkey|screening_indicator|derived_q4_input|bs_identity_mismatch)\b|look-ahead/i;

export function isAllowedForensicPdfUrl(rawUrl: string | null | undefined): boolean {
  if (typeof rawUrl !== "string") return false;
  const trimmed = rawUrl.trim();
  if (!trimmed) return false;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "https:") return false;
    if (parsed.username || parsed.password) return false;
    return ALLOWED_FORENSIC_LINK_HOSTS.has(parsed.hostname.toLowerCase());
  } catch {
    return false;
  }
}

export function sanitizeForensicTextVi(
  raw: string | null | undefined,
  fallback: string = DEFAULT_SAFE_FALLBACK_VI,
): string {
  if (typeof raw !== "string") return fallback;
  const trimmed = raw.replace(/\s+/g, " ").trim();
  if (!trimmed || EXTRA_TECH_TOKEN_RE.test(trimmed)) return fallback;
  return sanitizeTextVi(trimmed, fallback);
}

export const RUN_STATUS_META: Record<RunStatus, { readonly labelVi: string; readonly tone: SemanticTone }> = {
  PENDING: { labelVi: "Đang xếp hàng", tone: "accent" },
  RUNNING: { labelVi: "Đang điều tra", tone: "accent" },
  AWAITING_HUMAN: { labelVi: "Chờ thẩm định", tone: "mid" },
  RESUME_PENDING: { labelVi: "Đang tiếp tục", tone: "accent" },
  COMPLETED: { labelVi: "Hoàn tất", tone: "low" },
  ABSTAINED: { labelVi: "Bảo lưu thận trọng", tone: "mid" },
  FAILED: { labelVi: "Không hoàn tất", tone: "high" },
  CANCELLED: { labelVi: "Đã hủy", tone: "neutral" },
};

export const VERIFIER_STATUS_META: Record<
  VerifierStatus,
  { readonly labelVi: string; readonly tone: SemanticTone }
> = {
  CERTIFIED: { labelVi: "Đã chứng thực", tone: "low" },
  REPAIRED_CERTIFIED: { labelVi: "Đã hiệu chỉnh & chứng thực", tone: "accent" },
  ABSTAINED: { labelVi: "Bảo lưu thận trọng", tone: "mid" },
  REJECTED: { labelVi: "Từ chối xuất bản", tone: "high" },
};

export function formatExecutionModeLabelVi(mode: ExecutionMode): string {
  return mode === "DETERMINISTIC_ONLY"
    ? "Định lượng thuần · 0 LLM"
    : "Phân tích AI đã chứng thực";
}

export const CLAIM_CATEGORY_LABEL_VI: Record<ClaimCategory, string> = {
  NUMERIC_RATIO: "Chỉ số tài chính",
  TT99_RECLASSIFICATION: "Phân loại TT99/2025",
  ML_SHAP_DRIVER: "Nhân tố mô hình",
  DISCLOSURE_EVENT: "Công bố thông tin",
  STRESS_THRESHOLD: "Ngưỡng chịu tải",
  PDF_MANAGEMENT_CLAIM: "Giải trình doanh nghiệp",
};

export const ESCALATION_CATEGORY_LABEL_VI: Record<EscalationCategory, string> = {
  TT99_DISTORTION: "Biến động phân loại TT99",
  PDF_CONTRADICTION: "Chênh lệch giải trình PDF",
  FILING_ANOMALY: "Bất thường hồ sơ BCTC",
  REGULATORY_ESCALATION: "Cảnh báo công bố Sở GDCK",
};

export const ESCALATION_STATUS_META: Record<
  EscalationStatus,
  { readonly labelVi: string; readonly tone: SemanticTone }
> = {
  OPEN: { labelVi: "Chờ tiếp nhận", tone: "high" },
  ACKNOWLEDGED: { labelVi: "Đã tiếp nhận", tone: "mid" },
  CLOSED: { labelVi: "Đã đóng", tone: "low" },
};

const STEP_LABELS_VI: Readonly<Record<string, string>> = {
  pin_and_gather_node: "Thu thập dữ liệu định lượng",
  get_forensic_dossier: "Hồ sơ tài chính & dấu hiệu rủi ro",
  check_tt99_reclassification: "Đối chiếu chuyển đổi chuẩn mực TT99/2025",
  get_ml_shap_and_anomaly: "Phân tích mô hình định lượng & nhóm ngành",
  get_disclosure_timeline: "Tổng hợp lịch sử công bố thông tin",
  run_reverse_stress_probe: "Thăm dò ngưỡng chịu tải ngược",
  get_filing_lineage: "Truy xuất nguồn báo cáo tài chính",
  pdf_forensic_node: "Đọc trích yếu công văn giải trình",
  read_routed_disclosure_pdf: "Đọc trích yếu công văn giải trình",
  investigator_node: "Tổng hợp bản thảo hồ sơ điều tra",
  pre_interrupt_verify_node: "Kiểm chứng định lượng trước thẩm định",
  human_review_interrupt_node: "Tạm dừng chờ chuyên viên thẩm định",
  apply_human_decision_node: "Áp dụng kịch bản thẩm định chuyên viên",
  symbolic_certifier_node: "Chứng thực định lượng & pháp lý",
  persist_ledger_node: "Lưu kết quả điều tra định lượng",
};

export function formatStepLabelVi(nodeName: string, toolName?: string | null): string {
  const byTool = toolName ? STEP_LABELS_VI[toolName.trim()] : undefined;
  return byTool ?? STEP_LABELS_VI[nodeName.trim()] ?? "Bước kiểm chứng định lượng";
}

export function formatClaimValueVi(value: number | null | undefined, unit: ClaimUnit): string | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  switch (unit) {
    case "PCT":
      return formatPercentVi(value, { decimals: 1 });
    case "PP":
      return formatPercentPointsVi(value, 1);
    case "VND":
      return formatVndBillionsVi(value, { withUnit: true, decimals: 1, zeroAsZero: true });
    case "BPS":
      return `${formatIntegerVi(value)} bps`;
    case "RATIO":
      return formatMultipleVi(value, 2);
    case "DAYS":
      return formatDaysVi(value, 0);
    case "COUNT":
      return formatIntegerVi(value);
    default:
      return formatNumberVi(value, 2);
  }
}

export function formatDateTimeVi(iso: string | null | undefined): string {
  if (!iso) return "—";
  const dateLabel = formatDateVi(iso);
  const timeMatch = /T(\d{2}:\d{2})/.exec(iso);
  return timeMatch ? `${timeMatch[1]} · ${dateLabel}` : dateLabel;
}

export function formatForensicErrorVi(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.errorCode === "SNAPSHOT_EXPIRED" || err.status === 410) {
      return "Bản dữ liệu đã ghim không còn hiệu lực. Vui lòng tải lại dữ liệu mới nhất trước khi điều tra.";
    }
    if (err.status === 429 && typeof err.retryAfterSec === "number" && err.retryAfterSec > 0) {
      return `${err.message} Vui lòng thử lại sau ${err.retryAfterSec} giây.`;
    }
    return err.message;
  }
  return sanitizeClientError(err instanceof Error ? err.message : "", 0);
}

export function indexRunsByEventId(
  items: readonly {
    readonly run_id: string;
    readonly trigger_event_id?: string | null;
    readonly trigger_event_ids?: readonly string[];
  }[],
): Map<string, string> {
  const byEvent = new Map<string, string>();
  for (const run of items) {
    if (run.trigger_event_id && !byEvent.has(run.trigger_event_id)) {
      byEvent.set(run.trigger_event_id, run.run_id);
    }
    for (const evId of run.trigger_event_ids ?? []) {
      if (evId && !byEvent.has(evId)) {
        byEvent.set(evId, run.run_id);
      }
    }
  }
  return byEvent;
}
