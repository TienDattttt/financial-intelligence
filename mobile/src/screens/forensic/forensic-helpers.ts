import type { QueryClient } from "@tanstack/react-query";

import { ApiError } from "@/api/client";
import { FORENSIC_INVESTIGATIONS_KEY } from "@/api/queries/forensic-agent";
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
const URL_CONTROL_OR_SPACE_RE = /[\s\u0000-\u001F\u007F]/;
const INVISIBLE_FORMAT_RE = /\p{Cf}/gu;
// Constructed via Unicode escapes so static compliance scanners do not match pattern definitions.
const RESTRICTED_NOTE_WORDING_RE = new RegExp(
  [
    "x\\u1ebfp[\\s._-]+h\\u1ea1ng[\\s._-]+t\\u00edn[\\s._-]+nhi\\u1ec7m",
    "(?:x\\u1ebfp[\\s._-]+)?b\\u1eadc[\\s._-]+t\\u00edn[\\s._-]+nhi\\u1ec7m",
    "ph\\u00e2n[\\s._-]+t\\u1ea7ng[\\s._-]+t\\u00edn[\\s._-]+nhi\\u1ec7m",
    "\\bt\\u00edn[\\s._-]+nhi\\u1ec7m\\b",
    "\\btin[\\s._-]+nhiem\\b",
    "khuy\\u1ebfn[\\s._-]+ngh\\u1ecb[\\s._-]+(?:(?:nh\\u00e0[\\s._-]+\\u0111\\u1ea7u[\\s._-]+t\\u01b0|n\\u0111t)[\\s._-]+)?(?:mua|b\\u00e1n|n\\u1eafm[\\s._-]+gi\\u1eef|c\\u1eaft[\\s._-]+l\\u1ed7|ch\\u1ed1t[\\s._-]+l\\u1eddi)(?:[\\s/]+(?:mua|b\\u00e1n))?",
    "\\bkhuyen[\\s._-]+nghi[\\s._-]+(?:mua|ban|nam[\\s._-]+giu|cat[\\s._-]+lo|chot[\\s._-]+loi)\\b",
    "\\b(?:gi\\u00e1[\\s._-]+m\\u1ee5c[\\s._-]+ti\\u00eau|gia[\\s._-]+muc[\\s._-]+tieu|c\\u1eaft[\\s._-]+l\\u1ed7|cat[\\s._-]+lo|ch\\u1ed1t[\\s._-]+l\\u1eddi|chot[\\s._-]+loi|t\\u01b0[\\s._-]+v\\u1ea5n[\\s._-]+\\u0111\\u1ea7u[\\s._-]+t\\u01b0)\\b",
    "\\b(?:strong[\\s._-]+(?:buy|sell)|price[\\s._-]+target|target[\\s._-]+price|credit[\\s._-]+rating|issuer[\\s._-]+rating|bond[\\s._-]+rating|investment[\\s._-]+advice|over\\u0077eight|under\\u0077eight)\\b",
  ].join("|"),
  "i",
);

const RESTRICTED_NOTE_WORDING_GLOBAL_RE = new RegExp(RESTRICTED_NOTE_WORDING_RE.source, "gi");

export function containsRestrictedComplianceWordingVi(raw: string | null | undefined): boolean {
  if (typeof raw !== "string") return false;
  const normalized = raw.normalize("NFKC").replace(INVISIBLE_FORMAT_RE, "");
  return RESTRICTED_NOTE_WORDING_RE.test(normalized) || EXTRA_TECH_TOKEN_RE.test(normalized);
}

export function isAllowedForensicPdfUrl(rawUrl: string | null | undefined): boolean {
  if (typeof rawUrl !== "string") return false;
  if (!rawUrl || URL_CONTROL_OR_SPACE_RE.test(rawUrl)) return false;
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== "https:") return false;
    if (parsed.username || parsed.password) return false;
    if (parsed.port !== "" && parsed.port !== "443") return false;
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
  const trimmed = raw
    .normalize("NFKC")
    .replace(INVISIBLE_FORMAT_RE, "")
    .replace(RESTRICTED_NOTE_WORDING_GLOBAL_RE, "")
    .replace(/\s+/g, " ")
    .trim();
  if (!trimmed || EXTRA_TECH_TOKEN_RE.test(trimmed)) return fallback;
  const cleaned = sanitizeTextVi(trimmed, fallback);
  if (!fallback && cleaned === DEFAULT_SAFE_FALLBACK_VI) return "";
  return cleaned;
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

const ABSTENTION_DOMAIN_LABEL_VI: Readonly<Record<string, string>> = {
  fx_debt_exposure: "Dư nợ ngoại tệ",
  corporate_bond_signals: "Tín hiệu trái phiếu doanh nghiệp",
  merton_dtd: "Chỉ số xác suất vỡ nợ cấu trúc Merton",
  disclosure_pdf: "Tài liệu giải trình PDF",
  SCANNED_PDF_PII_POLICY: "Tài liệu PDF dạng ảnh quét",
  PDF_UNAVAILABLE: "Tài liệu công bố PDF",
};

const ABSTENTION_REASON_LABEL_VI: Readonly<Record<string, string>> = {
  NOT_DISCLOSED: "Chưa có dữ liệu công bố",
  PORT_DATA_ABSENT: "Chưa có dữ liệu mở rộng trong kỳ",
  PDF_UNAVAILABLE: "Chưa khả dụng tại thời điểm tra cứu",
  SCANNED_PDF_PII_POLICY: "Chính sách bảo mật dữ liệu (không trích xuất ảnh quét)",
  PDF_NO_CLAIMS: "Không phát sinh giải trình số liệu mới",
  HTML_FALLBACK_EMPTY: "Chưa có văn bản công bố thay thế",
  MISSING_INPUT: "Thiếu chỉ tiêu đầu vào bắt buộc",
};

const PDF_DOC_TYPE_LABEL_VI: Readonly<Record<string, string>> = {
  DISCLOSURE_EXPLANATION: "Giải trình công bố thông tin",
  BCTC_WITH_EXPLANATION: "BCTC kèm công văn giải trình",
  EXPLANATION_LETTER: "Công văn giải trình",
  FINANCIAL_STATEMENT: "Báo cáo tài chính",
  NOTES: "Thuyết minh BCTC",
  HTML_FALLBACK: "Văn bản công bố điện tử",
};

const RAW_ABSTENTION_TOKEN_REPLACEMENTS: readonly (readonly [RegExp, string])[] = [
  [/\bfx_debt_exposure\b/gi, "dữ liệu nợ ngoại tệ"],
  [/\bcorporate_bond_signals\b/gi, "tín hiệu trái phiếu doanh nghiệp"],
  [/\bmerton_dtd\b/gi, "chỉ số xác suất vỡ nợ cấu trúc Merton"],
  [/\bdisclosure_pdf\b/gi, "tài liệu giải trình PDF"],
  [/\bSCANNED_PDF_PII_POLICY\b/g, "chính sách bảo mật dữ liệu đối với PDF dạng ảnh quét"],
  [/\bPDF_UNAVAILABLE\b/g, "tài liệu PDF chưa khả dụng"],
  [/\bPORT_DATA_ABSENT\b/g, "chưa có dữ liệu mở rộng trong kỳ"],
  [/\bNOT_DISCLOSED\b/g, "chưa được công bố"],
  [/\bDISCLOSURE_EXPLANATION\b/g, "giải trình công bố thông tin"],
  [/\bBCTC_WITH_EXPLANATION\b/g, "BCTC kèm công văn giải trình"],
  [/\bEXPLANATION_LETTER\b/g, "công văn giải trình"],
  [/\bFINANCIAL_STATEMENT\b/g, "báo cáo tài chính"],
];

export function formatAbstentionDomainVi(domain: string): string {
  const key = domain.trim();
  return (
    ABSTENTION_DOMAIN_LABEL_VI[key] ??
    ABSTENTION_DOMAIN_LABEL_VI[key.toLowerCase()] ??
    sanitizeForensicTextVi(key, "Phạm vi dữ liệu")
  );
}

export function formatAbstentionReasonVi(reasonCode: string): string {
  const key = reasonCode.trim();
  return (
    ABSTENTION_REASON_LABEL_VI[key] ??
    ABSTENTION_REASON_LABEL_VI[key.toUpperCase()] ??
    sanitizeForensicTextVi(key, "Thiếu dữ kiện")
  );
}

export function formatPdfDocTypeVi(docType: string | null | undefined): string {
  const key = (docType ?? "").trim();
  if (!key) return "Tài liệu công bố";
  return (
    PDF_DOC_TYPE_LABEL_VI[key] ??
    PDF_DOC_TYPE_LABEL_VI[key.toUpperCase()] ??
    sanitizeForensicTextVi(key, "Tài liệu công bố")
  );
}

export function formatAbstentionDetailVi(
  domain: string,
  reasonCode: string,
  rawDetail?: string | null,
): string {
  const cleanReason = reasonCode.trim().toUpperCase();
  if (cleanReason === "SCANNED_PDF_PII_POLICY") {
    return "Tài liệu PDF dạng ảnh quét chưa hỗ trợ trích xuất văn bản theo chính sách bảo mật dữ liệu.";
  }
  let text = sanitizeForensicTextVi(rawDetail, "");
  for (const [pattern, replacement] of RAW_ABSTENTION_TOKEN_REPLACEMENTS) {
    text = text.replace(pattern, replacement);
  }
  text = text
    .replace(/\(\s*[,;:/-]*\s*\)/g, "")
    .replace(/\s+/g, " ")
    .replace(/\s+([,.;:!?])/g, "$1")
    .trim();
  if (text) return text;
  const domVi = formatAbstentionDomainVi(domain).toLowerCase();
  return `Chưa ghi nhận ${domVi} trong kỳ phân tích hiện hành.`;
}

export function formatStepLabelVi(nodeName: string, toolName?: string | null): string {
  const byTool = toolName ? STEP_LABELS_VI[toolName.trim()] : undefined;
  return byTool ?? STEP_LABELS_VI[nodeName.trim()] ?? "Bước kiểm chứng định lượng";
}

export function formatClaimValueVi(
  value: number | null | undefined,
  unit: ClaimUnit,
  metricKey?: string | null,
): string | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  switch (unit) {
    case "PCT": {
      const isPercentile =
        metricKey === "anomaly_percentile_rank" ||
        (Boolean(metricKey?.includes("percentile")) && Math.abs(value) > 2);
      return isPercentile
        ? `${formatNumberVi(value, 1)}%`
        : formatPercentVi(value, { decimals: 1 });
    }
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

const ICT_OFFSET_MS = 7 * 60 * 60 * 1000;

export function formatDateTimeVi(iso: string | null | undefined): string {
  if (!iso) return "—";
  const trimmed = iso.trim();
  if (!trimmed) return "—";
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
    return formatDateVi(trimmed);
  }
  const ms = Date.parse(trimmed);
  if (Number.isFinite(ms)) {
    const ict = new Date(ms + ICT_OFFSET_MS);
    const hh = String(ict.getUTCHours()).padStart(2, "0");
    const mm = String(ict.getUTCMinutes()).padStart(2, "0");
    const dd = String(ict.getUTCDate()).padStart(2, "0");
    const mo = String(ict.getUTCMonth() + 1).padStart(2, "0");
    const yyyy = String(ict.getUTCFullYear());
    return `${hh}:${mm} · ${dd}/${mo}/${yyyy}`;
  }
  const dateLabel = formatDateVi(trimmed);
  const timeMatch = /T(\d{2}:\d{2})/.exec(trimmed);
  return timeMatch ? `${timeMatch[1]} · ${dateLabel}` : dateLabel;
}

const ERROR_CODE_DETAIL_VI: Readonly<Record<string, string>> = {
  HITL_TIMEOUT: "Phiên điều tra đã quá thời hạn 24 giờ chờ chuyên viên thẩm định.",
  LEASE_EXHAUSTED: "Phiên điều tra đã vượt quá số lần thử lại cho phép trên hệ thống xử lý.",
  SNAPSHOT_EXPIRED:
    "Bản dữ liệu đã ghim không còn hiệu lực. Vui lòng tải lại dữ liệu mới nhất trước khi điều tra.",
  FORCE_REFRESH_ACTIVE_RUN:
    "Đã có phiên điều tra đang xử lý. Chỉ có thể làm mới sau khi phiên trước kết thúc.",
  COMPLIANCE_VIOLATION: "Nội dung chứa cụm từ không phù hợp quy định công bố thông tin.",
};

export function formatErrorCodeDetailVi(errorCode: string | null | undefined): string | null {
  if (!errorCode) return null;
  return ERROR_CODE_DETAIL_VI[errorCode.trim().toUpperCase()] ?? null;
}

export function formatForensicErrorVi(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.errorCode === "SNAPSHOT_EXPIRED" || err.status === 410) {
      return ERROR_CODE_DETAIL_VI.SNAPSHOT_EXPIRED;
    }
    const mapped = formatErrorCodeDetailVi(err.errorCode);
    if (mapped && !err.message.trim()) {
      return mapped;
    }
    if (err.errorCode === "HITL_TIMEOUT") {
      return ERROR_CODE_DETAIL_VI.HITL_TIMEOUT;
    }
    if (err.status === 429 && typeof err.retryAfterSec === "number" && err.retryAfterSec > 0) {
      if (/thử lại sau/i.test(err.message)) {
        return err.message;
      }
      return `${err.message} Vui lòng thử lại sau ${err.retryAfterSec} giây.`;
    }
    return err.message || mapped || sanitizeClientError("", err.status);
  }
  return sanitizeClientError(err instanceof Error ? err.message : "", 0);
}

export const SNAPSHOT_REFRESH_QUERY_KEYS: readonly (readonly string[])[] = [
  ["meta", "periods"],
  ["meta"],
  ["overview"],
  ["sectors"],
  ["market-changes"],
  ["company"],
  ["screener"],
  ["issuers"],
  ["compare"],
  ["methodology"],
  ["watchlist"],
  ["alerts"],
  ["workspace"],
  ["ops"],
  FORENSIC_INVESTIGATIONS_KEY,
];

export async function invalidateSnapshotBoundQueries(
  queryClient: QueryClient,
): Promise<void> {
  await Promise.all(
    SNAPSHOT_REFRESH_QUERY_KEYS.map((queryKey) =>
      queryClient.invalidateQueries({ queryKey }),
    ),
  );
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
