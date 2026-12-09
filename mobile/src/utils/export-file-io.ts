import * as DocumentPicker from "expo-document-picker";
import {
  EncodingType,
  cacheDirectory,
  documentDirectory,
  readAsStringAsync,
  writeAsStringAsync,
} from "expo-file-system/legacy";
import * as Sharing from "expo-sharing";

import { apiRequestBinary } from "@/api/client";
import {
  DEFAULT_MAX_IMPORT_JSON_BYTES,
  arrayBufferToBase64,
  sanitizeExportFilename,
  utf8ByteLength,
  type DownloadBinaryExportOptions,
  type ExportFileOutcome,
  type ExportTextFileOptions,
  type PickJsonTextOptions,
  type PickJsonTextOutcome,
} from "./export-file-io-shared";

export * from "./export-file-io-shared";

function resolveWritableDirectory(): string {
  const baseDir = cacheDirectory ?? documentDirectory;
  if (!baseDir) {
    throw new Error("Không truy cập được thư mục lưu trữ tạm trên thiết bị.");
  }
  return baseDir.endsWith("/") ? baseDir : `${baseDir}/`;
}

export async function downloadBinaryExportFile({
  apiPath,
  acceptMimeType,
  uti,
  fallbackFilename,
  dialogTitle,
}: DownloadBinaryExportOptions): Promise<ExportFileOutcome> {
  const binaryRes = await apiRequestBinary(apiPath, {
    headers: { Accept: acceptMimeType },
  });
  const filename = sanitizeExportFilename(binaryRes.filename, fallbackFilename);
  const fileUri = `${resolveWritableDirectory()}${filename}`;
  const base64Data = arrayBufferToBase64(binaryRes.data);

  await writeAsStringAsync(fileUri, base64Data, {
    encoding: EncodingType.Base64,
  });

  const canShare = await Sharing.isAvailableAsync();
  if (canShare) {
    await Sharing.shareAsync(fileUri, {
      mimeType: acceptMimeType,
      UTI: uti,
      dialogTitle,
    });
    return { status: "shared", filename, uri: fileUri };
  }
  return { status: "saved", filename, uri: fileUri };
}

export async function exportTextFile({
  content,
  filename: rawFilename,
  mimeType,
  uti,
  dialogTitle,
}: ExportTextFileOptions): Promise<ExportFileOutcome> {
  const filename = sanitizeExportFilename(rawFilename, "finintel-export.txt");
  const fileUri = `${resolveWritableDirectory()}${filename}`;

  await writeAsStringAsync(fileUri, content, {
    encoding: EncodingType.UTF8,
  });

  const canShare = await Sharing.isAvailableAsync();
  if (canShare) {
    await Sharing.shareAsync(fileUri, {
      mimeType,
      UTI: uti,
      dialogTitle,
    });
    return { status: "shared", filename, uri: fileUri };
  }
  return { status: "saved", filename, uri: fileUri };
}

export async function pickJsonTextFile(
  opts?: PickJsonTextOptions,
): Promise<PickJsonTextOutcome> {
  const maxBytes = opts?.maxBytes ?? DEFAULT_MAX_IMPORT_JSON_BYTES;
  const maxKb = Math.round(maxBytes / 1024);

  const picked = await DocumentPicker.getDocumentAsync({
    type: ["application/json", "text/json", "text/plain"],
    copyToCacheDirectory: true,
    multiple: false,
  });

  if (picked.canceled || !picked.assets || picked.assets.length === 0) {
    return { status: "canceled" };
  }

  const asset = picked.assets[0];
  if (!asset) {
    return { status: "canceled" };
  }

  if (typeof asset.size === "number" && asset.size > maxBytes) {
    return {
      status: "error",
      errorVi: `Tệp JSON vượt quá giới hạn ${maxKb} KB. Vui lòng chọn tệp danh sách hợp lệ.`,
    };
  }

  try {
    const text =
      asset.file && typeof asset.file.text === "function"
        ? await asset.file.text()
        : await readAsStringAsync(asset.uri, {
            encoding: EncodingType.UTF8,
          });

    if (utf8ByteLength(text) > maxBytes) {
      return {
        status: "error",
        errorVi: `Tệp JSON vượt quá giới hạn ${maxKb} KB. Vui lòng chọn tệp danh sách hợp lệ.`,
      };
    }

    return {
      status: "picked",
      text,
      filename: asset.name || "finintel-watchlist.json",
    };
  } catch {
    return {
      status: "error",
      errorVi: "Không thể đọc nội dung tệp JSON đã chọn trên thiết bị.",
    };
  }
}
