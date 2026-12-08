import * as DocumentPicker from "expo-document-picker";
import {
  EncodingType,
  cacheDirectory,
  documentDirectory,
  writeAsStringAsync,
} from "expo-file-system/legacy";
import * as Sharing from "expo-sharing";

import { apiRequestBinary } from "@/api/client";
import {
  buildPrivateCreditTemplatePath,
  type PrivateTaxonomyOption,
} from "@/api/queries/private-b2b-ops";
import {
  XLSX_MIME_TYPE,
  XLSX_UTI,
  arrayBufferToBase64,
  resolveTemplateFilename,
  validateXlsxSelection,
  type PickXlsxOutcome,
  type PickedXlsxFile,
  type TemplateDownloadOutcome,
} from "./xlsx-io-shared";

export * from "./xlsx-io-shared";

export async function downloadPrivateCreditTemplate(
  taxonomy: PrivateTaxonomyOption,
): Promise<TemplateDownloadOutcome> {
  const binaryRes = await apiRequestBinary(
    buildPrivateCreditTemplatePath(taxonomy),
    { headers: { Accept: XLSX_MIME_TYPE } },
    { skipSnapshotPin: true },
  );

  const filename = resolveTemplateFilename(taxonomy, binaryRes.filename);
  const baseDir = cacheDirectory ?? documentDirectory;
  if (!baseDir) {
    throw new Error("Không truy cập được thư mục lưu trữ tạm trên thiết bị.");
  }
  const normalizedDir = baseDir.endsWith("/") ? baseDir : `${baseDir}/`;
  const fileUri = `${normalizedDir}${filename}`;
  const base64Data = arrayBufferToBase64(binaryRes.data);

  await writeAsStringAsync(fileUri, base64Data, {
    encoding: EncodingType.Base64,
  });

  const canShare = await Sharing.isAvailableAsync();
  if (canShare) {
    await Sharing.shareAsync(fileUri, {
      mimeType: XLSX_MIME_TYPE,
      UTI: XLSX_UTI,
      dialogTitle: `Biểu mẫu VAS ${taxonomy}`,
    });
    return { status: "shared", filename, uri: fileUri };
  }

  return { status: "saved", filename, uri: fileUri };
}

export async function pickPrivateCreditXlsxFile(): Promise<PickXlsxOutcome> {
  const result = await DocumentPicker.getDocumentAsync({
    type: [XLSX_MIME_TYPE, XLSX_UTI],
    multiple: false,
    copyToCacheDirectory: true,
  });

  if (result.canceled || !result.assets || result.assets.length === 0) {
    return { status: "canceled" };
  }

  const asset = result.assets[0];
  if (!asset) {
    return { status: "canceled" };
  }

  const candidate: PickedXlsxFile = {
    name: asset.name,
    mimeType: asset.mimeType ?? null,
    size: asset.size ?? null,
    uri: asset.uri,
  };

  const check = validateXlsxSelection(candidate);
  if (!check.ok) {
    return { status: "invalid", errorVi: check.errorVi };
  }

  return { status: "picked", file: candidate };
}
