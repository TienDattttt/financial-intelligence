import {
  EncodingType,
  cacheDirectory,
  documentDirectory,
  writeAsStringAsync,
} from "expo-file-system/legacy";
import * as Sharing from "expo-sharing";

export const PDPL_EXPORT_FILENAME = "finintel-personal-data-export.json";

export type PdplExportOutcome =
  | { readonly status: "shared"; readonly filename: string; readonly uri: string }
  | { readonly status: "saved"; readonly filename: string; readonly uri: string }
  | { readonly status: "downloaded"; readonly filename: string };

export async function exportPdplJsonFile(
  payload: unknown,
): Promise<PdplExportOutcome> {
  const baseDir = documentDirectory ?? cacheDirectory;
  if (!baseDir) {
    throw new Error("Không truy cập được thư mục lưu trữ trên thiết bị.");
  }

  const normalizedDir = baseDir.endsWith("/") ? baseDir : `${baseDir}/`;
  const fileUri = `${normalizedDir}${PDPL_EXPORT_FILENAME}`;
  const jsonText = JSON.stringify(payload, null, 2);

  await writeAsStringAsync(fileUri, jsonText, {
    encoding: EncodingType.UTF8,
  });

  const canShare = await Sharing.isAvailableAsync();
  if (canShare) {
    await Sharing.shareAsync(fileUri, {
      mimeType: "application/json",
      UTI: "public.json",
      dialogTitle: "Xuất dữ liệu cá nhân PDPL",
    });
    return {
      status: "shared",
      filename: PDPL_EXPORT_FILENAME,
      uri: fileUri,
    };
  }

  return {
    status: "saved",
    filename: PDPL_EXPORT_FILENAME,
    uri: fileUri,
  };
}
