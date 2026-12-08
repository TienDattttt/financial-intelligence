import {
  EncodingType,
  cacheDirectory,
  documentDirectory,
  writeAsStringAsync,
} from "expo-file-system/legacy";
import * as Print from "expo-print";
import * as Sharing from "expo-sharing";

import { apiRequestBinary } from "@/api/client";
import { buildCompanyXlsxExportPath } from "@/api/queries/company";
import {
  XLSX_MIME_TYPE,
  arrayBufferToBase64,
  resolveExportFilename,
  type TearSheetPdfOutcome,
  type TearSheetPrintInput,
  type TearSheetXlsxInput,
  type TearSheetXlsxOutcome,
} from "./tear-sheet-export-shared";

export type {
  TearSheetPdfOutcome,
  TearSheetPrintInput,
  TearSheetXlsxInput,
  TearSheetXlsxOutcome,
} from "./tear-sheet-export-shared";

export async function exportTearSheetPdf({
  ticker,
  html,
}: TearSheetPrintInput): Promise<TearSheetPdfOutcome> {
  const result = await Print.printToFileAsync({
    html,
    width: 595,
    height: 842,
  });

  const canShare = await Sharing.isAvailableAsync();
  if (canShare) {
    await Sharing.shareAsync(result.uri, {
      mimeType: "application/pdf",
      UTI: "com.adobe.pdf",
      dialogTitle: `Báo cáo Tear-Sheet ${ticker.toUpperCase()}`,
    });
    return { status: "shared", uri: result.uri };
  }
  return { status: "saved", uri: result.uri };
}

export async function exportCompanyXlsxFile({
  ticker,
  scope,
  periodType,
  periodEndDate,
  periodsLimit = 20,
}: TearSheetXlsxInput): Promise<TearSheetXlsxOutcome> {
  const path = buildCompanyXlsxExportPath(ticker, {
    scope,
    periodType,
    periodsLimit,
    periodEndDate,
  });
  const binaryRes = await apiRequestBinary(path, {
    headers: { Accept: XLSX_MIME_TYPE },
  });

  const filename = resolveExportFilename(ticker, periodEndDate, binaryRes.filename);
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
      UTI: "org.openxmlformats.spreadsheetml.sheet",
      dialogTitle: `Bảng tính Excel ${ticker.toUpperCase()}`,
    });
    return { status: "shared", filename, uri: fileUri };
  }
  return { status: "saved", filename, uri: fileUri };
}
