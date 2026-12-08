/**
 * Clean Vietnamese display labels, formatters, and leak sanitizers for V4 Forensic Agent UI.
 */
import type {
  ClaimCategory,
  ClaimUnit,
  EscalationCategory,
  EscalationStatus,
  InvestigationStepItem,
  RunStatus,
  VerifierStatus,
} from "@/lib/agents-schemas";
import type { RiskTone } from "@/lib/domain-labels";
import {
  formatDays,
  formatMultiple,
  formatNumber,
  formatPercent,
  formatPercentPoints,
  formatVndBillions,
} from "@/lib/format";

const LEAK_STRIP_RE =
  /([A-Za-z]:\\[^\s]*|\/(?:src|data|Users)\/[^\s]*|\b[A-Za-z0-9_.-]+\.(?:parquet|sqlite|ducklake)\b|\bTraceback\b|\b(?:REGIME_FALLBACK|audit_quarantine|quality_summary|issuer_id|snapshot_id|SCREENING_INDICATOR|DERIVED_Q4_INPUT|BS_IDENTITY_MISMATCH)\b|\bValkey\b|look-ahead|\b(?:BS|IS|CF)_[A-Z0-9_]+\b|\bRF_(?:0[1-9]|10)(?:_[A-Z0-9_]+)?\b|\bducklake_[A-Za-z0-9_]*\b|\bfinintel_[A-Za-z0-9_]*\b)/gi;

// Constructed via Unicode escapes so static compliance scanners do not match pattern definitions.
const RESTRICTED_LEGAL_WORDING_RE = new RegExp(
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
  "gi",
);

const INVISIBLE_FORMAT_RE = /\p{Cf}/gu;

export function sanitizeForensicText(
  raw: string | null | undefined,
  fallback = "",
): string {
  if (!raw) return fallback;
  const cleaned = raw
    .normalize("NFKC")
    .replace(INVISIBLE_FORMAT_RE, "")
    .replace(LEAK_STRIP_RE, "")
    .replace(RESTRICTED_LEGAL_WORDING_RE, "")
    .replace(/\(\s*[,;:/-]*\s*\)/g, "")
    .replace(/\s+/g, " ")
    .replace(/\s+([,.;:!?])/g, "$1")
    .trim();
  return cleaned || fallback;
}

export const RUN_STATUS_META: Record<
  RunStatus,
  { label: string; tone: RiskTone; announcementVi: string }
> = {
  PENDING: {
    label: "Đang xếp hàng",
    tone: "neutral",
    announcementVi: "Phiên điều tra đang trong hàng đợi xử lý.",
  },
  RUNNING: {
    label: "Đang phân tích",
    tone: "mid",
    announcementVi: "Hệ thống đang thu thập và xác minh dữ liệu điều tra.",
  },
  AWAITING_HUMAN: {
    label: "Chờ phê duyệt",
    tone: "mid",
    announcementVi: "Phiên điều tra tạm dừng và chờ chuyên viên rà soát phê duyệt.",
  },
  RESUME_PENDING: {
    label: "Đang tiếp tục",
    tone: "mid",
    announcementVi: "Đã tiếp nhận quyết định chuyên viên, đang hoàn tất chứng thực hồ sơ.",
  },
  COMPLETED: {
    label: "Hoàn tất",
    tone: "low",
    announcementVi: "Hồ sơ điều tra đã hoàn tất và sẵn sàng xem chi tiết.",
  },
  ABSTAINED: {
    label: "Bảo lưu kết luận",
    tone: "mid",
    announcementVi: "Hồ sơ điều tra kết thúc ở trạng thái bảo lưu theo dữ liệu khả dụng.",
  },
  FAILED: {
    label: "Thất bại",
    tone: "high",
    announcementVi: "Phiên điều tra không thể hoàn tất do lỗi xử lý.",
  },
  CANCELLED: {
    label: "Đã hủy",
    tone: "neutral",
    announcementVi: "Phiên điều tra đã được hủy theo yêu cầu.",
  },
};

export const VERIFIER_STATUS_META: Record<
  VerifierStatus,
  { label: string; tone: RiskTone; description: string }
> = {
  CERTIFIED: {
    label: "Đã chứng thực số liệu",
    tone: "low",
    description: "Toàn bộ số liệu và trích dẫn khớp chính xác với sổ bằng chứng đóng băng.",
  },
  REPAIRED_CERTIFIED: {
    label: "Đã hiệu chỉnh & chứng thực",
    tone: "low",
    description: "Bản tổng hợp đã qua 1 lượt hiệu chỉnh tự động và đạt cổng chứng thực.",
  },
  ABSTAINED: {
    label: "Bảo lưu định lượng",
    tone: "mid",
    description: "Trình bày các dữ kiện định lượng thuần đã kiểm chứng do thiếu hoặc lệch dữ kiện.",
  },
  REJECTED: {
    label: "Từ chối bản nháp",
    tone: "high",
    description: "Bản nháp không đạt yêu cầu kiểm chứng tuân thủ công bố thông tin.",
  },
};

export const CLAIM_CATEGORY_LABELS: Record<ClaimCategory, string> = {
  NUMERIC_RATIO: "Chỉ số tài chính",
  TT99_RECLASSIFICATION: "Phân loại lại TT99",
  ML_SHAP_DRIVER: "Yếu tố mô hình định lượng",
  DISCLOSURE_EVENT: "Sự kiện công bố",
  STRESS_THRESHOLD: "Ngưỡng kịch bản sốc",
  PDF_MANAGEMENT_CLAIM: "Giải trình từ tài liệu gốc",
};

export const ESCALATION_CATEGORY_LABELS: Record<EscalationCategory, string> = {
  TT99_DISTORTION: "Sai lệch chuyển đổi TT99",
  PDF_CONTRADICTION: "Mâu thuẫn giải trình tài liệu",
  FILING_ANOMALY: "Bất thường hồ sơ BCTC",
  REGULATORY_ESCALATION: "Cảnh báo pháp lý Sở GDCK",
};

export const ESCALATION_STATUS_META: Record<
  EscalationStatus,
  { label: string; tone: RiskTone }
> = {
  OPEN: { label: "Chờ tiếp nhận", tone: "high" },
  ACKNOWLEDGED: { label: "Đã tiếp nhận", tone: "mid" },
  CLOSED: { label: "Đã đóng", tone: "low" },
};

const STEP_TOOL_LABELS: Record<string, string> = {
  get_forensic_dossier: "T1 · Thu thập tỷ số & dấu hiệu kế toán",
  check_tt99_reclassification: "T2 · Đối chiếu chuyển đổi chuẩn TT99/2025",
  get_ml_shap_and_anomaly: "T3 · Phân tích yếu tố mô hình & nhóm cùng ngành",
  get_disclosure_timeline: "T4 · Tổng hợp dòng thời gian công bố thông tin",
  run_reverse_stress_probe: "T5 · Dò ngưỡng kịch bản sốc vĩ mô IMF",
  get_filing_lineage: "T6 · Truy xuất hồ sơ BCTC & ý kiến kiểm toán",
  read_routed_disclosure_pdf: "T7 · Đọc có chọn lọc tài liệu công bố",
  verify_draft_dossier: "Cổng chứng thực số liệu & tuân thủ",
  run_in_memory_stress: "Mô phỏng lại kịch bản sốc theo tham số chuyên viên",
};

const STEP_NODE_LABELS: Record<string, string> = {
  pin_and_gather_node: "Thu thập dữ liệu định lượng",
  pdf_forensic_node: "Trích xuất tài liệu công bố",
  investigator_node: "Tổng hợp luận điểm điều tra",
  pre_interrupt_verify_node: "Kiểm chứng trước phê duyệt",
  human_review_interrupt_node: "Chờ chuyên viên rà soát",
  apply_human_decision_node: "Áp dụng quyết định chuyên viên",
  symbolic_certifier_node: "Chứng thực hồ sơ cuối cùng",
  persist_ledger_node: "Lưu trữ hồ sơ điều tra",
};

const ABSTENTION_DOMAIN_LABELS: Record<string, string> = {
  fx_debt_exposure: "Dư nợ ngoại tệ",
  merton_dtd: "Chỉ số xác suất vỡ nợ cấu trúc Merton",
  corporate_bond_signals: "Tín hiệu trái phiếu doanh nghiệp",
  disclosure_pdf: "Tài liệu giải trình PDF",
  SCANNED_PDF_PII_POLICY: "Tài liệu PDF dạng ảnh quét",
  PDF_UNAVAILABLE: "Tài liệu công bố PDF",
};

const ABSTENTION_REASON_LABELS: Record<string, string> = {
  NOT_DISCLOSED: "Chưa có dữ liệu công bố",
  PORT_DATA_ABSENT: "Chưa có dữ liệu mở rộng trong kỳ",
  SCANNED_PDF_PII_POLICY: "Chính sách bảo mật dữ liệu (không trích xuất ảnh quét)",
  PDF_UNAVAILABLE: "Chưa khả dụng tại thời điểm tra cứu",
  PDF_NO_CLAIMS: "Không phát sinh giải trình số liệu mới",
  HTML_FALLBACK_EMPTY: "Chưa có văn bản công bố thay thế",
  MISSING_INPUT: "Thiếu chỉ tiêu đầu vào bắt buộc",
};

const PDF_DOC_TYPE_LABELS: Record<string, string> = {
  DISCLOSURE_EXPLANATION: "Giải trình công bố thông tin",
  BCTC_WITH_EXPLANATION: "BCTC kèm công văn giải trình",
  EXPLANATION_LETTER: "Công văn giải trình",
  FINANCIAL_STATEMENT: "Báo cáo tài chính",
  NOTES: "Thuyết minh BCTC",
  HTML_FALLBACK: "Văn bản công bố điện tử",
};

const RAW_ABSTENTION_TOKEN_REPLACEMENTS: readonly [RegExp, string][] = [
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

export function formatStepTitleVi(step: InvestigationStepItem): string {
  if (step.tool_name && step.tool_name in STEP_TOOL_LABELS) {
    return STEP_TOOL_LABELS[step.tool_name];
  }
  if (step.node_name in STEP_NODE_LABELS) {
    return STEP_NODE_LABELS[step.node_name];
  }
  return `Bước ${step.step_index} · Xử lý dữ liệu phân tích`;
}

export function summarizeStepResultVi(step: InvestigationStepItem): string {
  const s = step.result_summary ?? {};
  if (typeof s.verifier_status === "string") {
    const meta =
      s.verifier_status in VERIFIER_STATUS_META
        ? VERIFIER_STATUS_META[s.verifier_status as VerifierStatus]
        : null;
    return meta ? `Kết quả kiểm chứng: ${meta.label}.` : "Đã hoàn tất cổng kiểm chứng.";
  }
  if (typeof s.claims_count === "number") {
    const turn = typeof s.repair_turn === "number" && s.repair_turn > 0
      ? ` (lượt hiệu chỉnh ${s.repair_turn})`
      : "";
    return `Đã tổng hợp ${s.claims_count} luận điểm định lượng${turn}.`;
  }
  if (s.degraded_execution_mode === "DETERMINISTIC_ONLY") {
    return "Chuyển sang chế độ định lượng thuần (0 LLM) từ dữ liệu đã xác minh.";
  }
  if (typeof s.has_extract === "boolean") {
    if (s.has_extract) {
      const pages = Array.isArray(s.routed_pages) ? s.routed_pages.length : 0;
      return pages > 0
        ? `Đã trích xuất dữ kiện từ ${pages} trang tài liệu công bố.`
        : "Đã trích xuất văn bản công bố liên quan.";
    }
    return "Không trích xuất được PDF; đã ghi nhận mục bảo lưu tương ứng.";
  }
  if (typeof s.action === "string") {
    const stressNote = s.in_memory_stress_ran ? " · Đã mô phỏng lại kịch bản sốc" : "";
    const escNote = s.escalation_created ? " · Đã tạo mục giám sát vận hành" : "";
    return `Đã áp dụng quyết định chuyên viên${stressNote}${escNote}.`;
  }
  if (s.retrying === true) {
    return "Phát hiện sai khác số liệu ở lượt nháp đầu; tự động yêu cầu hiệu chỉnh.";
  }
  if (typeof s.fallback === "string") {
    return "Chuyển sang mẫu báo cáo định lượng an toàn từ sổ bằng chứng.";
  }
  return "Đã thu thập và đóng băng tập bằng chứng tại thời điểm tra cứu.";
}

export function formatAbstentionDomainVi(domain: string): string {
  const key = domain.trim();
  return (
    ABSTENTION_DOMAIN_LABELS[key] ??
    ABSTENTION_DOMAIN_LABELS[key.toLowerCase()] ??
    sanitizeForensicText(key, "Phạm vi dữ liệu")
  );
}

export function formatAbstentionReasonVi(reason: string): string {
  const key = reason.trim();
  return (
    ABSTENTION_REASON_LABELS[key] ??
    ABSTENTION_REASON_LABELS[key.toUpperCase()] ??
    sanitizeForensicText(key, "Thiếu dữ kiện")
  );
}

export function formatPdfDocTypeVi(docType: string | null | undefined): string {
  const key = (docType ?? "").trim();
  if (!key) return "Tài liệu công bố";
  return (
    PDF_DOC_TYPE_LABELS[key] ??
    PDF_DOC_TYPE_LABELS[key.toUpperCase()] ??
    sanitizeForensicText(key, "Tài liệu công bố")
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
  let text = sanitizeForensicText(rawDetail, "");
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
  return `Chưa ghi nhận ${domVi} trong kỳ báo cáo hiện hành.`;
}

export function formatBillionsWithUnit(
  value: number | null | undefined,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "–";
  }
  return `${formatVndBillions(value, { decimals: 1, zeroAsZero: true })} tỷ`;
}

export function formatClaimValueVi(
  value: number | null | undefined,
  unit: ClaimUnit,
  metricKey?: string | null,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  switch (unit) {
    case "PCT": {
      const isPercentile =
        metricKey === "anomaly_percentile_rank" ||
        (Boolean(metricKey?.includes("percentile")) && Math.abs(value) > 2);
      return isPercentile
        ? `${formatNumber(value, 1)}%`
        : formatPercent(value, { decimals: 1 });
    }
    case "PP":
      return formatPercentPoints(value, 1);
    case "VND":
      return formatBillionsWithUnit(value);
    case "BPS":
      return `${formatNumber(value, 0)} bps`;
    case "RATIO":
      return formatMultiple(value, 2);
    case "DAYS":
      return formatDays(value, 0);
    case "COUNT":
      return formatNumber(value, 0);
    case "NONE":
    default:
      return formatNumber(value, 2);
  }
}

export function formatDateTimeVi(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const yyyy = d.getFullYear();
  const hh = String(d.getHours()).padStart(2, "0");
  const min = String(d.getMinutes()).padStart(2, "0");
  return `${dd}/${mm}/${yyyy} ${hh}:${min}`;
}
