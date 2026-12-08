import type { components } from "@/types/api.generated";

type Schemas = components["schemas"];

export type UserRole = Schemas["UserRole"];
export type CreateInvestigationRequest = Schemas["CreateInvestigationRequest"];
export type CreateInvestigationResponse = Schemas["CreateInvestigationResponse"];
export type InvestigationDetailResponse = Schemas["InvestigationDetailResponse"];
export type InvestigationListResponse = Schemas["InvestigationListResponse"];
export type InvestigationSummaryItem = Schemas["InvestigationSummaryItem"];
export type InvestigationStepItem = Schemas["InvestigationStepItem"];
export type TokenUsageSummary = Schemas["TokenUsageSummary"];
export type ResumeInvestigationRequest = Schemas["ResumeInvestigationRequest"];
export type ResumeInvestigationResponse = Schemas["ResumeInvestigationResponse"];
export type StressOverrideParams = Schemas["StressOverrideParams"];
export type OpsEscalationItem = Schemas["OpsEscalationItem"];
export type OpsEscalationListResponse = Schemas["OpsEscalationListResponse"];
export type PatchEscalationRequest = Schemas["PatchEscalationRequest"];

export type RunStatus = InvestigationDetailResponse["status"];
export type TriggerType = InvestigationDetailResponse["trigger_type"];
export type ExecutionMode = InvestigationDetailResponse["execution_mode"];
export type VerifierStatus = NonNullable<InvestigationDetailResponse["verifier_status"]>;
export type HumanResumeAction = ResumeInvestigationRequest["action"];
export type EscalationCategory = OpsEscalationItem["category"];
export type EscalationStatus = OpsEscalationItem["status"];
export type EscalationPatchStatus = PatchEscalationRequest["status"];

export type ClaimCategory =
  | "NUMERIC_RATIO"
  | "TT99_RECLASSIFICATION"
  | "ML_SHAP_DRIVER"
  | "DISCLOSURE_EVENT"
  | "STRESS_THRESHOLD"
  | "PDF_MANAGEMENT_CLAIM";

export type ClaimUnit = "RATIO" | "PCT" | "PP" | "VND" | "BPS" | "COUNT" | "DAYS" | "NONE";
export type ClaimStatus = "PROPOSED" | "ABSTAIN";
export type PdfExtractionMode = "TEXT" | "VISION_FALLBACK" | "HTML_TEXT_FALLBACK";

export interface AtomicClaim {
  readonly claim_id: string;
  readonly category: ClaimCategory;
  readonly statement_vi: string;
  readonly metric_key?: string | null;
  readonly claimed_value?: number | null;
  readonly unit: ClaimUnit;
  readonly evidence_ref: string;
  readonly exact_quote_vi?: string | null;
  readonly filing_ids: readonly string[];
  readonly as_of_date?: string | null;
  readonly status: ClaimStatus;
}

export interface AbstentionItem {
  readonly domain: string;
  readonly reason_code: string;
  readonly detail_vi: string;
}

export interface PdfForensicQuote {
  readonly page_number: number;
  readonly exact_quote_vi: string;
  readonly topic: string;
  readonly contradicts_numeric_ledger: boolean;
}

export interface PdfForensicExtract {
  readonly pdf_sha256: string;
  readonly doc_type: string;
  readonly source_url: string;
  readonly extraction_mode: PdfExtractionMode;
  readonly routed_pages: readonly number[];
  readonly pii_redactions_count: number;
  readonly management_explanations_vi: readonly string[];
  readonly quotes: readonly PdfForensicQuote[];
  readonly abstention_reason?: string | null;
}

export interface ProposedOpsEscalation {
  readonly category: EscalationCategory;
  readonly summary_vi: string;
  readonly evidence_refs: readonly string[];
}

export interface CertifiedForensicDossier {
  readonly ticker: string;
  readonly snapshot_id: string;
  readonly as_of_date: string;
  readonly execution_mode: ExecutionMode;
  readonly verifier_status: VerifierStatus;
  readonly compliance_passed: boolean;
  readonly executive_summary_vi: string;
  readonly tt99_assessment_vi?: string | null;
  readonly claims: readonly AtomicClaim[];
  readonly abstentions: readonly AbstentionItem[];
  readonly recommended_checks_vi: readonly string[];
  readonly tt99_bridge?: Readonly<Record<string, unknown>> | null;
  readonly reverse_stress_summary?: Readonly<Record<string, unknown>> | null;
  readonly human_stress_result?: Readonly<Record<string, unknown>> | null;
  readonly pdf_extract?: PdfForensicExtract | null;
  readonly proposed_ops_escalation?: ProposedOpsEscalation | null;
  readonly compliance_disclaimer_vi?: string;
}

export interface InterruptPayload {
  readonly preliminary_summary_vi: string;
  readonly claims: readonly AtomicClaim[];
  readonly abstentions: readonly AbstentionItem[];
  readonly proposed_stress_shocks: StressOverrideParams;
  readonly proposed_ops_escalation?: ProposedOpsEscalation | null;
  readonly awaiting_human_expires_at?: string | null;
  readonly compliance_disclaimer_vi?: string;
}

export interface ListInvestigationsParams {
  readonly ticker?: string | null;
  readonly status?: RunStatus | null;
  readonly triggerType?: TriggerType | null;
  readonly runSnapshotId?: string | null;
  readonly triggerEventId?: string | null;
  readonly limit?: number;
  readonly offset?: number;
}

export interface ListEscalationsParams {
  readonly status?: EscalationStatus | null;
  readonly ticker?: string | null;
  readonly limit?: number;
  readonly offset?: number;
}
