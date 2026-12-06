import type { TextStyle } from "react-native";

export const MINUS_SIGN = "\u2212";
export const MULTIPLY_SIGN = "\u00d7";

export type RatioFormatType =
  | "PERCENT"
  | "MULTIPLE"
  | "DAYS"
  | "CURRENCY_PER_SHARE"
  | "NUMBER";

export const TABULAR_NUMS_STYLE: Pick<TextStyle, "fontVariant"> = {
  fontVariant: ["tabular-nums", "lining-nums"],
};

const viFormatterCache = new Map<number, Intl.NumberFormat>();

function getViFormatter(decimals: number): Intl.NumberFormat {
  let formatter = viFormatterCache.get(decimals);
  if (!formatter) {
    formatter = new Intl.NumberFormat("vi-VN", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
    viFormatterCache.set(decimals, formatter);
  }
  return formatter;
}

function isFiniteNum(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function normalizeZero(value: number, decimals: number): number {
  const threshold = 0.5 * Math.pow(10, -decimals);
  return Math.abs(value) < threshold ? 0 : value;
}

export function formatNumberVi(
  value: number | null | undefined,
  decimals = 2,
): string {
  if (!isFiniteNum(value)) return "—";
  const clean = normalizeZero(value, decimals);
  if (clean === 0) {
    return decimals > 0 ? getViFormatter(decimals).format(0) : "0";
  }
  const absFormatted = getViFormatter(decimals).format(Math.abs(clean));
  return clean < 0 ? `${MINUS_SIGN}${absFormatted}` : absFormatted;
}

export function formatIntegerVi(value: number | null | undefined): string {
  if (!isFiniteNum(value)) return "—";
  const rounded = Math.round(value);
  if (rounded === 0) return "0";
  const absFormatted = getViFormatter(0).format(Math.abs(rounded));
  return rounded < 0 ? `${MINUS_SIGN}${absFormatted}` : absFormatted;
}

export function formatPercentVi(
  decimalValue: number | null | undefined,
  opts?: { signed?: boolean; decimals?: number; alreadyPercent?: boolean },
): string {
  if (!isFiniteNum(decimalValue)) return "—";
  const decimals = opts?.decimals ?? 1;
  const scaled = opts?.alreadyPercent ? decimalValue : decimalValue * 100;
  const pct = normalizeZero(scaled, decimals);
  const absFormatted = getViFormatter(decimals).format(Math.abs(pct));
  if (pct === 0) return `${absFormatted}%`;
  if (pct < 0) return `${MINUS_SIGN}${absFormatted}%`;
  return opts?.signed ? `+${absFormatted}%` : `${absFormatted}%`;
}

export function formatPercentPointsVi(
  decimalDelta: number | null | undefined,
  decimals = 1,
): string {
  if (!isFiniteNum(decimalDelta)) return "—";
  const pp = normalizeZero(decimalDelta * 100, decimals);
  const absFormatted = getViFormatter(decimals).format(Math.abs(pp));
  if (pp === 0) return `${absFormatted} điểm %`;
  if (pp < 0) return `${MINUS_SIGN}${absFormatted} điểm %`;
  return `+${absFormatted} điểm %`;
}

export function formatMultipleVi(
  value: number | null | undefined,
  decimals = 2,
): string {
  if (!isFiniteNum(value)) return "—";
  const clean = normalizeZero(value, decimals);
  const absFormatted = getViFormatter(decimals).format(Math.abs(clean));
  return clean < 0
    ? `${MINUS_SIGN}${absFormatted}${MULTIPLY_SIGN}`
    : `${absFormatted}${MULTIPLY_SIGN}`;
}

export function formatDaysVi(
  value: number | null | undefined,
  decimals = 0,
): string {
  if (!isFiniteNum(value)) return "—";
  const clean = normalizeZero(value, decimals);
  const absFormatted = getViFormatter(decimals).format(Math.abs(clean));
  return clean < 0
    ? `${MINUS_SIGN}${absFormatted} ngày`
    : `${absFormatted} ngày`;
}

export function formatVndBillionsVi(
  value: number | null | undefined,
  opts?: {
    accountingNegative?: boolean;
    decimals?: number;
    zeroAsZero?: boolean;
    withUnit?: boolean;
  },
): string {
  if (!isFiniteNum(value)) return "—";
  const decimals = opts?.decimals ?? 1;
  const billions = normalizeZero(value / 1_000_000_000, decimals);
  if (billions === 0) {
    const zeroText = opts?.zeroAsZero ? "0" : "—";
    return opts?.withUnit && opts?.zeroAsZero ? `${zeroText} tỷ` : zeroText;
  }
  const absFormatted = getViFormatter(decimals).format(Math.abs(billions));
  const unitSuffix = opts?.withUnit ? " tỷ" : "";
  if (billions < 0) {
    return opts?.accountingNegative
      ? `(${absFormatted})${unitSuffix}`
      : `${MINUS_SIGN}${absFormatted}${unitSuffix}`;
  }
  return `${absFormatted}${unitSuffix}`;
}

export function formatVndPerShareVi(value: number | null | undefined): string {
  if (!isFiniteNum(value)) return "—";
  const clean = normalizeZero(value, 0);
  if (clean === 0) return "0";
  const absFormatted = getViFormatter(0).format(Math.abs(clean));
  return clean < 0 ? `${MINUS_SIGN}${absFormatted}` : absFormatted;
}

export function formatStatementMetricValueVi(
  metricId: string,
  value: number | null | undefined,
): string {
  if (metricId.includes("EPS")) {
    const perShare = formatVndPerShareVi(value);
    return perShare === "—" ? "—" : `${perShare} đ/cp`;
  }
  return formatVndBillionsVi(value, { accountingNegative: true, withUnit: true });
}

export function formatRatioByTypeVi(
  value: number | null | undefined,
  formatType?: string | null,
): string {
  if (!isFiniteNum(value)) return "—";
  const normalized = formatType?.trim().toUpperCase() ?? "NUMBER";
  switch (normalized) {
    case "PERCENT":
    case "RATIO_PERCENT":
      return formatPercentVi(value, { decimals: 1 });
    case "PERCENT_POINTS":
      return formatPercentPointsVi(value, 1);
    case "PERCENTILE":
    case "PERCENT_100":
      return formatPercentVi(value, { decimals: 1, alreadyPercent: true });
    case "DAYS":
      return formatDaysVi(value, 0);
    case "MULTIPLE":
    case "RATIO_TIMES":
    case "TIMES":
      return formatMultipleVi(value, 2);
    case "CURRENCY_PER_SHARE":
      return `${formatVndPerShareVi(value)} đ/cp`;
    case "SCORE_9":
      return `${formatIntegerVi(value)}/9`;
    case "NUMBER":
    default:
      return formatNumberVi(value, 2);
  }
}

export function formatPeriodLabelVi(
  periodEndDate: string | null | undefined,
  periodType: string = "QUARTER",
): string {
  if (!periodEndDate) return "Mới nhất";
  const parts = periodEndDate.slice(0, 10).split("-");
  if (parts.length !== 3) return periodEndDate;
  const year = Number(parts[0]);
  const month = Number(parts[1]);
  if (!Number.isFinite(year) || !Number.isFinite(month)) return periodEndDate;
  if (periodType === "ANNUAL") {
    return `Năm ${year}`;
  }
  const quarter = Math.min(4, Math.max(1, Math.ceil(month / 3)));
  return `Q${quarter}/${year}`;
}

export function formatCompactPeriodVi(
  periodEndDate: string | null | undefined,
  periodType: string = "QUARTER",
): string {
  if (!periodEndDate) return "Mới nhất";
  const parts = periodEndDate.slice(0, 10).split("-");
  if (parts.length !== 3) return periodEndDate;
  const year = Number(parts[0]);
  const month = Number(parts[1]);
  if (!Number.isFinite(year) || !Number.isFinite(month)) return periodEndDate;
  const shortYear = String(year).slice(-2);
  if (periodType === "ANNUAL") {
    return `N${shortYear}`;
  }
  const quarter = Math.min(4, Math.max(1, Math.ceil(month / 3)));
  return `Q${quarter}/${shortYear}`;
}

export function formatDateVi(isoDate: string | null | undefined): string {
  if (!isoDate) return "—";
  const datePart = isoDate.slice(0, 10);
  const parts = datePart.split("-");
  if (parts.length !== 3) return isoDate;
  return `${parts[2]}/${parts[1]}/${parts[0]}`;
}

export function normalizeSearchText(input: string): string {
  return input
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}
