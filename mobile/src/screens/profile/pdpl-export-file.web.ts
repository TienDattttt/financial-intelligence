export const PDPL_EXPORT_FILENAME = "finintel-personal-data-export.json";

export type PdplExportOutcome =
  | { readonly status: "shared"; readonly filename: string; readonly uri: string }
  | { readonly status: "saved"; readonly filename: string; readonly uri: string }
  | { readonly status: "downloaded"; readonly filename: string };

export async function exportPdplJsonFile(
  payload: unknown,
): Promise<PdplExportOutcome> {
  if (
    typeof document === "undefined" ||
    typeof URL === "undefined" ||
    typeof Blob === "undefined"
  ) {
    throw new Error("Trình duyệt hiện tại không hỗ trợ tải xuống tệp JSON.");
  }

  const jsonText = JSON.stringify(payload, null, 2);
  const blob = new Blob([jsonText], { type: "application/json;charset=utf-8" });
  const objectUrl = URL.createObjectURL(blob);

  try {
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = PDPL_EXPORT_FILENAME;
    anchor.style.display = "none";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    setTimeout(() => {
      URL.revokeObjectURL(objectUrl);
    }, 1000);
  }

  return {
    status: "downloaded",
    filename: PDPL_EXPORT_FILENAME,
  };
}
