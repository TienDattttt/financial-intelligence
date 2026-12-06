import type { CatalogRatioName, ComplianceTone } from "@/compliance/ratio-lineage-catalog";
import type { PeriodType, StatementScope } from "@/context/global-context";
import type { components } from "@/types/api.generated";

type Schemas = components["schemas"];

export type CompanyProfileResponse = Schemas["CompanyProfileResponse"];
export type CompanyStatementsResponse = Schemas["CompanyStatementsResponse"];
export type StatementType = CompanyStatementsResponse["statement_type"];
export type StatementPeriodItem = Schemas["StatementPeriodItem"];
export type StatementRowItem = Schemas["StatementRowItem"];
export type CompanyBenchmarksResponse = Schemas["CompanyBenchmarksResponse"];
export type CompanyBenchmarksSummaryResponse = Schemas["CompanyBenchmarksSummaryResponse"];
export type BenchmarkSummaryItem = Schemas["BenchmarkSummaryItem"];
export type CompanyFilingsResponse = Schemas["CompanyFilingsResponse"];
export type CompanyFilingItem = Schemas["CompanyFilingItem"];
export type RatioLineageResponse = Schemas["RatioLineageResponse"];
export type LineageComponentItem = Schemas["LineageComponentItem"];
export type CompanyBondSignalsResponse = Schemas["CompanyBondSignalsResponse"];
export type CompanyMarketOverlayResponse = Schemas["CompanyMarketOverlayResponse"];
export type SuggestedPeersResponse = Schemas["SuggestedPeersResponse"];
export type SuggestedPeerItem = Schemas["SuggestedPeerItem"];
export type AnomalyDriversResponse = Schemas["AnomalyDriversResponse"];
export type AnomalyDriverItem = Schemas["AnomalyDriverItem"];
export type MLScoreItem = Schemas["MLScoreItem"];
export type ShapExplanationItem = Schemas["ShapExplanationItem"];
export type ShapDriverItem = Schemas["ShapDriverItem"];
export type RedFlagItem = Schemas["RedFlagItem"];
export type PeriodView = CompanyProfileResponse["period_view"];

export interface DirectProvenanceItem {
  readonly label: string;
  readonly value: string;
  readonly mono?: boolean;
}

export interface DirectProvenancePayload {
  readonly subtitle?: string;
  readonly primaryLabel?: string;
  readonly primaryValue?: string;
  readonly statusLabel?: string;
  readonly statusTone?: ComplianceTone;
  readonly periodEndDate?: string | null;
  readonly periodType?: PeriodType | string | null;
  readonly statementScope?: StatementScope | string | null;
  readonly taxonomyVersion?: string | null;
  readonly filingId?: string | null;
  readonly auditStatus?: string | null;
  readonly auditOpinion?: string | null;
  readonly publishedAt?: string | null;
  readonly publishedAtBasis?: string | null;
  readonly effectiveAvailableAt?: string | null;
  readonly sourceProvider?: string | null;
  readonly derivationMethod?: string | null;
  readonly modelVersion?: string | null;
  readonly modelRole?: string | null;
  readonly flagCode?: string | null;
  readonly severity?: string | null;
  readonly explanationVi?: string | null;
  readonly formulaText?: string | null;
  readonly tt200Code?: string | null;
  readonly tt99Code?: string | null;
  readonly comparableAcrossTaxonomy?: boolean | null;
  readonly payloadSha256?: string | null;
  readonly evidenceItems?: readonly DirectProvenanceItem[];
  readonly notes?: readonly string[];
}

export interface RatioSourceDrawerRequest {
  readonly kind: "ratio";
  readonly ratioName: CatalogRatioName;
  readonly ticker?: string;
  readonly labelVi?: string;
  readonly displayValue?: string;
  readonly statementScope?: StatementScope;
  readonly periodType?: PeriodType;
  readonly periodEndDate?: string | null;
  readonly formatType?: string | null;
}

export interface DirectSourceDrawerRequest {
  readonly kind: "model" | "red_flag" | "statement_row";
  readonly title: string;
  readonly ticker?: string;
  readonly provenance: DirectProvenancePayload;
}

export type SourceDrawerRequest =
  | RatioSourceDrawerRequest
  | DirectSourceDrawerRequest;
