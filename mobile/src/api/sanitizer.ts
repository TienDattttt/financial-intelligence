import {
  DEFAULT_SAFE_FALLBACK_VI,
  INTERNAL_CODE_CS_RE,
  INTERNAL_LEAK_RE,
  sanitizeTextVi,
} from "@/compliance/legal";

export { INTERNAL_CODE_CS_RE, INTERNAL_LEAK_RE };

const STATUS_FALLBACKS_VI: Readonly<Record<number, string>> = {
  0: "Không thể kết nối tới máy chủ. Vui lòng kiểm tra kết nối mạng.",
  401: "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại.",
  403: "Bạn không có quyền truy cập tài nguyên hoặc thực hiện thao tác này.",
  404: "Không tìm thấy dữ liệu cho yêu cầu này trong kỳ hiện hành.",
  410: "Bản phát hành dữ liệu đã được cập nhật. Vui lòng tải lại dữ liệu.",
  422: "Tham số truy vấn không hợp lệ.",
  429: "Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau.",
  503: "Dịch vụ tra cứu hiện tạm thời chưa sẵn sàng, vui lòng thử lại sau giây lát.",
};

const DEFAULT_API_ERROR_VI = "Không thể tải dữ liệu từ máy chủ phân tích.";

function statusFallbackVi(status: number): string {
  return STATUS_FALLBACKS_VI[status] ?? DEFAULT_API_ERROR_VI;
}

/**
 * Sanitizes backend or transport error messages for display in mobile UI,
 * reusing canonical leak regexes and VN compliance rules from `compliance/legal.ts`.
 * Never exposes stack traces, internal paths, schema identifiers, or retired Web RAG copy.
 */
export function sanitizeClientError(
  raw: string | null | undefined,
  status: number,
): string {
  const cleaned = typeof raw === "string" ? raw.replace(/\s+/g, " ").trim() : "";
  const fallback = statusFallbackVi(status);

  if (/missing required stress-test intermediate columns/i.test(cleaned)) {
    return "Bản phát hành dữ liệu hiện tại là phiên bản cũ chưa bao gồm các cột trung gian phục vụ mô phỏng kịch bản sốc (cần bản phát hành V2).";
  }

  if (status === 404 || /\bnot found\b/i.test(cleaned)) {
    return STATUS_FALLBACKS_VI[404];
  }

  if (!cleaned || INTERNAL_LEAK_RE.test(cleaned) || INTERNAL_CODE_CS_RE.test(cleaned)) {
    return fallback;
  }

  const compliant = sanitizeTextVi(cleaned, fallback);
  if (!compliant || compliant === DEFAULT_SAFE_FALLBACK_VI) {
    return fallback;
  }

  return compliant.slice(0, 200);
}
