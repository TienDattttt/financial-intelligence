import type {
  AbstentionItem,
  AtomicClaim,
  CertifiedForensicDossier,
  ClaimCategory,
  ClaimUnit,
  EscalationCategory,
  InterruptPayload,
  PdfExtractionMode,
  PdfForensicExtract,
  PdfForensicQuote,
  ProposedOpsEscalation,
  StressOverrideParams,
} from "@/api/queries/forensic-agent-types";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const CLAIM_CATEGORIES: ReadonlySet<ClaimCategory> = new Set([
  "NUMERIC_RATIO",
  "TT99_RECLASSIFICATION",
  "ML_SHAP_DRIVER",
  "DISCLOSURE_EVENT",
  "STRESS_THRESHOLD",
  "PDF_MANAGEMENT_CLAIM",
]);

const CLAIM_UNITS: ReadonlySet<ClaimUnit> = new Set([
  "RATIO",
  "PCT",
  "PP",
  "VND",
  "BPS",
  "COUNT",
  "DAYS",
  "NONE",
]);

const ESCALATION_CATEGORIES: ReadonlySet<EscalationCategory> = new Set([
  "TT99_DISTORTION",
  "PDF_CONTRADICTION",
  "FILING_ANOMALY",
  "REGULATORY_ESCALATION",
]);

const PDF_MODES: ReadonlySet<PdfExtractionMode> = new Set([
  "TEXT",
  "VISION_FALLBACK",
  "HTML_TEXT_FALLBACK",
]);

function parseAtomicClaims(raw: unknown): AtomicClaim[] {
  if (!Array.isArray(raw)) return [];
  const out: AtomicClaim[] = [];
  for (const item of raw) {
    if (!isRecord(item)) continue;
    if (
      typeof item.claim_id !== "string" ||
      !item.claim_id.trim() ||
      typeof item.statement_vi !== "string" ||
      !item.statement_vi.trim() ||
      typeof item.evidence_ref !== "string" ||
      !item.evidence_ref.trim() ||
      typeof item.category !== "string" ||
      !CLAIM_CATEGORIES.has(item.category as ClaimCategory)
    ) {
      continue;
    }
    const unit: ClaimUnit =
      typeof item.unit === "string" && CLAIM_UNITS.has(item.unit as ClaimUnit)
        ? (item.unit as ClaimUnit)
        : "NONE";
    out.push({
      claim_id: item.claim_id,
      category: item.category as ClaimCategory,
      statement_vi: item.statement_vi,
      metric_key: typeof item.metric_key === "string" ? item.metric_key : null,
      claimed_value:
        typeof item.claimed_value === "number" && Number.isFinite(item.claimed_value)
          ? item.claimed_value
          : null,
      unit,
      evidence_ref: item.evidence_ref,
      exact_quote_vi: typeof item.exact_quote_vi === "string" ? item.exact_quote_vi : null,
      filing_ids: Array.isArray(item.filing_ids)
        ? item.filing_ids.filter((v): v is string => typeof v === "string")
        : [],
      as_of_date: typeof item.as_of_date === "string" ? item.as_of_date : null,
      status: item.status === "ABSTAIN" ? "ABSTAIN" : "PROPOSED",
    });
  }
  return out;
}

function parseAbstentions(raw: unknown): AbstentionItem[] {
  if (!Array.isArray(raw)) return [];
  const out: AbstentionItem[] = [];
  for (const item of raw) {
    if (!isRecord(item)) continue;
    if (
      typeof item.domain !== "string" ||
      !item.domain.trim() ||
      typeof item.reason_code !== "string" ||
      !item.reason_code.trim() ||
      typeof item.detail_vi !== "string"
    ) {
      continue;
    }
    out.push({
      domain: item.domain,
      reason_code: item.reason_code,
      detail_vi: item.detail_vi,
    });
  }
  return out;
}

function parsePdfExtract(raw: unknown): PdfForensicExtract | null {
  if (!isRecord(raw)) return null;
  if (
    typeof raw.pdf_sha256 !== "string" ||
    !raw.pdf_sha256.trim() ||
    typeof raw.doc_type !== "string" ||
    !raw.doc_type.trim() ||
    typeof raw.source_url !== "string" ||
    !raw.source_url.trim()
  ) {
    return null;
  }
  const mode: PdfExtractionMode =
    typeof raw.extraction_mode === "string" && PDF_MODES.has(raw.extraction_mode as PdfExtractionMode)
      ? (raw.extraction_mode as PdfExtractionMode)
      : "TEXT";
  const quotes: PdfForensicQuote[] = [];
  if (Array.isArray(raw.quotes)) {
    for (const q of raw.quotes) {
      if (!isRecord(q)) continue;
      if (
        typeof q.page_number !== "number" ||
        !Number.isInteger(q.page_number) ||
        q.page_number < 1 ||
        typeof q.exact_quote_vi !== "string" ||
        !q.exact_quote_vi.trim()
      ) {
        continue;
      }
      quotes.push({
        page_number: q.page_number,
        exact_quote_vi: q.exact_quote_vi,
        topic: typeof q.topic === "string" ? q.topic : "",
        contradicts_numeric_ledger: Boolean(q.contradicts_numeric_ledger),
      });
    }
  }
  return {
    pdf_sha256: raw.pdf_sha256,
    doc_type: raw.doc_type,
    source_url: raw.source_url,
    extraction_mode: mode,
    routed_pages: Array.isArray(raw.routed_pages)
      ? raw.routed_pages.filter((p): p is number => typeof p === "number" && Number.isInteger(p))
      : [],
    pii_redactions_count:
      typeof raw.pii_redactions_count === "number" && Number.isFinite(raw.pii_redactions_count)
        ? Math.max(0, Math.trunc(raw.pii_redactions_count))
        : 0,
    management_explanations_vi: Array.isArray(raw.management_explanations_vi)
      ? raw.management_explanations_vi.filter((v): v is string => typeof v === "string")
      : [],
    quotes,
    abstention_reason: typeof raw.abstention_reason === "string" ? raw.abstention_reason : null,
  };
}

function parseProposedEscalation(raw: unknown): ProposedOpsEscalation | null {
  if (!isRecord(raw)) return null;
  if (
    typeof raw.category !== "string" ||
    !ESCALATION_CATEGORIES.has(raw.category as EscalationCategory) ||
    typeof raw.summary_vi !== "string" ||
    !raw.summary_vi.trim()
  ) {
    return null;
  }
  return {
    category: raw.category as EscalationCategory,
    summary_vi: raw.summary_vi,
    evidence_refs: Array.isArray(raw.evidence_refs)
      ? raw.evidence_refs.filter((v): v is string => typeof v === "string")
      : [],
  };
}

export function parseCertifiedDossier(raw: unknown): CertifiedForensicDossier | null {
  if (!isRecord(raw) || typeof raw.executive_summary_vi !== "string") {
    return null;
  }
  const vs = raw.verifier_status;
  const verifierStatus =
    vs === "CERTIFIED" || vs === "REPAIRED_CERTIFIED" || vs === "ABSTAINED" || vs === "REJECTED"
      ? vs
      : "ABSTAINED";
  return {
    ticker: typeof raw.ticker === "string" ? raw.ticker : "",
    snapshot_id: typeof raw.snapshot_id === "string" ? raw.snapshot_id : "",
    as_of_date: typeof raw.as_of_date === "string" ? raw.as_of_date : "",
    execution_mode: raw.execution_mode === "DETERMINISTIC_ONLY" ? "DETERMINISTIC_ONLY" : "LLM_CERTIFIED",
    verifier_status: verifierStatus,
    compliance_passed: Boolean(raw.compliance_passed),
    executive_summary_vi: raw.executive_summary_vi,
    tt99_assessment_vi: typeof raw.tt99_assessment_vi === "string" ? raw.tt99_assessment_vi : null,
    claims: parseAtomicClaims(raw.claims),
    abstentions: parseAbstentions(raw.abstentions),
    recommended_checks_vi: Array.isArray(raw.recommended_checks_vi)
      ? raw.recommended_checks_vi.filter((v): v is string => typeof v === "string")
      : [],
    tt99_bridge: isRecord(raw.tt99_bridge) ? raw.tt99_bridge : null,
    reverse_stress_summary: isRecord(raw.reverse_stress_summary) ? raw.reverse_stress_summary : null,
    human_stress_result: isRecord(raw.human_stress_result) ? raw.human_stress_result : null,
    pdf_extract: parsePdfExtract(raw.pdf_extract),
    proposed_ops_escalation: parseProposedEscalation(raw.proposed_ops_escalation),
    compliance_disclaimer_vi:
      typeof raw.compliance_disclaimer_vi === "string" ? raw.compliance_disclaimer_vi : undefined,
  };
}

export function parseInterruptPayload(raw: unknown): InterruptPayload | null {
  if (!isRecord(raw) || typeof raw.preliminary_summary_vi !== "string") {
    return null;
  }
  const shocks = isRecord(raw.proposed_stress_shocks) ? raw.proposed_stress_shocks : {};
  const num = (k: string): number =>
    typeof shocks[k] === "number" && Number.isFinite(shocks[k] as number) ? (shocks[k] as number) : 0;
  return {
    preliminary_summary_vi: raw.preliminary_summary_vi,
    claims: parseAtomicClaims(raw.claims),
    abstentions: parseAbstentions(raw.abstentions),
    proposed_stress_shocks: {
      scenario_name:
        typeof shocks.scenario_name === "string" && shocks.scenario_name.trim()
          ? shocks.scenario_name
          : "HITL Stress Override",
      revenue_shock_pct: num("revenue_shock_pct"),
      gross_margin_shock_pp: num("gross_margin_shock_pp"),
      interest_rate_shock_bps: num("interest_rate_shock_bps"),
      dso_shock_days: num("dso_shock_days"),
      dio_shock_days: num("dio_shock_days"),
      fx_depreciation_pct: num("fx_depreciation_pct"),
    },
    proposed_ops_escalation: parseProposedEscalation(raw.proposed_ops_escalation),
    awaiting_human_expires_at:
      typeof raw.awaiting_human_expires_at === "string" ? raw.awaiting_human_expires_at : null,
  };
}

export function decimalToPercentInput(decimalValue: number | null | undefined): string {
  if (typeof decimalValue !== "number" || !Number.isFinite(decimalValue)) return "0";
  return String(Math.round(decimalValue * 10_000) / 100);
}

export function parseNumericInput(raw: string): number | null {
  const normalized = raw.replace(",", ".").replace(/\u2212/g, "-").trim();
  if (!normalized) return null;
  const parsed = Number(normalized);
  return Number.isFinite(parsed) ? parsed : null;
}

export function validateStressInputs(inputs: {
  readonly revenuePctText: string;
  readonly grossMarginPpText: string;
  readonly interestRateBpsText: string;
  readonly baseShocks?: StressOverrideParams | null;
}):
  | { readonly ok: true; readonly params: StressOverrideParams }
  | { readonly ok: false; readonly errors: { rev?: string; gm?: string; rate?: string } } {
  const errors: { rev?: string; gm?: string; rate?: string } = {};
  const revPct = parseNumericInput(inputs.revenuePctText);
  const gmPp = parseNumericInput(inputs.grossMarginPpText);
  const rateBps = parseNumericInput(inputs.interestRateBpsText);

  if (revPct === null || revPct < -80 || revPct > 50) {
    errors.rev = "Nhập giá trị từ −80% đến +50%.";
  }
  if (gmPp === null || gmPp < -50 || gmPp > 20) {
    errors.gm = "Nhập giá trị từ −50 đến +20 điểm %.";
  }
  if (rateBps === null || rateBps < -500 || rateBps > 1500) {
    errors.rate = "Nhập giá trị từ −500 đến +1.500 bps.";
  }
  if (errors.rev || errors.gm || errors.rate) {
    return { ok: false, errors };
  }

  return {
    ok: true,
    params: {
      scenario_name: inputs.baseShocks?.scenario_name ?? "HITL Stress Override",
      revenue_shock_pct: Math.round((revPct as number) * 10_000) / 1_000_000,
      gross_margin_shock_pp: Math.round((gmPp as number) * 10_000) / 1_000_000,
      interest_rate_shock_bps: Math.round((rateBps as number) * 100) / 100,
      dso_shock_days: inputs.baseShocks?.dso_shock_days ?? 0,
      dio_shock_days: inputs.baseShocks?.dio_shock_days ?? 0,
      fx_depreciation_pct: inputs.baseShocks?.fx_depreciation_pct ?? 0,
    },
  };
}
