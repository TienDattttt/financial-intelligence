import type {
  AbstentionItem,
  AtomicClaim,
  CertifiedForensicDossier,
  InterruptPayload,
  PdfForensicExtract,
  ProposedOpsEscalation,
  StressOverrideParams,
} from "@/api/queries/forensic-agent-types";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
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
    claims: Array.isArray(raw.claims) ? (raw.claims as AtomicClaim[]) : [],
    abstentions: Array.isArray(raw.abstentions) ? (raw.abstentions as AbstentionItem[]) : [],
    recommended_checks_vi: Array.isArray(raw.recommended_checks_vi)
      ? raw.recommended_checks_vi.filter((v): v is string => typeof v === "string")
      : [],
    tt99_bridge: isRecord(raw.tt99_bridge) ? raw.tt99_bridge : null,
    reverse_stress_summary: isRecord(raw.reverse_stress_summary) ? raw.reverse_stress_summary : null,
    human_stress_result: isRecord(raw.human_stress_result) ? raw.human_stress_result : null,
    pdf_extract: isRecord(raw.pdf_extract) ? (raw.pdf_extract as unknown as PdfForensicExtract) : null,
    proposed_ops_escalation: isRecord(raw.proposed_ops_escalation)
      ? (raw.proposed_ops_escalation as unknown as ProposedOpsEscalation)
      : null,
    compliance_disclaimer_vi:
      typeof raw.compliance_disclaimer_vi === "string" ? raw.compliance_disclaimer_vi : undefined,
  };
}

export function parseInterruptPayload(raw: unknown): InterruptPayload | null {
  if (!isRecord(raw) || typeof raw.preliminary_summary_vi !== "string") {
    return null;
  }
  const shocks = isRecord(raw.proposed_stress_shocks) ? raw.proposed_stress_shocks : {};
  const num = (k: string): number => (typeof shocks[k] === "number" ? (shocks[k] as number) : 0);
  return {
    preliminary_summary_vi: raw.preliminary_summary_vi,
    claims: Array.isArray(raw.claims) ? (raw.claims as AtomicClaim[]) : [],
    abstentions: Array.isArray(raw.abstentions) ? (raw.abstentions as AbstentionItem[]) : [],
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
    proposed_ops_escalation: isRecord(raw.proposed_ops_escalation)
      ? (raw.proposed_ops_escalation as unknown as ProposedOpsEscalation)
      : null,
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
