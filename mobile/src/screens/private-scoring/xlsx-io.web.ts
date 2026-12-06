import { apiRequestBinary } from "@/api/client";
import {
  buildPrivateCreditTemplatePath,
  type PrivateTaxonomyOption,
} from "@/api/queries/private-b2b-ops";
import {
  XLSX_MIME_TYPE,
  resolveTemplateFilename,
  validateXlsxSelection,
  type PickXlsxOutcome,
  type PickedXlsxFile,
  type TemplateDownloadOutcome,
} from "./xlsx-io-shared";

export * from "./xlsx-io-shared";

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

export async function downloadPrivateCreditTemplate(
  taxonomy: PrivateTaxonomyOption,
): Promise<TemplateDownloadOutcome> {
  const binaryRes = await apiRequestBinary(
    buildPrivateCreditTemplatePath(taxonomy),
    { headers: { Accept: XLSX_MIME_TYPE } },
    { skipSnapshotPin: true },
  );

  const filename = resolveTemplateFilename(taxonomy, binaryRes.filename);
  if (typeof Blob !== "undefined") {
    const blob = new Blob([binaryRes.data], { type: XLSX_MIME_TYPE });
    triggerWebBlobDownload(blob, filename);
  }
  return { status: "downloaded", filename };
}

export async function pickPrivateCreditXlsxFile(): Promise<PickXlsxOutcome> {
  if (typeof document === "undefined" || !document.body) {
    return {
      status: "invalid",
      errorVi: "Trình duyệt hiện tại không hỗ trợ chọn tệp cục bộ.",
    };
  }

  return new Promise<PickXlsxOutcome>((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = `.xlsx,${XLSX_MIME_TYPE}`;
    input.style.display = "none";

    let settled = false;
    const cleanup = () => {
      input.remove();
    };

    input.onchange = () => {
      if (settled) return;
      settled = true;
      const webFile = input.files?.[0];
      cleanup();
      if (!webFile) {
        resolve({ status: "canceled" });
        return;
      }

      const candidate: PickedXlsxFile = {
        name: webFile.name,
        mimeType: webFile.type || null,
        size: webFile.size,
        webFile,
      };
      const check = validateXlsxSelection(candidate);
      if (!check.ok) {
        resolve({ status: "invalid", errorVi: check.errorVi });
        return;
      }
      resolve({ status: "picked", file: candidate });
    };

    input.oncancel = () => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve({ status: "canceled" });
    };

    document.body.appendChild(input);
    input.click();
  });
}
