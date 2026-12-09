import type {
  BenchmarkSummaryItem,
  CompanyFilingItem,
  CompanyMarketOverlayResponse,
  CompanyProfileResponse,
} from "@/api/queries/company";
import {
  IBM_PLEX_MONO_LATIN_500_WOFF2,
  IBM_PLEX_MONO_LATIN_700_WOFF2,
  IBM_PLEX_MONO_VIETNAMESE_500_WOFF2,
  IBM_PLEX_MONO_VIETNAMESE_700_WOFF2,
  IBM_PLEX_SANS_LATIN_400_WOFF2,
  IBM_PLEX_SANS_LATIN_600_WOFF2,
  IBM_PLEX_SANS_LATIN_700_WOFF2,
  IBM_PLEX_SANS_VIETNAMESE_400_WOFF2,
  IBM_PLEX_SANS_VIETNAMESE_600_WOFF2,
  IBM_PLEX_SANS_VIETNAMESE_700_WOFF2,
} from "@/assets/fonts/ibm-plex-vi-subset.base64";
import {
  COMPLIANCE_DISCLAIMER_VI,
  COMPLIANCE_LAW_REFERENCES_VI,
  RISK_TIER_LEGAL_LABEL_VI,
  isTt99BridgeActive,
  sanitizeTextVi,
} from "@/compliance/legal";
import {
  ALTMAN_ZONE_LABELS_VI,
  formatAuditOpinionLabelVi,
  formatAuditStatusLabelVi,
  formatMertonDtdFlagLabelVi,
  formatRedFlagCodeLabelVi,
  formatSourceProviderLabelVi,
  formatTaxonomyLabelVi,
  getBeneishFlagMetaVi,
  sanitizeFilingReference,
} from "@/compliance/ratio-lineage-catalog";
import { computePentagonPillarScores } from "@/components/charts/pentagon-radar-svg";
import { buildShapWaterfallDrivers } from "@/components/charts/shap-waterfall-svg";
import { resolveRiskTierMeta } from "@/components/risk-tier-badge";
import { STATEMENT_SCOPE_LABELS, type PeriodType, type StatementScope } from "@/context/global-context";
import { LIGHT_COLORS } from "@/theme/tokens.generated";
import {
  MINUS_SIGN,
  MULTIPLY_SIGN,
  formatDateVi,
  formatIntegerVi,
  formatNumberVi,
  formatPercentVi,
  formatPeriodLabelVi,
  formatRatioByTypeVi,
  formatVndBillionsVi,
  formatVndPerShareVi,
} from "@/utils/format-vn";
import { buildShapNarrativeVi } from "@/utils/shap-narrative";
import {
  extractNonOriginalRevisionReason,
  formatAuditStatusSummaryVi,
  formatBenchmarkCompanyValueVi,
  formatMarketPbValueVi,
  parseShapExplanation,
  selectActiveFiling,
  selectActiveRedFlags,
  selectLatestMlScore,
  selectLatestRatioRow,
  selectMertonOverlayPoint,
} from "./company-dossier-utils";

const LIGHT_PALETTE = LIGHT_COLORS;

const VI_UNICODE_RANGE =
  "U+0102-0103,U+0110-0111,U+0128-0129,U+0168-0169,U+01A0-01A1,U+01AF-01B0,U+0300-0301,U+0303-0304,U+0308-0309,U+0323,U+0329,U+1EA0-1EF9,U+20AB";
const LATIN_UNICODE_RANGE =
  "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD";

export interface BuildTearSheetHtmlInput {
  readonly profile: CompanyProfileResponse;
  readonly scope: StatementScope;
  readonly periodType: PeriodType;
  readonly periodEndDate?: string | null;
  readonly exchange?: string | null;
  readonly sectorLabel?: string | null;
  readonly benchmarks?: readonly BenchmarkSummaryItem[];
  readonly filings?: readonly CompanyFilingItem[];
  readonly marketOverlay?: CompanyMarketOverlayResponse | null;
}

export function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function safeHtmlText(raw: string | null | undefined, fallback = ""): string {
  return escapeHtml(sanitizeTextVi(raw, fallback));
}

function finiteOrNull(value: number | null | undefined): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function buildEmbeddedFontCss(): string {
  const entries: readonly {
    readonly family: string;
    readonly weight: number;
    readonly uri: string;
    readonly range: string;
  }[] = [
    { family: "IBM Plex Sans", weight: 400, uri: IBM_PLEX_SANS_VIETNAMESE_400_WOFF2, range: VI_UNICODE_RANGE },
    { family: "IBM Plex Sans", weight: 400, uri: IBM_PLEX_SANS_LATIN_400_WOFF2, range: LATIN_UNICODE_RANGE },
    { family: "IBM Plex Sans", weight: 600, uri: IBM_PLEX_SANS_VIETNAMESE_600_WOFF2, range: VI_UNICODE_RANGE },
    { family: "IBM Plex Sans", weight: 600, uri: IBM_PLEX_SANS_LATIN_600_WOFF2, range: LATIN_UNICODE_RANGE },
    { family: "IBM Plex Sans", weight: 700, uri: IBM_PLEX_SANS_VIETNAMESE_700_WOFF2, range: VI_UNICODE_RANGE },
    { family: "IBM Plex Sans", weight: 700, uri: IBM_PLEX_SANS_LATIN_700_WOFF2, range: LATIN_UNICODE_RANGE },
    { family: "IBM Plex Mono", weight: 500, uri: IBM_PLEX_MONO_VIETNAMESE_500_WOFF2, range: VI_UNICODE_RANGE },
    { family: "IBM Plex Mono", weight: 500, uri: IBM_PLEX_MONO_LATIN_500_WOFF2, range: LATIN_UNICODE_RANGE },
    { family: "IBM Plex Mono", weight: 700, uri: IBM_PLEX_MONO_VIETNAMESE_700_WOFF2, range: VI_UNICODE_RANGE },
    { family: "IBM Plex Mono", weight: 700, uri: IBM_PLEX_MONO_LATIN_700_WOFF2, range: LATIN_UNICODE_RANGE },
  ];
  return entries
    .map(
      (f) =>
        `@font-face{font-family:'${f.family}';font-style:normal;font-weight:${f.weight};font-display:swap;src:url('${f.uri}') format('woff2');unicode-range:${f.range};}`,
    )
    .join("\n");
}

function buildRadarSvgHtml(benchmarks: readonly BenchmarkSummaryItem[]): string {
  const pillars = computePentagonPillarScores(benchmarks);
  const hasAny = pillars.some((p) => p.score !== null);
  const cx = 110;
  const cy = 96;
  const rMax = 56;
  const count = pillars.length;

  const pt = (idx: number, score: number) => {
    const clamped = Math.max(0, Math.min(100, Number.isFinite(score) ? score : 0));
    const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / count;
    const r = (clamped / 100) * rMax;
    const x = cx + r * Math.cos(angle);
    const y = cy + r * Math.sin(angle);
    return `${Number.isFinite(x) ? x.toFixed(1) : cx},${Number.isFinite(y) ? y.toFixed(1) : cy}`;
  };

  const ringPolys = [25, 50, 75, 100]
    .map(
      (ring) =>
        `<polygon points="${pillars.map((_, idx) => pt(idx, ring)).join(" ")}" fill="none" stroke="${LIGHT_PALETTE.border.chartSplitLine}" stroke-width="1"/>`,
    )
    .join("");

  const medianPts = pillars.map((_, idx) => pt(idx, 50)).join(" ");
  const companyPts = pillars.map((p, idx) => pt(idx, p.score ?? 0)).join(" ");

  const axisAndLabels = pillars
    .map((p, idx) => {
      const angle = -Math.PI / 2 + (idx * 2 * Math.PI) / count;
      const outer = pt(idx, 100).split(",");
      const lx = cx + (rMax + 18) * Math.cos(angle);
      const ly = cy + (rMax + 18) * Math.sin(angle);
      const cos = Math.cos(angle);
      const anchor = Math.abs(cos) < 0.2 ? "middle" : cos > 0 ? "start" : "end";
      const dy = idx === 0 ? -2 : Math.sin(angle) > 0.4 ? 6 : 2;
      return `<line x1="${cx}" y1="${cy}" x2="${outer[0]}" y2="${outer[1]}" stroke="${LIGHT_PALETTE.border.chartSplitLine}" stroke-width="1"/><text x="${lx.toFixed(1)}" y="${(ly + dy).toFixed(1)}" fill="${LIGHT_PALETTE.ink.muted}" font-size="8.5" font-weight="600" text-anchor="${anchor}">${escapeHtml(p.shortLabel)}</text>`;
    })
    .join("");

  const polygonMarkup = hasAny
    ? `<polygon points="${medianPts}" fill="none" stroke="${LIGHT_PALETTE.ink.subtle}" stroke-width="1.2" stroke-dasharray="3 2"/><polygon points="${companyPts}" fill="${LIGHT_PALETTE.brand.accentInk}" fill-opacity="0.16" stroke="${LIGHT_PALETTE.brand.accentInk}" stroke-width="1.8"/>`
    : `<text x="${cx}" y="${cy}" fill="${LIGHT_PALETTE.ink.subtle}" font-size="9" text-anchor="middle">Chưa đủ dữ liệu 5 trụ cột</text>`;

  return `<svg width="220" height="190" viewBox="0 0 220 190" role="img" aria-label="Biểu đồ 5 trụ cột tài chính">${ringPolys}${axisAndLabels}${polygonMarkup}</svg>`;
}

function buildShapSvgHtml(profile: CompanyProfileResponse, periodEndDate?: string | null): string {
  const latestMl = selectLatestMlScore(profile.ml_scores, periodEndDate ?? null);
  const shap = parseShapExplanation(latestMl);
  const drivers = buildShapWaterfallDrivers(shap, 3);
  if (drivers.length === 0) {
    return `<div class="muted-box">Chưa có dữ liệu phân rã TreeSHAP cho kỳ báo cáo.</div>`;
  }

  const maxAbs = Math.max(
    drivers.reduce((acc, d) => Math.max(acc, Math.abs(d.delta)), 0),
    0.02,
  );
  const width = 320;
  const centerX = 160;
  const halfTrack = 136;
  const rowH = 26;
  const height = drivers.length * rowH + 14;

  const rowsMarkup = drivers
    .map((drv, idx) => {
      const y = idx * rowH + 4;
      const isPos = drv.delta >= 0;
      const color = isPos ? LIGHT_PALETTE.risk.high : LIGHT_PALETTE.risk.low;
      const ratio = Math.min(1, Math.max(0, Math.abs(drv.delta) / maxAbs));
      const barW =
        Math.abs(drv.delta) > 0
          ? Math.max(4, Number((ratio * halfTrack).toFixed(1)))
          : 0;
      const barX = isPos ? centerX : Number((centerX - barW).toFixed(1));
      const signed = `${isPos ? "+" : MINUS_SIGN}${formatNumberVi(Math.abs(drv.delta), 3)}`;
      return `<text x="4" y="${y + 9}" fill="${LIGHT_PALETTE.ink.primary}" font-size="8.5" font-weight="600">${escapeHtml(drv.label)}</text><text x="${width - 4}" y="${y + 9}" fill="${color}" font-size="8.5" font-weight="700" text-anchor="end" class="mono">${escapeHtml(signed)}</text><rect x="24" y="${y + 13}" width="272" height="8" rx="3" fill="${LIGHT_PALETTE.surface.surfaceMuted}"/><rect x="${barX}" y="${y + 13}" width="${barW}" height="8" rx="2" fill="${color}"/>`;
    })
    .join("");

  return `<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="Biểu đồ phân rã SHAP">${rowsMarkup}<line x1="${centerX}" y1="0" x2="${centerX}" y2="${height}" stroke="${LIGHT_PALETTE.border.strong}" stroke-width="1.2"/></svg>`;
}

export function buildTearSheetHtml({
  profile,
  scope,
  periodType,
  periodEndDate = null,
  exchange = null,
  sectorLabel = null,
  benchmarks = [],
  filings = [],
  marketOverlay = null,
}: BuildTearSheetHtmlInput): string {
  const latestMl = selectLatestMlScore(profile.ml_scores, periodEndDate);
  const activePeriodEnd = periodEndDate ?? latestMl?.period_end_date ?? null;
  const periodLabel = formatPeriodLabelVi(activePeriodEnd, periodType);
  const scopeLabel = STATEMENT_SCOPE_LABELS[scope] ?? scope;
  const companyName = safeHtmlText(profile.company_name_vn, profile.ticker);
  const tickerText = escapeHtml(profile.ticker.toUpperCase());
  const cleanExchange = exchange?.trim().toUpperCase() || null;
  const cleanSector = sectorLabel?.trim() ? safeHtmlText(sectorLabel, "") : "";
  const riskMeta = resolveRiskTierMeta(latestMl?.risk_tier ?? null);

  const toneColors =
    riskMeta.tone === "high"
      ? { bg: LIGHT_PALETTE.risk.highSoft, fg: LIGHT_PALETTE.risk.high }
      : riskMeta.tone === "mid"
        ? { bg: LIGHT_PALETTE.risk.midSoft, fg: LIGHT_PALETTE.risk.mid }
        : riskMeta.tone === "low"
          ? { bg: LIGHT_PALETTE.risk.lowSoft, fg: LIGHT_PALETTE.risk.low }
          : { bg: LIGHT_PALETTE.surface.surfaceMuted, fg: LIGHT_PALETTE.ink.muted };

  const pdLabel = formatPercentVi(latestMl?.calibrated_distress_prob, { decimals: 1 });
  const riskLift = finiteOrNull(latestMl?.relative_risk_lift);
  const riskLiftText = riskLift !== null ? `${formatNumberVi(riskLift, 1)}${MULTIPLY_SIGN} TB thị trường` : null;
  const zLabel = formatNumberVi(latestMl?.altman_z_double_prime, 2);
  const altmanZone = latestMl?.altman_zone
    ? ALTMAN_ZONE_LABELS_VI[latestMl.altman_zone] ?? "Định lượng"
    : "Chưa phân vùng";
  const fLabel =
    latestMl?.piotroski_f_score !== null && latestMl?.piotroski_f_score !== undefined
      ? `${formatIntegerVi(latestMl.piotroski_f_score)}/9`
      : "—";
  const mLabel = formatNumberVi(latestMl?.beneish_m8_score, 2);
  const beneishMeta = getBeneishFlagMetaVi(latestMl?.beneish_flag);

  const mertonPoint = selectMertonOverlayPoint(marketOverlay);
  const mertonDtd = finiteOrNull(mertonPoint?.merton_dtd);
  const naiveEdf = finiteOrNull(mertonPoint?.naive_edf);
  const eqVol = finiteOrNull(mertonPoint?.equity_volatility_1y);
  const isPeFlagAllowed =
    !mertonPoint?.pe_flag ||
    mertonPoint.pe_flag === "VALID" ||
    mertonPoint.pe_flag === "OK";
  const peTtm = isPeFlagAllowed ? finiteOrNull(mertonPoint?.pe_ttm) : null;
  const pbRatio = finiteOrNull(mertonPoint?.pb_ratio);
  const mcapVnd = finiteOrNull(mertonPoint?.market_cap_vnd);
  const closeRaw = finiteOrNull(mertonPoint?.close_raw);
  const dtdFlagText = formatMertonDtdFlagLabelVi(mertonPoint?.dtd_flag);
  const shapNarrativeBullets = buildShapNarrativeVi(parseShapExplanation(latestMl)).slice(0, 4);
  const shapNarrativeHtml =
    shapNarrativeBullets.length > 0
      ? `<ul class="shap-narrative">${shapNarrativeBullets.map((line) => `<li>${escapeHtml(line)}</li>`).join("")}</ul>`
      : "";

  const latestFiling = selectActiveFiling(filings, latestMl?.filing_id, activePeriodEnd);
  const activeRatioRow = selectLatestRatioRow(profile.ratios_table, activePeriodEnd);
  const auditStatusText = latestFiling?.audit_status
    ? formatAuditStatusLabelVi(latestFiling.audit_status)
    : "Theo hồ sơ BCTC";
  const auditOpinionText = formatAuditOpinionLabelVi(latestFiling?.audit_opinion);
  const tt99Active = isTt99BridgeActive(
    [
      ...(profile.latest_taxonomy_version
        ? [{ taxonomy_version: profile.latest_taxonomy_version }]
        : []),
      ...(profile.growth_series ?? []),
      ...filings,
    ],
    null,
    profile.latest_quality_status ?? null,
  );

  const activeRedFlags = selectActiveRedFlags(profile.red_flags, activePeriodEnd).slice(0, 4);

  const ratioRowsHtml = benchmarks.slice(0, 8).map((item) => {
    const compVal = formatBenchmarkCompanyValueVi(
      item.metric_name,
      item.company_value,
      item.format_type,
      activeRatioRow,
    );
    const medVal = formatRatioByTypeVi(item.peer_median, item.format_type);
    const pctVal =
      typeof item.percentile_rank === "number" && Number.isFinite(item.percentile_rank)
        ? formatPercentVi(item.percentile_rank, { alreadyPercent: true, decimals: 0 })
        : "—";
    return `<tr><td>${safeHtmlText(item.display_name_vn, "Chỉ tiêu")}</td><td class="num">${escapeHtml(compVal)}</td><td class="num muted">${escapeHtml(medVal)}</td><td class="num">${escapeHtml(pctVal)}</td></tr>`;
  });

  const redFlagsHtml =
    activeRedFlags.length === 0
      ? `<div class="ok-box">Không ghi nhận cảnh báo cờ đỏ kế toán trong kỳ ${escapeHtml(periodLabel)}.</div>`
      : activeRedFlags
          .map((rf) => {
            const title = safeHtmlText(
              rf.flag_title_vn,
              formatRedFlagCodeLabelVi(rf.flag_code),
            );
            const desc = safeHtmlText(rf.explanation_text_vn, "");
            const sev = rf.severity.toUpperCase();
            const sevLabel =
              sev === "CRITICAL"
                ? "Nghiêm trọng"
                : sev === "HIGH"
                  ? "Mức cao"
                  : sev === "MEDIUM"
                    ? "Trung bình"
                    : "Lưu ý";
            const sevClass =
              sev === "CRITICAL" || sev === "HIGH"
                ? "sev-high"
                : sev === "MEDIUM"
                  ? "sev-mid"
                  : "sev-low";
            return `<div class="flag-item"><div class="flag-head"><strong>${escapeHtml(formatRedFlagCodeLabelVi(rf.flag_code))} · ${title}</strong><span class="sev-badge ${sevClass}">${escapeHtml(sevLabel)}</span></div>${desc ? `<div class="flag-desc">${desc}</div>` : ""}</div>`;
          })
          .join("");

  const tt99BannerHtml = tt99Active
    ? `<div class="tt99-banner"><strong>Lưu ý giao thời Thông tư 99/2025/TT-BTC:</strong> Dữ liệu chứa kỳ lập theo chuẩn TT200/2014 và TT99/2025; tỷ số tăng trưởng hoặc so sánh liên kỳ được gắn cờ tách biệt trên hệ thống.</div>`
    : "";

  const rawRevisionReason = extractNonOriginalRevisionReason(latestFiling?.revision_reason);
  const cleanRevisionReason = rawRevisionReason
    ? safeHtmlText(rawRevisionReason, "")
    : "";
  const revisionNoteHtml = cleanRevisionReason
    ? `<div class="muted-note">Điều chỉnh hồ sơ: ${cleanRevisionReason}</div>`
    : "";
  const auditSummaryText = formatAuditStatusSummaryVi(
    auditStatusText,
    auditOpinionText,
    latestFiling?.audit_opinion,
  );

  return `<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>FinIntel Tear-Sheet · ${tickerText}</title>
<style>
${buildEmbeddedFontCss()}
@page { size: A4; margin: 12mm; }
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  color-scheme: light only;
  background: ${LIGHT_PALETTE.surface.surface};
  color: ${LIGHT_PALETTE.ink.primary};
  font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif;
  font-size: 11px;
  line-height: 1.45;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}
.page { max-width: 794px; margin: 0 auto; padding: 14px; background: ${LIGHT_PALETTE.surface.surface}; }
.mono, .num { font-family: 'IBM Plex Mono', monospace; font-variant-numeric: tabular-nums lining-nums; }
.num { text-align: right; }
.masthead { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; border-bottom: 2px solid ${LIGHT_PALETTE.brand.primary}; padding-bottom: 10px; margin-bottom: 10px; }
.title-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ticker-pill { background: ${LIGHT_PALETTE.brand.primary}; color: ${LIGHT_PALETTE.brand.primaryForeground}; padding: 2px 8px; border-radius: 4px; font-weight: 700; font-size: 12px; }
.company-name { font-size: 16px; font-weight: 700; color: ${LIGHT_PALETTE.ink.primary}; margin: 0; }
.sub-meta { font-size: 10px; color: ${LIGHT_PALETTE.ink.muted}; margin-top: 3px; }
.risk-box { text-align: right; }
.risk-pill { display: inline-block; padding: 4px 8px; border-radius: 4px; background: ${toneColors.bg}; color: ${toneColors.fg}; font-weight: 700; font-size: 10.5px; }
.risk-legal { display: block; font-size: 8.5px; color: ${LIGHT_PALETTE.ink.subtle}; margin-top: 3px; }
.kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 10px; }
.kpi-card { border: 1px solid ${LIGHT_PALETTE.border.default}; border-radius: 6px; padding: 7px 8px; background: ${LIGHT_PALETTE.surface.canvas}; }
.kpi-label { font-size: 9px; color: ${LIGHT_PALETTE.ink.muted}; font-weight: 600; }
.kpi-val { font-size: 14px; font-weight: 700; color: ${LIGHT_PALETTE.ink.primary}; margin-top: 2px; }
.kpi-sub { font-size: 8.5px; color: ${LIGHT_PALETTE.ink.subtle}; margin-top: 1px; }
.section { margin-bottom: 10px; break-inside: avoid; }
.section-title { font-size: 11px; font-weight: 700; color: ${LIGHT_PALETTE.brand.accentInk}; border-bottom: 1px solid ${LIGHT_PALETTE.border.default}; padding-bottom: 3px; margin-bottom: 6px; }
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; align-items: start; }
.panel { border: 1px solid ${LIGHT_PALETTE.border.default}; border-radius: 6px; padding: 8px; background: ${LIGHT_PALETTE.surface.surface}; }
.merton-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; }
.merton-cell { border: 1px solid ${LIGHT_PALETTE.border.default}; border-radius: 4px; padding: 5px 6px; background: ${LIGHT_PALETTE.surface.surfaceMuted}; }
table { width: 100%; border-collapse: collapse; font-size: 10px; }
th { text-align: left; font-size: 9px; color: ${LIGHT_PALETTE.ink.muted}; border-bottom: 1px solid ${LIGHT_PALETTE.border.strong}; padding: 4px 6px; background: ${LIGHT_PALETTE.surface.surfaceMuted}; }
th.num { text-align: right; }
td { padding: 4px 6px; border-bottom: 1px solid ${LIGHT_PALETTE.border.default}; color: ${LIGHT_PALETTE.ink.primary}; }
td.muted { color: ${LIGHT_PALETTE.ink.muted}; }
.tt99-banner { border: 1px solid ${LIGHT_PALETTE.risk.mid}; background: ${LIGHT_PALETTE.risk.midSoft}; color: ${LIGHT_PALETTE.risk.mid}; border-radius: 5px; padding: 6px 8px; font-size: 9.5px; margin-bottom: 8px; }
.ok-box { border: 1px solid ${LIGHT_PALETTE.risk.low}; background: ${LIGHT_PALETTE.risk.lowSoft}; color: ${LIGHT_PALETTE.risk.low}; border-radius: 5px; padding: 6px 8px; font-size: 9.5px; font-weight: 600; }
.muted-box { border: 1px solid ${LIGHT_PALETTE.border.default}; background: ${LIGHT_PALETTE.surface.surfaceMuted}; color: ${LIGHT_PALETTE.ink.muted}; border-radius: 5px; padding: 8px; font-size: 9.5px; }
.muted-note { color: ${LIGHT_PALETTE.ink.muted}; font-size: 9.5px; margin-top: 4px; }
.flag-item { border: 1px solid ${LIGHT_PALETTE.border.default}; border-radius: 4px; padding: 5px 7px; margin-bottom: 4px; background: ${LIGHT_PALETTE.surface.canvas}; font-size: 9.5px; }
.flag-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.sev-badge { font-size: 8px; font-weight: 700; padding: 1px 5px; border-radius: 3px; white-space: nowrap; }
.sev-high { background: ${LIGHT_PALETTE.risk.highSoft}; color: ${LIGHT_PALETTE.risk.high}; }
.sev-mid { background: ${LIGHT_PALETTE.risk.midSoft}; color: ${LIGHT_PALETTE.risk.mid}; }
.sev-low { background: ${LIGHT_PALETTE.surface.surfaceMuted}; color: ${LIGHT_PALETTE.ink.muted}; }
.exchange-pill { border: 1px solid ${LIGHT_PALETTE.border.strong}; background: ${LIGHT_PALETTE.surface.surfaceMuted}; color: ${LIGHT_PALETTE.ink.muted}; padding: 1px 6px; border-radius: 4px; font-weight: 700; font-size: 10px; }
.shap-narrative { margin: 6px 0 0 14px; padding: 0; font-size: 8.8px; color: ${LIGHT_PALETTE.ink.muted}; line-height: 1.4; }
.shap-narrative li { margin-bottom: 2px; }
.flag-desc { color: ${LIGHT_PALETTE.ink.muted}; font-size: 9px; margin-top: 2px; }
.footer { border-top: 1px solid ${LIGHT_PALETTE.border.strong}; padding-top: 7px; margin-top: 10px; font-size: 8.8px; color: ${LIGHT_PALETTE.ink.muted}; }
.footer-top { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
</style>
</head>
<body>
<div class="page">
  <header class="masthead">
    <div>
      <div class="title-row">
        <span class="ticker-pill mono">${tickerText}</span>
        ${cleanExchange ? `<span class="exchange-pill mono">${escapeHtml(cleanExchange)}</span>` : ""}
        <h1 class="company-name">${companyName}</h1>
      </div>
      <div class="sub-meta">${cleanSector ? `${cleanSector} · ` : ""}Hồ sơ phân tích định lượng (A4) · ${escapeHtml(scopeLabel)} · Kỳ ${escapeHtml(periodLabel)}${profile.latest_taxonomy_version ? ` · ${escapeHtml(formatTaxonomyLabelVi(profile.latest_taxonomy_version))}` : ""}${profile.snapshot_id ? ` · Bản phát hành ${escapeHtml(profile.snapshot_id.slice(0, 12))}` : ""}</div>
    </div>
    <div class="risk-box">
      <span class="risk-pill mono">${escapeHtml(riskMeta.code)} · ${escapeHtml(riskMeta.label)}</span>
      <span class="risk-legal">${escapeHtml(RISK_TIER_LEGAL_LABEL_VI)}</span>
    </div>
  </header>

  ${tt99BannerHtml}

  <section class="kpi-grid" aria-label="Tổng hợp chỉ số rủi ro">
    <div class="kpi-card">
      <div class="kpi-label">Xác suất kiệt quệ 1Y PD</div>
      <div class="kpi-val mono">${escapeHtml(pdLabel)}</div>
      <div class="kpi-sub">Phân vị ${escapeHtml(formatPercentVi(latestMl?.risk_market_percentile, { alreadyPercent: true, decimals: 0 }))}${riskLiftText ? ` · ${escapeHtml(riskLiftText)}` : ""}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Altman Z″ (EM)</div>
      <div class="kpi-val mono">${escapeHtml(zLabel)}</div>
      <div class="kpi-sub">${escapeHtml(altmanZone)}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Piotroski F-Score</div>
      <div class="kpi-val mono">${escapeHtml(fLabel)}</div>
      <div class="kpi-sub">9 tiêu chí sức khỏe</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Beneish M-Score</div>
      <div class="kpi-val mono">${escapeHtml(mLabel)}</div>
      <div class="kpi-sub">${escapeHtml(beneishMeta.label)}</div>
    </div>
  </section>

  <section class="section">
    <div class="section-title">1. Tín hiệu Thị trường &amp; Khoảng cách Vỡ nợ Merton DTD</div>
    <div class="merton-grid">
      <div class="merton-cell"><div class="kpi-label">Merton DTD</div><div class="kpi-val mono">${escapeHtml(mertonDtd !== null ? `${formatNumberVi(mertonDtd, 2)} σ` : "—")}</div><div class="kpi-sub">${escapeHtml(dtdFlagText)}</div></div>
      <div class="merton-cell"><div class="kpi-label">EDF 1 năm</div><div class="kpi-val mono">${escapeHtml(formatPercentVi(naiveEdf, { decimals: 2 }))}</div><div class="kpi-sub">Biến động ${escapeHtml(formatPercentVi(eqVol, { decimals: 1 }))}</div></div>
      <div class="merton-cell"><div class="kpi-label">Vốn hóa PIT</div><div class="kpi-val mono">${escapeHtml(formatVndBillionsVi(mcapVnd, { withUnit: true }))}</div><div class="kpi-sub">${closeRaw !== null ? `Giá ${escapeHtml(formatVndPerShareVi(closeRaw))} · ` : ""}${escapeHtml(formatDateVi(mertonPoint?.trade_date ?? marketOverlay?.as_of))}</div></div>
      <div class="merton-cell"><div class="kpi-label">P/E (TTM)</div><div class="kpi-val mono">${escapeHtml(formatRatioByTypeVi(peTtm, "MULTIPLE"))}</div><div class="kpi-sub">Theo ngày công bố</div></div>
      <div class="merton-cell"><div class="kpi-label">P/B</div><div class="kpi-val mono">${escapeHtml(formatMarketPbValueVi(pbRatio, mertonPoint?.pb_flag))}</div><div class="kpi-sub">Giá EOD</div></div>
    </div>
  </section>

  <section class="section two-col">
    <div class="panel">
      <div class="section-title">2. Giải trình SHAP (Log-odds)</div>
      ${buildShapSvgHtml(profile, activePeriodEnd)}
      ${shapNarrativeHtml}
    </div>
    <div class="panel">
      <div class="section-title">3. Radar 5 Trụ cột vs Ngành</div>
      ${buildRadarSvgHtml(benchmarks)}
    </div>
  </section>

  <section class="section two-col">
    <div class="panel">
      <div class="section-title">4. Tỷ số Trọng yếu vs Trung vị Ngành</div>
      ${
        ratioRowsHtml.length === 0
          ? `<div class="muted-box">Chưa có dữ liệu so sánh trung vị ngành cho kỳ đang chọn.</div>`
          : `<table><thead><tr><th>Chỉ tiêu</th><th class="num">DN</th><th class="num">TV ngành</th><th class="num">Phân vị</th></tr></thead><tbody>${ratioRowsHtml.join("")}</tbody></table>`
      }
    </div>
    <div class="panel">
      <div class="section-title">5. Cờ đỏ Kế toán &amp; Kiểm định BCTC</div>
      ${redFlagsHtml}
      <div class="muted-note">Hồ sơ: ${escapeHtml(sanitizeFilingReference(latestFiling?.filing_id, periodLabel))} · ${escapeHtml(auditSummaryText)} · ${escapeHtml(formatSourceProviderLabelVi(latestFiling?.source_provider))}</div>
      ${revisionNoteHtml}
    </div>
  </section>

  <footer class="footer">
    <div class="footer-top">
      <span>Ngày công bố: <strong>${escapeHtml(formatDateVi(latestFiling?.published_at ?? activePeriodEnd))}</strong> · Mô hình: <span class="mono">${safeHtmlText(latestMl?.model_version, "v2")}</span></span>
      <span>${escapeHtml(COMPLIANCE_LAW_REFERENCES_VI.join(" · "))}</span>
    </div>
    <div>${escapeHtml(COMPLIANCE_DISCLAIMER_VI)}</div>
  </footer>
</div>
</body>
</html>`;
}
