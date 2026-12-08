/**
 * Runtime Zod v4 schemas mirroring ``src/finintel/agents/schemas.py`` (V4 wire contract).
 */
import { z } from "zod";
import { COMPLIANCE_DISCLAIMER_VI } from "@/lib/compliance";

export const TriggerTypeSchema = z.enum(["ALERT_EVENT", "ON_DEMAND"]);
export const ExecutionModeSchema = z.enum(["LLM_CERTIFIED", "DETERMINISTIC_ONLY"]);
export const RunStatusSchema = z.enum([
  "PENDING", "RUNNING", "AWAITING_HUMAN", "RESUME_PENDING",
  "COMPLETED", "ABSTAINED", "FAILED", "CANCELLED",
]);
export const VerifierStatusSchema = z.enum([
  "CERTIFIED", "REPAIRED_CERTIFIED", "ABSTAINED", "REJECTED",
]);
export const ClaimCategorySchema = z.enum([
  "NUMERIC_RATIO", "TT99_RECLASSIFICATION", "ML_SHAP_DRIVER",
  "DISCLOSURE_EVENT", "STRESS_THRESHOLD", "PDF_MANAGEMENT_CLAIM",
]);
export const ClaimUnitSchema = z.enum([
  "RATIO", "PCT", "PP", "VND", "BPS", "COUNT", "DAYS", "NONE",
]);
export const ClaimStatusSchema = z.enum(["PROPOSED", "ABSTAIN"]);
export const HumanResumeActionSchema = z.enum([
  "APPROVE", "ADJUST_STRESS", "CANCEL",
]);
export const EscalationCategorySchema = z.enum([
  "TT99_DISTORTION", "PDF_CONTRADICTION", "FILING_ANOMALY", "REGULATORY_ESCALATION",
]);
export const EscalationStatusSchema = z.enum(["OPEN", "ACKNOWLEDGED", "CLOSED"]);
export const EscalationPatchStatusSchema = z.enum(["ACKNOWLEDGED", "CLOSED"]);
export const PdfExtractionModeSchema = z.enum([
  "TEXT", "VISION_FALLBACK", "HTML_TEXT_FALLBACK",
]);
export const AgentErrorCodeSchema = z.enum([
  "SNAPSHOT_EXPIRED", "DAILY_BUDGET_EXCEEDED", "MONTHLY_BUDGET_EXCEEDED",
  "USER_QUOTA_EXCEEDED", "TICKER_COOLDOWN", "RUN_NOT_AWAITING_HUMAN",
  "IDEMPOTENCY_CONFLICT", "ROLE_FORBIDDEN", "EVENT_TICKER_MISMATCH",
  "LEASE_EXHAUSTED", "HITL_TIMEOUT", "TICKER_NOT_FOUND", "RUN_NOT_FOUND",
  "ESCALATION_NOT_FOUND", "FORCE_REFRESH_ACTIVE_RUN",
  "COMPLIANCE_VIOLATION", "SERVICE_UNAVAILABLE",
]);

export const AtomicClaimSchema = z.object({
  claim_id: z.string().min(1),
  category: ClaimCategorySchema,
  statement_vi: z.string().min(1),
  metric_key: z.string().nullable().optional().default(null),
  claimed_value: z.number().finite().nullable().optional().default(null),
  unit: ClaimUnitSchema.optional().default("NONE"),
  evidence_ref: z.string().min(1),
  exact_quote_vi: z.string().nullable().optional().default(null),
  filing_ids: z.array(z.string()).optional().default([]),
  as_of_date: z.string().nullable().optional().default(null),
  status: ClaimStatusSchema.optional().default("PROPOSED"),
});

export const AbstentionItemSchema = z.object({
  domain: z.string().min(1),
  reason_code: z.string().min(1),
  detail_vi: z.string().min(1),
});

export const PdfForensicQuoteSchema = z.object({
  page_number: z.number().int().min(1),
  exact_quote_vi: z.string().min(1),
  topic: z.string().min(1),
  contradicts_numeric_ledger: z.boolean().optional().default(false),
});

export const PdfForensicExtractSchema = z.object({
  pdf_sha256: z.string().min(1),
  doc_type: z.string().min(1),
  source_url: z.string().min(1),
  extraction_mode: PdfExtractionModeSchema,
  routed_pages: z.array(z.number().int()).optional().default([]),
  pii_redactions_count: z.number().int().min(0).optional().default(0),
  management_explanations_vi: z.array(z.string()).optional().default([]),
  quotes: z.array(PdfForensicQuoteSchema).optional().default([]),
  abstention_reason: z.string().nullable().optional().default(null),
});

export const ProposedOpsEscalationSchema = z.object({
  category: EscalationCategorySchema,
  summary_vi: z.string().min(1),
  evidence_refs: z.array(z.string()).optional().default([]),
});

export const StressOverrideParamsSchema = z.object({
  scenario_name: z.string().trim().min(1).max(120).default("HITL Stress Override"),
  revenue_shock_pct: z.number().finite().min(-0.8).max(0.5).default(0),
  gross_margin_shock_pp: z.number().finite().min(-0.5).max(0.2).default(0),
  interest_rate_shock_bps: z.number().finite().min(-500).max(1500).default(0),
  dso_shock_days: z.number().finite().min(-90).max(180).default(0),
  dio_shock_days: z.number().finite().min(-90).max(180).default(0),
  fx_depreciation_pct: z.number().finite().min(-0.3).max(0.5).default(0),
});

export const CertifiedForensicDossierSchema = z.object({
  ticker: z.string(),
  snapshot_id: z.string(),
  as_of_date: z.string(),
  execution_mode: ExecutionModeSchema,
  verifier_status: VerifierStatusSchema,
  compliance_passed: z.boolean(),
  executive_summary_vi: z.string(),
  tt99_assessment_vi: z.string().nullable().optional().default(null),
  claims: z.array(AtomicClaimSchema).optional().default([]),
  abstentions: z.array(AbstentionItemSchema).optional().default([]),
  recommended_checks_vi: z.array(z.string()).optional().default([]),
  tt99_bridge: z.record(z.string(), z.unknown()).nullable().optional().default(null),
  reverse_stress_summary: z.record(z.string(), z.unknown()).nullable().optional().default(null),
  human_stress_result: z.record(z.string(), z.unknown()).nullable().optional().default(null),
  pdf_extract: PdfForensicExtractSchema.nullable().optional().default(null),
  proposed_ops_escalation: ProposedOpsEscalationSchema.nullable().optional().default(null),
  compliance_disclaimer_vi: z.string().optional().default(COMPLIANCE_DISCLAIMER_VI),
});

export const InterruptPayloadSchema = z.object({
  preliminary_summary_vi: z.string(),
  claims: z.array(AtomicClaimSchema).optional().default([]),
  abstentions: z.array(AbstentionItemSchema).optional().default([]),
  proposed_stress_shocks: StressOverrideParamsSchema,
  proposed_ops_escalation: ProposedOpsEscalationSchema.nullable().optional().default(null),
  awaiting_human_expires_at: z.string().nullable().optional().default(null),
  compliance_disclaimer_vi: z.string().optional().default(COMPLIANCE_DISCLAIMER_VI),
});

export const CreateInvestigationResponseSchema = z.object({
  run_id: z.string(),
  ticker: z.string(),
  snapshot_id: z.string(),
  as_of_date: z.string(),
  status: RunStatusSchema,
  execution_mode: ExecutionModeSchema,
  cached: z.boolean().optional().default(false),
  trigger_type: TriggerTypeSchema.optional().default("ON_DEMAND"),
  created_at: z.string(),
});

export const InvestigationStepItemSchema = z.object({
  step_id: z.string(),
  step_index: z.number().int(),
  node_name: z.string(),
  tool_name: z.string().nullable().optional().default(null),
  result_sha256: z.string(),
  result_summary: z.record(z.string(), z.unknown()).optional().default({}),
  latency_ms: z.number().int().optional().default(0),
  created_at: z.string(),
});

export const TokenUsageSummarySchema = z.object({
  model_id: z.string().nullable().optional().default(null),
  prompt_version: z.string(),
  input_tokens: z.number().int().optional().default(0),
  output_tokens: z.number().int().optional().default(0),
  estimated_cost_usd: z.number().optional().default(0),
  elapsed_ms: z.number().int().nullable().optional().default(null),
});

export const InvestigationDetailResponseSchema = z.object({
  run_id: z.string(),
  ticker: z.string(),
  snapshot_id: z.string(),
  as_of_date: z.string(),
  trigger_type: TriggerTypeSchema,
  trigger_event_id: z.string().nullable().optional().default(null),
  trigger_event_ids: z.array(z.string()).optional().default([]),
  include_pdf: z.boolean(),
  hitl_enabled: z.boolean(),
  execution_mode: ExecutionModeSchema,
  status: RunStatusSchema,
  attempt_count: z.number().int().optional().default(0),
  max_attempts: z.number().int().optional().default(3),
  awaiting_human_expires_at: z.string().nullable().optional().default(null),
  interrupt_payload: z.record(z.string(), z.unknown()).nullable().optional().default(null),
  dossier: z.record(z.string(), z.unknown()).nullable().optional().default(null),
  steps: z.array(InvestigationStepItemSchema).optional().default([]),
  token_usage: TokenUsageSummarySchema,
  verifier_status: VerifierStatusSchema.nullable().optional().default(null),
  compliance_passed: z.boolean().nullable().optional().default(null),
  error_code: z.string().nullable().optional().default(null),
  compliance_disclaimer_vi: z.string().optional().default(COMPLIANCE_DISCLAIMER_VI),
  created_at: z.string(),
  updated_at: z.string(),
  completed_at: z.string().nullable().optional().default(null),
});

export const InvestigationSummaryItemSchema = z.object({
  run_id: z.string(),
  ticker: z.string(),
  snapshot_id: z.string(),
  as_of_date: z.string(),
  trigger_type: TriggerTypeSchema,
  trigger_event_id: z.string().nullable().optional().default(null),
  trigger_event_ids: z.array(z.string()).optional().default([]),
  execution_mode: ExecutionModeSchema,
  status: RunStatusSchema,
  verifier_status: VerifierStatusSchema.nullable().optional().default(null),
  compliance_passed: z.boolean().nullable().optional().default(null),
  error_code: z.string().nullable().optional().default(null),
  awaiting_human_expires_at: z.string().nullable().optional().default(null),
  created_at: z.string(),
  updated_at: z.string(),
  completed_at: z.string().nullable().optional().default(null),
});

export const InvestigationListResponseSchema = z.object({
  items: z.array(InvestigationSummaryItemSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

export const ResumeInvestigationResponseSchema = z.object({
  run_id: z.string(),
  status: RunStatusSchema,
  action: HumanResumeActionSchema,
  idempotent_replay: z.boolean().optional().default(false),
  updated_at: z.string(),
  completed_at: z.string().nullable().optional().default(null),
});

export const OpsEscalationItemSchema = z.object({
  escalation_id: z.string(),
  run_id: z.string(),
  ticker: z.string(),
  snapshot_id: z.string(),
  approved_by_user_id: z.string().nullable().optional().default(null),
  approved_by_role: z.string(),
  category: EscalationCategorySchema,
  summary_vi: z.string(),
  evidence_refs: z.array(z.string()).optional().default([]),
  status: EscalationStatusSchema,
  resolution_note: z.string().nullable().optional().default(null),
  resolved_by_user_id: z.string().nullable().optional().default(null),
  created_at: z.string(),
  updated_at: z.string(),
});

export const OpsEscalationListResponseSchema = z.object({
  items: z.array(OpsEscalationItemSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
});

export type TriggerType = z.infer<typeof TriggerTypeSchema>;
export type ExecutionMode = z.infer<typeof ExecutionModeSchema>;
export type RunStatus = z.infer<typeof RunStatusSchema>;
export type VerifierStatus = z.infer<typeof VerifierStatusSchema>;
export type ClaimCategory = z.infer<typeof ClaimCategorySchema>;
export type ClaimUnit = z.infer<typeof ClaimUnitSchema>;
export type HumanResumeAction = z.infer<typeof HumanResumeActionSchema>;
export type EscalationCategory = z.infer<typeof EscalationCategorySchema>;
export type EscalationStatus = z.infer<typeof EscalationStatusSchema>;
export type EscalationPatchStatus = z.infer<typeof EscalationPatchStatusSchema>;
export type AgentErrorCode = z.infer<typeof AgentErrorCodeSchema>;
export type AtomicClaim = z.infer<typeof AtomicClaimSchema>;
export type AbstentionItem = z.infer<typeof AbstentionItemSchema>;
export type PdfForensicQuote = z.infer<typeof PdfForensicQuoteSchema>;
export type PdfForensicExtract = z.infer<typeof PdfForensicExtractSchema>;
export type ProposedOpsEscalation = z.infer<typeof ProposedOpsEscalationSchema>;
export type StressOverrideParams = z.infer<typeof StressOverrideParamsSchema>;
export type CertifiedForensicDossier = z.infer<typeof CertifiedForensicDossierSchema>;
export type InterruptPayload = z.infer<typeof InterruptPayloadSchema>;
export type CreateInvestigationResponse = z.infer<typeof CreateInvestigationResponseSchema>;
export type InvestigationStepItem = z.infer<typeof InvestigationStepItemSchema>;
export type TokenUsageSummary = z.infer<typeof TokenUsageSummarySchema>;
export type InvestigationDetailResponse = z.infer<typeof InvestigationDetailResponseSchema>;
export type InvestigationSummaryItem = z.infer<typeof InvestigationSummaryItemSchema>;
export type InvestigationListResponse = z.infer<typeof InvestigationListResponseSchema>;
export type ResumeInvestigationResponse = z.infer<typeof ResumeInvestigationResponseSchema>;
export type OpsEscalationItem = z.infer<typeof OpsEscalationItemSchema>;
export type OpsEscalationListResponse = z.infer<typeof OpsEscalationListResponseSchema>;

export interface CreateInvestigationInput {
  ticker: string; snapshot_id?: string | null; trigger_event_id?: string | null;
  include_pdf?: boolean; hitl_enabled?: boolean; force_refresh?: boolean; skipPinnedSnapshot?: boolean;
}
export interface ListInvestigationsFilters {
  ticker?: string; status?: RunStatus; trigger_type?: TriggerType;
  run_snapshot_id?: string; trigger_event_id?: string; limit?: number; offset?: number;
}
export interface ResumeInvestigationInput {
  action: HumanResumeAction; stress_overrides?: StressOverrideParams | null; approve_ops_qa_ticket?: boolean;
}
export interface ListEscalationsFilters { status?: EscalationStatus; ticker?: string; limit?: number; offset?: number; }
export interface PatchEscalationInput { status: EscalationPatchStatus; resolution_note?: string | null; }
export function parseCertifiedDossier(raw: Record<string, unknown> | null | undefined): CertifiedForensicDossier | null {
  if (!raw) return null;
  const parsed = CertifiedForensicDossierSchema.safeParse(raw);
  return parsed.success ? parsed.data : null;
}
export function parseInterruptPayload(raw: Record<string, unknown> | null | undefined): InterruptPayload | null {
  if (!raw) return null;
  const parsed = InterruptPayloadSchema.safeParse(raw);
  return parsed.success ? parsed.data : null;
}
