import { apiRequestBinary } from "@/api/client";
import {
  DEFAULT_MAX_IMPORT_JSON_BYTES,
  sanitizeExportFilename,
  utf8ByteLength,
  type DownloadBinaryExportOptions,
  type ExportFileOutcome,
  type ExportTextFileOptions,
  type PickJsonTextOptions,
  type PickJsonTextOutcome,
} from "./export-file-io-shared";

export * from "./export-file-io-shared";

function triggerWebBlobDownload(blob: Blob, filename: string): void {
  if (typeof document === "undefined" || typeof URL === "undefined") {
    return;
  }
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => {
    URL.revokeObjectURL(objectUrl);
  }, 1_000);
}

export async function downloadBinaryExportFile({
  apiPath,
  acceptMimeType,
  fallbackFilename,
}: DownloadBinaryExportOptions): Promise<ExportFileOutcome> {
  const binaryRes = await apiRequestBinary(apiPath, {
    headers: { Accept: acceptMimeType },
  });
  const filename = sanitizeExportFilename(binaryRes.filename, fallbackFilename);
  if (typeof Blob !== "undefined") {
    const blob = new Blob([binaryRes.data], { type: acceptMimeType });
    triggerWebBlobDownload(blob, filename);
  }
  return { status: "downloaded", filename };
}

export async function exportTextFile({
  content,
  filename: rawFilename,
  mimeType,
}: ExportTextFileOptions): Promise<ExportFileOutcome> {
  const filename = sanitizeExportFilename(rawFilename, "finintel-export.txt");
  if (typeof Blob !== "undefined") {
    const blob = new Blob([content], { type: mimeType });
    triggerWebBlobDownload(blob, filename);
  }
  return { status: "downloaded", filename };
}

export async function pickJsonTextFile(
  opts?: PickJsonTextOptions,
): Promise<PickJsonTextOutcome> {
  const maxBytes = opts?.maxBytes ?? DEFAULT_MAX_IMPORT_JSON_BYTES;
  const maxKb = Math.round(maxBytes / 1024);

  if (typeof document === "undefined" || !document.body) {
    return { status: "canceled" };
  }

  return new Promise<PickJsonTextOutcome>((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".json,application/json,text/json";
    input.style.display = "none";

    let settled = false;
    const finish = (outcome: PickJsonTextOutcome) => {
      if (settled) return;
      settled = true;
      input.remove();
      resolve(outcome);
    };

    input.onchange = () => {
      const file = input.files?.[0];
      if (!file) {
        finish({ status: "canceled" });
        return;
      }
      if (file.size > maxBytes) {
        finish({
          status: "error",
          errorVi: `Tệp JSON vượt quá giới hạn ${maxKb} KB. Vui lòng chọn tệp danh sách hợp lệ.`,
        });
        return;
      }
      void file
        .text()
        .then((text) => {
          if (utf8ByteLength(text) > maxBytes) {
            finish({
              status: "error",
              errorVi: `Tệp JSON vượt quá giới hạn ${maxKb} KB. Vui lòng chọn tệp danh sách hợp lệ.`,
            });
            return;
          }
          finish({
            status: "picked",
            text,
            filename: file.name || "finintel-watchlist.json",
          });
        })
        .catch(() => {
          finish({
            status: "error",
            errorVi: "Không thể đọc nội dung tệp JSON đã chọn.",
          });
        });
    };

    input.oncancel = () => {
      finish({ status: "canceled" });
    };

    document.body.appendChild(input);
    input.click();
  });
}
