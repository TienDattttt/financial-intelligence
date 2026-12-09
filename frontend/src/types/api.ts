import type { components, operations } from "./api.generated";

export type Schema = components["schemas"];

export type HealthResponse = Schema["HealthResponse"];
export type SnapshotOverviewResponse = Schema["SnapshotOverviewResponse"];
export type IssuerItem = Schema["IssuerItem"];
export type IssuersPageResponse = Schema["IssuersPageResponse"];
export type PiotroskiNaReason =
  | "TT200_TT99_TAXONOMY_GUARD"
  | "MISSING_DILUTION_DATA"
  | "MISSING_PRIOR_YEAR_BASE"
  | "INSUFFICIENT_COMPONENTS";
export type MLScoreItem = Schema["MLScoreItem"];
export type CompanyProfileResponse = Schema["CompanyProfileResponse"];
export type ShapDriverItem = Schema["ShapDriverItem"];
export type ShapExplanationItem = Schema["ShapExplanationItem"];
export type GrowthPoint = Schema["GrowthPoint"];
export type CapitalStructurePoint = Schema["CapitalStructurePoint"];
export type DuPontPoint = Schema["DuPontPoint"];
export type CoreEarningsPoint = Schema["CoreEarningsPoint"];
export type RedFlagItem = Schema["RedFlagItem"];
export type CompanyBenchmarksResponse = Schema["CompanyBenchmarksResponse"];
export type PeerRankingItem = Schema["PeerRankingItem"];
export type PeerBandHistoryPoint = Schema["PeerBandHistoryPoint"];
export type RatioLineageResponse = Schema["RatioLineageResponse"];
export type LineageComponentItem = Schema["LineageComponentItem"];
export type ScreenerItem = Schema["ScreenerItem"];
export type ScreenerResponse = Schema["ScreenerResponse"];
export type StressScenarioRequest = Schema["StressScenarioRequest"];
export type StressSectorSummaryItem = Schema["StressSectorSummaryItem"];
export type StressIssuerItem = Schema["StressIssuerItem"];
export type StressTestResponse = Schema["StressTestResponse"];
export type QualitySummaryItem = Schema["QualitySummaryItem"];
export type QualitySummaryPageResponse = Schema["QualitySummaryPageResponse"];
export type AuditQuarantineItem = Schema["AuditQuarantineItem"];
export type AuditQuarantinePageResponse = Schema["AuditQuarantinePageResponse"];

export type SectorOptionItem = Schema["SectorOptionItem"];
export type MetaPeriodsResponse = Schema["MetaPeriodsResponse"];
export type RatioDictionaryItem = Schema["RatioDictionaryItem"];
export type RedFlagDictionaryItem = Schema["RedFlagDictionaryItem"];
export type MetaDictionaryResponse = Schema["MetaDictionaryResponse"];
export type BenchmarkSummaryItem = Schema["BenchmarkSummaryItem"];
export type CompanyBenchmarksSummaryResponse = Schema["CompanyBenchmarksSummaryResponse"];
export type StatementPeriodItem = Schema["StatementPeriodItem"];
export type StatementRowItem = Schema["StatementRowItem"];
export type CompanyStatementsResponse = Schema["CompanyStatementsResponse"];
export type CompanyFilingItem = Schema["CompanyFilingItem"];
export type CompanyFilingsResponse = Schema["CompanyFilingsResponse"];
export type SectorRiskItem = Schema["SectorRiskItem"];
export type MarketChangeItem = Schema["MarketChangeItem"];
export type SectorRiskSummaryResponse = Schema["SectorRiskSummaryResponse"];
export type MarketChangesResponse = Schema["MarketChangesResponse"];
export type RiskTierCutoffsItem = Schema["RiskTierCutoffsItem"];
export type RiskTierReliabilityRowItem = Schema["RiskTierReliabilityRowItem"];
export type RiskTierReliabilityReportItem = Schema["RiskTierReliabilityReportItem"];
export type ModelMetricsItem = Schema["ModelMetricsItem"];
export type BootstrapCI95Item = Schema["BootstrapCI95Item"];
export type WalkForwardYearItem = Schema["WalkForwardYearItem"];
export type WalkForwardModelSummaryItem = Schema["WalkForwardModelSummaryItem"];
export type StratifiedAggregateItem = Schema["StratifiedAggregateItem"];
export type StratifiedPairComparisonItem = Schema["StratifiedPairComparisonItem"];
export type TierOccupancyAuditItem = Schema["TierOccupancyAuditItem"];
export type WalkForwardReportItem = Schema["WalkForwardReportItem"];
export type TaxonomyScoreDriftItem = Schema["TaxonomyScoreDriftItem"];
export type FeatureDriftItem = Schema["FeatureDriftItem"];
export type TaxonomyDriftPSIItem = Schema["TaxonomyDriftPSIItem"];
export type TT99MrmGateItem = Schema["TT99MrmGateItem"];
export type SurvivorshipScenarioItem = Schema["SurvivorshipScenarioItem"];
export type SurvivorshipSensitivityItem = Schema["SurvivorshipSensitivityItem"];
export type HistoricalCaseStudyItem = Schema["HistoricalCaseStudyItem"];
export type ModelCardResponse = Schema["ModelCardResponse"];
export type DrawdownWindowMetricsItem = Schema["DrawdownWindowMetricsItem"];
export type MarkerDrawdownBundleItem = Schema["MarkerDrawdownBundleItem"];
export type ModelRiskMarkerItem = Schema["ModelRiskMarkerItem"];
export type RegulatoryEventMarkerItem = Schema["RegulatoryEventMarkerItem"];
export type PriceOverlayPointItem = Schema["PriceOverlayPointItem"];
export type WarningSummaryItem = Schema["WarningSummaryItem"];
export type CompanyMarketOverlayResponse = Schema["CompanyMarketOverlayResponse"];

export type StatementScope = CompanyBenchmarksResponse["statement_scope"];
export type PeriodType = CompanyBenchmarksResponse["period_type"];
export type PeriodView = CompanyProfileResponse["period_view"];
export type RatioName = CompanyBenchmarksResponse["metric_name"];
export type StatementType = CompanyStatementsResponse["statement_type"];

export type ScreenerQueryParams = NonNullable<
  operations["screen_market_api_v1_screener_get"]["parameters"]["query"]
>;
export type ScreenerSortField = NonNullable<ScreenerQueryParams["sort_by"]>;
export type ExchangeCode = NonNullable<ScreenerQueryParams["exchange"]>;
export type SortDirection = NonNullable<ScreenerQueryParams["sort_dir"]>;

export type UserRole = Schema["UserRole"];
export type ConsentPurpose = Schema["ConsentPurpose"];
export type ConsentStatusItem = Schema["ConsentStatusItem"];
export type UserProfileResponse = Schema["UserProfileResponse"] & {
  has_password?: boolean;
};
export type SessionStatusResponse = Omit<Schema["SessionStatusResponse"], "user"> & {
  user?: UserProfileResponse | null;
};
export type SessionSummaryItem = Schema["SessionSummaryItem"];
export type SessionsListResponse = Schema["SessionsListResponse"];
export type AuthActionMessageResponse = Schema["AuthActionMessageResponse"];
export type DataDeletionReceiptResponse = Schema["DataDeletionReceiptResponse"];
export type RegisterRequest = Schema["RegisterRequest"];
export type LoginRequest = Schema["LoginRequest"];
export type PasswordResetRequestBody = Schema["PasswordResetRequestBody"];
export type PasswordResetConfirmBody = Schema["PasswordResetConfirmBody"];
export type EmailVerificationConfirmBody = Schema["EmailVerificationConfirmBody"];
export type EmailVerificationConfirmResponse = Schema["EmailVerificationConfirmResponse"];
export type GoogleOAuthStatusResponse = Schema["GoogleOAuthStatusResponse"];
export type GoogleMobileExchangeRequest = Schema["GoogleMobileExchangeRequest"];
export type PasswordChangeBody = Omit<Schema["PasswordChangeBody"], "current_password"> & {
  current_password?: string;
};
export type UpdateProfileRequest = Schema["UpdateProfileRequest"];
export type DeleteAccountRequest = Omit<Schema["DeleteAccountRequest"], "current_password"> & {
  current_password?: string;
  confirm_email?: string | null;
};
export type WatchlistResponseItem = Schema["WatchlistResponseItem"];
export type WatchlistLimitsInfo = Schema["WatchlistLimitsInfo"];
export type WatchlistsListResponse = Schema["WatchlistsListResponse"];
export type ImportLocalWatchlistResponse = Schema["ImportLocalWatchlistResponse"];
export type AnalystNoteItem = Schema["AnalystNoteItem"];
export type AnalystNotesListResponse = Schema["AnalystNotesListResponse"];
export type AnalystNoteCreateRequest = Schema["AnalystNoteCreateRequest"];
export type AnalystNoteUpdateRequest = Schema["AnalystNoteUpdateRequest"];
export type SavedScreenItem = Schema["SavedScreenItem"];
export type SavedScreensListResponse = Schema["SavedScreensListResponse"];
export type WorkspaceHandoffResponse = Schema["WorkspaceHandoffResponse"];
export type WorkspaceHandoffUpdateRequest = Schema["WorkspaceHandoffUpdateRequest"];
export type AuditLogItemResponse = Schema["AuditLogItemResponse"];
export type AuditLogsPageResponse = Schema["AuditLogsPageResponse"];

export type AlertEventType = Schema["AlertEventType"];
export type AlertSeverity =
  | "INFO"
  | "MEDIUM"
  | "HIGH"
  | "CRITICAL";
export type AlertNotificationItem = Schema["AlertNotificationItem"];
export type NotificationsListResponse = Schema["NotificationsListResponse"];
export type NotificationReadResponse = Schema["NotificationReadResponse"];
export type MarkAllReadResponse = Schema["MarkAllReadResponse"];
export type AlertSubscriptionResponse = Schema["AlertSubscriptionResponse"];
export type AlertSubscriptionUpdateRequest = Schema["AlertSubscriptionUpdateRequest"];
export type WebhookTestRequest = Schema["WebhookTestRequest"];
export type WebhookTestResponse = Schema["WebhookTestResponse"];
export type PushDeviceItem = Schema["PushDeviceItem"];
export type PushDevicesListResponse = Schema["PushDevicesListResponse"];
export type PushDeviceDeleteResponse = Schema["PushDeviceDeleteResponse"];

export type QuotaMeterStatus = Schema["QuotaMeterStatus"];
export type MyQuotaResponse = Schema["MyQuotaResponse"];

export type SuggestedPeerItem = Schema["SuggestedPeerItem"];
export type SuggestedPeersResponse = Schema["SuggestedPeersResponse"];
export type AnomalyDriverItem = Schema["AnomalyDriverItem"];
export type AnomalyDriversResponse = Schema["AnomalyDriversResponse"];
export type OpsRevisionItem = Schema["OpsRevisionItem"];
export type OpsQuarantineTicketItem = Schema["OpsQuarantineTicketItem"];
export type OpsQaQueueResponse = Schema["OpsQaQueueResponse"];
export type OpsQaSyncResponse = Schema["OpsQaSyncResponse"];
export type OpsAssignTicketRequest = Schema["OpsAssignTicketRequest"];
export type OpsSubmitRevisionRequest = Schema["OpsSubmitRevisionRequest"];
export type OpsDecisionRequest = Schema["OpsDecisionRequest"];
export type OpsTicketMutationResponse = Schema["OpsTicketMutationResponse"];
export type IssuerLifecycleEventItem = Schema["IssuerLifecycleEventItem"];
export type IssuerLifecycleItem = Schema["IssuerLifecycleItem"];
export type OpsIssuerLifecycleResponse = Schema["OpsIssuerLifecycleResponse"];
export type OpsIssuerSyncRequest = Schema["OpsIssuerSyncRequest"];
export type OpsIssuerSyncResponse = Schema["OpsIssuerSyncResponse"];
export type ApiKeyCreateRequest = Schema["ApiKeyCreateRequest"];
export type ApiKeyMetadataItem = Schema["ApiKeyMetadataItem"];
export type ApiKeyCreateResponse = Schema["ApiKeyCreateResponse"];
export type ApiKeyListResponse = Schema["ApiKeyListResponse"];
export type ApiKeyRevokeResponse = Schema["ApiKeyRevokeResponse"];
export type ApiUsageDailyPoint = Schema["ApiUsageDailyPoint"];
export type ApiUsageSummaryResponse = Schema["ApiUsageSummaryResponse"];
export type B2BWebhookCreateRequest = Schema["B2BWebhookCreateRequest"];
export type B2BWebhookItem = Schema["B2BWebhookItem"];
export type B2BWebhookCreateResponse = Schema["B2BWebhookCreateResponse"];
export type B2BWebhookListResponse = Schema["B2BWebhookListResponse"];
export type B2BWebhookDeleteResponse = Schema["B2BWebhookDeleteResponse"];
export type B2BWebhookTestResponse = Schema["B2BWebhookTestResponse"];

export type PrivateQg1Discrepancy = Schema["Qg1DiscrepancyItem"];
export type PrivateQg1Report = Schema["Qg1ReportResponse"];
export type PrivateParsedFactLine = Schema["PrivateParsedLineItem"];
export type PrivateDossierPreviewResponse = Schema["PrivateDossierPreviewResponse"] & {
  latest_score?: Schema["PrivateScoreResponse"] | null;
};
export type PrivateDossierSummaryItem = Schema["PrivateDossierSummaryItem"];
export type PrivateDossierListResponse = Schema["PrivateDossierListResponse"];
export type PrivateScoreRequest = Schema["PrivateScoreRequest"];
export type PrivateClassicalScores = Schema["PrivateClassicalScores"];
export type PrivateDupontBreakdown = Schema["PrivateDupontBreakdown"];
export type PrivateRedFlagItem = Schema["PrivateRedFlagItem"];
export type PrivateStressResult = Schema["PrivateStressResult"];
export type PrivateMlAccountingOnlyResult = Schema["PrivateMlAccountingOnlyResult"];
export type PrivateScoreResponse = Schema["PrivateScoreResponse"];
export type PrivateDossierDeleteResponse = Schema["PrivateDossierDeleteResponse"];

export type HitlVerdict = "CONFIRMED_RISK" | "BENIGN_DOMAIN_EXCEPTION";
export type HitlReasonCategory =
  | "CONSTRUCTION_PROGRESS_BILLING"
  | "HOLDING_ASSOCIATE_DIVIDENDS"
  | "SEASONAL_WORKING_CAPITAL"
  | "TRANSIENT_CAPEX_EXPANSION"
  | "ACCOUNTING_RECLASSIFICATION"
  | "CONFIRMED_FUNDAMENTAL_RISK"
  | "OTHER";
export type HitlFeedbackRequest = Schema["HitlFeedbackRequest"];
export type HitlFeedbackItem = Schema["HitlFeedbackItem"];
export type HitlSummaryCell = Schema["HitlSummaryCell"];
export type HitlSummaryResponse = Schema["HitlSummaryResponse"];

export type CompanyBondSignalsResponse = Schema["CompanyBondSignalsResponse"];

export type CreateInvestigationRequest = Schema["CreateInvestigationRequest"];
export type CreateInvestigationResponse = Schema["CreateInvestigationResponse"];
export type InvestigationDetailResponse = Schema["InvestigationDetailResponse"];
export type InvestigationSummaryItem = Schema["InvestigationSummaryItem"];
export type InvestigationListResponse = Schema["InvestigationListResponse"];
export type InvestigationStepItem = Schema["InvestigationStepItem"];
export type TokenUsageSummary = Schema["TokenUsageSummary"];
export type ResumeInvestigationRequest = Schema["ResumeInvestigationRequest"];
export type ResumeInvestigationResponse = Schema["ResumeInvestigationResponse"];
export type StressOverrideParams = Schema["StressOverrideParams"];
export type OpsEscalationItem = Schema["OpsEscalationItem"];
export type OpsEscalationListResponse = Schema["OpsEscalationListResponse"];
export type PatchEscalationRequest = Schema["PatchEscalationRequest"];
