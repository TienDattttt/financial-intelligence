import type { PrivateTaxonomyOption } from "@/api/queries/private-b2b-ops";
import {
  XLSX_MIME_TYPE,
  arrayBufferToBase64,
} from "@/screens/company/tear-sheet-export-shared";

export { XLSX_MIME_TYPE, arrayBufferToBase64 };

export const XLSX_UTI = "org.openxmlformats.spreadsheetml.sheet";
export const MAX_XLSX_UPLOAD_BYTES = 15 * 1024 * 1024;

export interface PickedXlsxFile {
  readonly name: string;
  readonly mimeType?: string | null;
  readonly size?: number | null;
  readonly uri?: string;
  readonly webFile?: File;
}

export type PickXlsxOutcome =
  | { readonly status: "picked"; readonly file: PickedXlsxFile }
  | { readonly status: "invalid"; readonly errorVi: string }
  | { readonly status: "canceled" };

export interface TemplateDownloadOutcome {
  readonly status: "shared" | "saved" | "downloaded";
  readonly filename: string;
  readonly uri?: string;
}

export interface PrivateParseFormMetadata {
  readonly companyName: string;
  readonly taxCode?: string;
  readonly icbCodeLevel2?: string;
  readonly statementScope: "CONSOLIDATED" | "SEPARATE";
  readonly taxonomyVersion: PrivateTaxonomyOption | "AUTO";
  readonly unitMultiplier: "1" | "1000000" | "1000000000";
  readonly periodType: "ANNUAL" | "QUARTER";
}

const DISALLOWED_MIME_RE = /^(text\/csv|application\/csv|application\/vnd\.ms-excel|text\/plain|application\/pdf)$/i;

/**
 * Strictly validates that the user selected a real `.xlsx` workbook and rejects `.csv` or other formats.
 */
export function validateXlsxSelection(
  file: PickedXlsxFile | null | undefined,
): { readonly ok: true } | { readonly ok: false; readonly errorVi: string } {
  if (!file) {
    return {
      ok: false,
      errorVi: "Vui lòng chọn tệp bảng tính Excel (.xlsx) trước khi tải lên.",
    };
  }

  const normalizedName = file.name.trim().toLowerCase();
  const normalizedMime = file.mimeType?.trim().toLowerCase() ?? "";

  if (!normalizedName.endsWith(".xlsx") || DISALLOWED_MIME_RE.test(normalizedMime)) {
    return {
      ok: false,
      errorVi:
        "Chỉ hỗ trợ tệp bảng tính Excel (.xlsx). Vui lòng tải biểu mẫu .xlsx chuẩn và không sử dụng tệp .csv hoặc định dạng khác.",
    };
  }

  if (typeof file.size === "number") {
    if (file.size <= 0) {
      return {
        ok: false,
        errorVi: "Tệp bảng tính (.xlsx) đang trống, vui lòng kiểm tra lại.",
      };
    }
    if (file.size > MAX_XLSX_UPLOAD_BYTES) {
      return {
        ok: false,
        errorVi: "Dung lượng tệp .xlsx vượt quá giới hạn tối đa 15 MB.",
      };
    }
  }

  return { ok: true };
}

export function resolveTemplateFilename(
  taxonomy: PrivateTaxonomyOption,
  serverFilename: string | null | undefined,
): string {
  const safeServer =
    typeof serverFilename === "string"
      ? serverFilename.replace(/[^A-Za-z0-9._-]/g, "_").trim()
      : "";
  if (safeServer && safeServer.toLowerCase().endsWith(".xlsx")) {
    return safeServer;
  }
  return `finintel_vas_template_${taxonomy}.xlsx`;
}

export function buildPrivateCreditFormData(
  file: PickedXlsxFile,
  meta: PrivateParseFormMetadata,
): FormData {
  const formData = new FormData();
  if (file.webFile) {
    formData.append("file", file.webFile, file.name);
  } else if (file.uri) {
    formData.append("file", {
      uri: file.uri,
      name: file.name,
      type: XLSX_MIME_TYPE,
    } as unknown as Blob);
  }

  formData.append("company_name", meta.companyName.trim());
  if (meta.taxCode?.trim()) {
    formData.append("tax_code", meta.taxCode.trim());
  }
  if (meta.icbCodeLevel2?.trim()) {
    formData.append("icb_code_level2", meta.icbCodeLevel2.trim());
  }
  formData.append("statement_scope", meta.statementScope);
  formData.append("taxonomy_version", meta.taxonomyVersion);
  formData.append("unit_multiplier", meta.unitMultiplier);
  formData.append("period_type", meta.periodType);
  return formData;
}
