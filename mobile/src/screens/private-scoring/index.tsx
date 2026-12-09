import React, { useCallback, useContext, useState } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { ApiError } from "@/api/client";
import {
  type PrivateDossierPreviewResponse,
  type PrivateScoreRequest,
  type PrivateScoreResponse,
  type PrivateTaxonomyOption,
  useDeletePrivateCreditDossierMutation,
  useParsePrivateCreditMutation,
  usePrivateCreditDossierQuery,
  usePrivateCreditDossiersQuery,
  useScorePrivateCreditMutation,
} from "@/api/queries/private-b2b-ops";
import { sanitizeClientError } from "@/api/sanitizer";
import {
  Button,
  ChevronDownIcon,
  ContinuityTopBar,
  DestructiveConfirmDialog,
  EmptyState,
  ErrorRetry,
  FormField,
  LegalFooter,
  PermissionGate,
  SegmentedTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { triggerPrimaryActionHaptic } from "@/utils/haptics";
import {
  DossierHistoryRow,
  PrivateScoreResultCard,
  Qg1VerificationCard,
  type PrivateShockDraft,
} from "./private-scoring-parts";
import {
  XLSX_MIME_TYPE,
  downloadPrivateCreditTemplate,
  pickPrivateCreditXlsxFile,
  type PickedXlsxFile,
} from "./xlsx-io";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };

function formatErrorVi(err: unknown): string {
  return err instanceof ApiError
    ? err.message
    : sanitizeClientError(err instanceof Error ? err.message : "", 0);
}

type UploadTaxonomyOption = PrivateTaxonomyOption | "AUTO";
type UploadUnitOption = "1" | "1000" | "1000000" | "1000000000";

const TEMPLATE_TAXONOMY_OPTIONS: readonly TabOption<PrivateTaxonomyOption>[] = [
  { key: "VAS_TT99_2025", label: "TT99/2025", testID: "s21-tax-tt99" },
  { key: "VAS_TT200_2014", label: "TT200/2014", testID: "s21-tax-tt200" },
];

const UPLOAD_TAXONOMY_OPTIONS: readonly TabOption<UploadTaxonomyOption>[] = [
  { key: "AUTO", label: "Tự nhận diện", testID: "s21-upload-tax-auto" },
  { key: "VAS_TT99_2025", label: "TT99/2025", testID: "s21-upload-tax-tt99" },
  { key: "VAS_TT200_2014", label: "TT200/2014", testID: "s21-upload-tax-tt200" },
];

const SCOPE_OPTIONS: readonly TabOption<"SEPARATE" | "CONSOLIDATED">[] = [
  { key: "SEPARATE", label: "Riêng lẻ", testID: "s21-scope-separate" },
  { key: "CONSOLIDATED", label: "Hợp nhất", testID: "s21-scope-consolidated" },
];

const PERIOD_TYPE_OPTIONS: readonly TabOption<"ANNUAL" | "QUARTER">[] = [
  { key: "ANNUAL", label: "BCTC Năm", testID: "s21-period-annual" },
  { key: "QUARTER", label: "BCTC Quý", testID: "s21-period-quarter" },
];

const UNIT_OPTIONS: readonly { readonly value: UploadUnitOption; readonly label: string }[] = [
  { value: "1", label: "Đồng" },
  { value: "1000", label: "Nghìn đ" },
  { value: "1000000", label: "Triệu đ" },
  { value: "1000000000", label: "Tỷ đ" },
];

const DEFAULT_SHOCK_DRAFT: PrivateShockDraft = {
  interestRateBps: 200,
  revenueShockPct: -15,
  grossMarginShockPp: -3,
  dsoShockDays: 15,
  dioShockDays: 15,
};

function buildUploadFormData(
  file: PickedXlsxFile,
  meta: {
    readonly companyName: string;
    readonly taxCode: string;
    readonly icbCodeLevel2: string;
    readonly statementScope: "SEPARATE" | "CONSOLIDATED";
    readonly taxonomyVersion: UploadTaxonomyOption;
    readonly unitMultiplier: UploadUnitOption;
    readonly periodType: "ANNUAL" | "QUARTER";
  },
): FormData {
  const formData = new FormData();
  if (file.webFile) {
    formData.append("file", file.webFile, file.name);
  } else if (file.uri) {
    formData.append("file", {
      uri: file.uri,
      name: file.name,
      type: XLSX_MIME_TYPE,
    } as unknown as Blob);
  }
  formData.append("company_name", meta.companyName.trim());
  if (meta.taxCode.trim()) {
    formData.append("tax_code", meta.taxCode.trim());
  }
  if (meta.icbCodeLevel2.trim()) {
    formData.append("icb_code_level2", meta.icbCodeLevel2.trim());
  }
  formData.append("statement_scope", meta.statementScope);
  formData.append("taxonomy_version", meta.taxonomyVersion);
  formData.append("unit_multiplier", meta.unitMultiplier);
  formData.append("period_type", meta.periodType);
  return formData;
}

function PrivateScoringContent(): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();

  const [templateTax, setTemplateTax] = useState<PrivateTaxonomyOption>("VAS_TT99_2025");
  const [downloadingTemplate, setDownloadingTemplate] = useState(false);

  const [companyName, setCompanyName] = useState("");
  const [taxCode, setTaxCode] = useState("");
  const [icbCode, setIcbCode] = useState("");
  const [statementScope, setStatementScope] = useState<"SEPARATE" | "CONSOLIDATED">("SEPARATE");
  const [uploadTax, setUploadTax] = useState<UploadTaxonomyOption>("AUTO");
  const [periodType, setPeriodType] = useState<"ANNUAL" | "QUARTER">("ANNUAL");
  const [unitMultiplier, setUnitMultiplier] = useState<UploadUnitOption>("1000000");
  const [vasConfigOpen, setVasConfigOpen] = useState(false);

  const [pickedFile, setPickedFile] = useState<PickedXlsxFile | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const [shockDraft, setShockDraft] = useState<PrivateShockDraft>(DEFAULT_SHOCK_DRAFT);
  const [selectedDossierId, setSelectedDossierId] = useState<string | null>(null);
  const [parsedPreview, setParsedPreview] = useState<PrivateDossierPreviewResponse | null>(null);
  const [scoreResult, setScoreResult] = useState<PrivateScoreResponse | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  const dossiersQuery = usePrivateCreditDossiersQuery();
  const dossierDetailQuery = usePrivateCreditDossierQuery(selectedDossierId, {
    enabled: Boolean(selectedDossierId),
  });
  const parseMutation = useParsePrivateCreditMutation();
  const scoreMutation = useScorePrivateCreditMutation();
  const deleteMutation = useDeletePrivateCreditDossierMutation();

  const [prevDossierDetail, setPrevDossierDetail] = useState(dossierDetailQuery.data);
  if (dossierDetailQuery.data !== prevDossierDetail) {
    setPrevDossierDetail(dossierDetailQuery.data);
    if (dossierDetailQuery.data?.qg1) {
      setParsedPreview(dossierDetailQuery.data);
      if (dossierDetailQuery.data.latest_score) {
        setScoreResult(dossierDetailQuery.data.latest_score);
      }
    }
  }

  const handleDownloadTemplate = useCallback(async () => {
    if (downloadingTemplate) return;
    void triggerPrimaryActionHaptic();
    setDownloadingTemplate(true);
    try {
      const outcome = await downloadPrivateCreditTemplate(templateTax);
      showToast(`Đã tải biểu mẫu ${outcome.filename}`, "success");
    } catch (err) {
      showToast(formatErrorVi(err), "error");
    } finally {
      setDownloadingTemplate(false);
    }
  }, [downloadingTemplate, showToast, templateTax]);

  const handlePickXlsx = useCallback(async () => {
    setFileError(null);
    setSubmitError(null);
    const outcome = await pickPrivateCreditXlsxFile();
    if (outcome.status === "canceled") return;
    if (outcome.status === "invalid") {
      setPickedFile(null);
      setFileError(outcome.errorVi);
      return;
    }
    setPickedFile(outcome.file);
  }, []);

  const handleParseUpload = useCallback(async () => {
    setSubmitError(null);
    if (!companyName.trim()) {
      setSubmitError("Vui lòng nhập tên doanh nghiệp trước khi phân tích.");
      return;
    }
    if (!pickedFile) {
      setFileError("Vui lòng chọn tệp .xlsx theo đúng biểu mẫu VAS.");
      return;
    }

    const formData = buildUploadFormData(pickedFile, {
      companyName,
      taxCode,
      icbCodeLevel2: icbCode,
      statementScope,
      taxonomyVersion: uploadTax,
      unitMultiplier,
      periodType,
    });

    try {
      const preview = await parseMutation.mutateAsync(formData);
      setParsedPreview(preview);
      setSelectedDossierId(preview.dossier_id);
      setScoreResult(null);
      showToast("Đã phân tích bảng tính BCTC (.xlsx) thành công.", "success");
    } catch (err) {
      setSubmitError(formatErrorVi(err));
    }
  }, [
    companyName,
    icbCode,
    parseMutation,
    periodType,
    pickedFile,
    showToast,
    statementScope,
    taxCode,
    unitMultiplier,
    uploadTax,
  ]);

  const handleScoreDossier = useCallback(async () => {
    if (!parsedPreview) return;
    setSubmitError(null);
    const payload: PrivateScoreRequest = {
      scenario_name: "Kịch bản bất lợi chuẩn IMF",
      interest_rate_shock_bps: shockDraft.interestRateBps,
      revenue_shock_pct: Number((shockDraft.revenueShockPct / 100).toFixed(4)),
      gross_margin_shock_pp: Number((shockDraft.grossMarginShockPp / 100).toFixed(4)),
      dso_shock_days: shockDraft.dsoShockDays,
      dio_shock_days: shockDraft.dioShockDays,
    };
    try {
      const result = await scoreMutation.mutateAsync({
        dossierId: parsedPreview.dossier_id,
        body: payload,
      });
      setScoreResult(result);
      showToast("Đã hoàn tất ước tính rủi ro cô lập.", "success");
    } catch (err) {
      setSubmitError(formatErrorVi(err));
    }
  }, [parsedPreview, scoreMutation, shockDraft, showToast]);

  const handleConfirmDelete = useCallback(async () => {
    if (!pendingDeleteId) return;
    try {
      await deleteMutation.mutateAsync(pendingDeleteId);
      if (selectedDossierId === pendingDeleteId) {
        setSelectedDossierId(null);
        setParsedPreview(null);
        setScoreResult(null);
      }
      setPendingDeleteId(null);
      showToast("Đã xóa hồ sơ doanh nghiệp chưa niêm yết.", "info");
    } catch (err) {
      showToast(formatErrorVi(err), "error");
    }
  }, [deleteMutation, pendingDeleteId, selectedDossierId, showToast]);

  return (
    <View style={{ gap: spacing[3] }}>
      <View
        testID="s21-isolation-banner"
        style={[
          styles.card,
          {
            backgroundColor: colors.brand.accentSoft,
            borderColor: colors.brand.accentInk,
            borderRadius: radius.md,
            padding: spacing[3],
          },
        ]}
      >
        <Text
          style={{
            color: colors.brand.accentInk,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.bodyCompact.fontSize,
            lineHeight: typography.scale.bodyCompact.lineHeight,
            fontWeight: "600",
          }}
        >
          Hồ sơ doanh nghiệp chưa niêm yết được xử lý cô lập trên máy chủ, không lưu vào cơ sở dữ liệu công khai và tự động xóa sau 30 ngày.
        </Text>
      </View>

      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[4],
            gap: spacing[3],
          },
        ]}
      >
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            fontWeight: "700",
          }}
        >
          1. Tải biểu mẫu BCTC chuẩn VAS (.xlsx)
        </Text>
        <SegmentedTabs
          testID="s21-template-taxonomy-tabs"
          options={TEMPLATE_TAXONOMY_OPTIONS}
          value={templateTax}
          onChange={setTemplateTax}
        />
        <Button
          testID="s21-download-template-btn"
          title={`Tải biểu mẫu ${templateTax === "VAS_TT99_2025" ? "TT99/2025" : "TT200/2014"} (.xlsx)`}
          variant="secondary"
          loading={downloadingTemplate}
          onPress={() => {
            void handleDownloadTemplate();
          }}
        />
      </View>

      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[4],
            gap: spacing[3],
          },
        ]}
      >
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            fontWeight: "700",
          }}
        >
          2. Tải lên tệp .xlsx &amp; Kiểm tra cân đối BCTC
        </Text>

        <FormField
          testID="s21-company-name-input"
          label="Tên doanh nghiệp"
          value={companyName}
          onChangeText={setCompanyName}
          placeholder="Ví dụ: Công ty TNHH Sản xuất Minh Long"
        />

        <FormField
          testID="s21-tax-code-input"
          label="Mã số thuế (tùy chọn)"
          value={taxCode}
          onChangeText={setTaxCode}
          placeholder="0101234567"
          monospace
        />

        <SegmentedTabs
          testID="s21-scope-tabs"
          options={SCOPE_OPTIONS}
          value={statementScope}
          onChange={setStatementScope}
        />

        <View style={[styles.unitRow, { gap: spacing[2] }]}>
          {UNIT_OPTIONS.map((opt) => {
            const active = unitMultiplier === opt.value;
            return (
              <Pressable
                key={opt.value}
                testID={`s21-unit-${opt.value}`}
                accessibilityRole="button"
                accessibilityLabel={`Chọn đơn vị ${opt.label}`}
                accessibilityState={{ selected: active }}
                onPress={() => setUnitMultiplier(opt.value)}
                style={[
                  styles.unitChip,
                  {
                    backgroundColor: active
                      ? colors.brand.accentSoft
                      : colors.surface.surfaceMuted,
                    borderColor: active ? colors.brand.accentInk : colors.border.default,
                    borderRadius: radius.pill,
                    paddingHorizontal: spacing[3],
                    paddingVertical: spacing["1_5"],
                  },
                ]}
              >
                <Text
                  style={{
                    color: active ? colors.brand.accentInk : colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                    fontWeight: active ? "700" : "500",
                  }}
                >
                  {opt.label}
                </Text>
              </Pressable>
            );
          })}
        </View>

        {/* Collapsible VAS & Sector Configuration */}
        <View
          style={[
            styles.collapsibleBox,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.default,
              borderRadius: radius.md,
              overflow: "hidden",
            },
          ]}
        >
          <Pressable
            testID="s21-vas-config-toggle"
            accessibilityRole="button"
            accessibilityLabel={`${vasConfigOpen ? "Thu gọn" : "Mở"} cấu hình VAS và ngành`}
            accessibilityState={{ expanded: vasConfigOpen }}
            onPress={() => setVasConfigOpen((prev) => !prev)}
            style={({ pressed }) => [
              styles.rowBetween,
              {
                padding: spacing[3],
                backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
              },
            ]}
          >
            <Text
              style={{
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "600",
              }}
            >
              Cấu hình VAS &amp; Ngành (chuẩn mực, kỳ báo cáo, ICB)
            </Text>
            <ChevronDownIcon size={16} color={colors.ink.subtle} />
          </Pressable>

          {vasConfigOpen ? (
            <View
              style={{
                padding: spacing[3],
                paddingTop: spacing[2],
                gap: spacing["2_5"],
                borderTopWidth: StyleSheet.hairlineWidth,
                borderTopColor: colors.border.default,
              }}
            >
              <SegmentedTabs
                testID="s21-upload-taxonomy-tabs"
                options={UPLOAD_TAXONOMY_OPTIONS}
                value={uploadTax}
                onChange={setUploadTax}
              />
              <SegmentedTabs
                testID="s21-period-type-tabs"
                options={PERIOD_TYPE_OPTIONS}
                value={periodType}
                onChange={setPeriodType}
              />
              <FormField
                testID="s21-icb-input"
                label="Mã ngành ICB cấp 2 (tùy chọn)"
                value={icbCode}
                onChangeText={setIcbCode}
                placeholder="VD: 5300 (Bán lẻ), 8600 (Bất động sản)"
                monospace
              />
            </View>
          ) : null}
        </View>

        <Text
          testID="s21-upload-limits-note"
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          Định dạng hỗ trợ: bảng tính Excel (.xlsx), dung lượng tối đa 15 MB. Không hỗ trợ tệp .csv hoặc .pdf.
        </Text>

        <Button
          testID="s21-pick-xlsx-btn"
          title={pickedFile ? `Đã chọn: ${pickedFile.name}` : "Chọn tệp Excel (.xlsx)"}
          variant="secondary"
          onPress={() => {
            void handlePickXlsx();
          }}
        />

        {fileError ? (
          <Text
            testID="s21-file-error"
            selectable
            accessibilityRole="alert"
            style={{
              color: colors.risk.high,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            {fileError}
          </Text>
        ) : null}

        {submitError ? (
          <Text
            testID="s21-submit-error"
            selectable
            accessibilityRole="alert"
            style={{
              color: colors.risk.high,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
            }}
          >
            {submitError}
          </Text>
        ) : null}

        <Button
          testID="s21-parse-submit-btn"
          title="Phân tích tệp .xlsx & Kiểm tra cân đối BCTC"
          variant="primary"
          loading={parseMutation.isPending}
          onPress={() => {
            void handleParseUpload();
          }}
        />
      </View>

      {parsedPreview ? (
        <Qg1VerificationCard
          preview={parsedPreview}
          scoring={scoreMutation.isPending}
          shockDraft={shockDraft}
          onChangeShock={setShockDraft}
          onScore={() => {
            void handleScoreDossier();
          }}
        />
      ) : null}

      {scoreResult ? <PrivateScoreResultCard score={scoreResult} /> : null}

      <View
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[4],
            gap: spacing[3],
          },
        ]}
      >
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.sectionTitle.fontSize,
            fontWeight: "700",
          }}
        >
          Hồ sơ đã tải lên (tự động xóa sau 30 ngày)
        </Text>

        {dossiersQuery.isLoading ? (
          <SkeletonShimmer height={76} />
        ) : dossiersQuery.isError ? (
          <ErrorRetry
            message={formatErrorVi(dossiersQuery.error)}
            onRetry={() => {
              void dossiersQuery.refetch();
            }}
          />
        ) : !dossiersQuery.data || dossiersQuery.data.items.length === 0 ? (
          <EmptyState
            testID="s21-dossiers-empty"
            title="Chưa có hồ sơ chưa niêm yết nào"
            description="Tải biểu mẫu .xlsx chuẩn ở bước 1 và gửi tệp bảng cân đối kế toán để kiểm tra cân đối BCTC."
          />
        ) : (
          <View style={{ gap: spacing[2] }}>
            {dossiersQuery.data.items.map((item) => (
              <DossierHistoryRow
                key={item.dossier_id}
                item={item}
                selected={selectedDossierId === item.dossier_id}
                onSelect={() => {
                  setSelectedDossierId(item.dossier_id);
                  setScoreResult(null);
                }}
                onRequestDelete={() => setPendingDeleteId(item.dossier_id)}
              />
            ))}
          </View>
        )}
      </View>

      <DestructiveConfirmDialog
        testID="s21-delete-confirm-dialog"
        visible={pendingDeleteId !== null}
        title="Xóa hồ sơ BCTC chưa niêm yết?"
        description="Toàn bộ dữ liệu phân tích và lịch sử kiểm tra cân đối BCTC của hồ sơ này sẽ bị xóa vĩnh viễn khỏi máy chủ."
        confirmLabel="Xóa hồ sơ"
        loading={deleteMutation.isPending}
        onCancel={() => setPendingDeleteId(null)}
        onConfirm={() => {
          void handleConfirmDelete();
        }}
      />
    </View>
  );
}

export function PrivateScoringScreen(): React.ReactElement {
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, spacing } = useTheme();
  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  return (
    <View testID="s21-private-scoring-screen" style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar
        variant="push"
        title="Chấm điểm DN Chưa niêm yết"
        subtitle="Biểu mẫu VAS .xlsx · Kiểm tra cân đối BCTC cô lập"
      />

      <KeyboardAvoidingView
        style={styles.flexOne}
        behavior={
          Platform.OS === "ios"
            ? "padding"
            : Platform.OS === "android"
              ? "height"
              : undefined
        }
      >
        <ScrollView
          style={styles.flexOne}
          contentInsetAdjustmentBehavior="automatic"
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{
            paddingHorizontal: gutter,
            paddingTop: spacing[3],
            paddingBottom: spacing[8] + insets.bottom,
            gap: spacing[3],
          }}
        >
          <PermissionGate allowedRoles={["USER", "RESEARCHER", "INTERNAL_OPS"]}>
            <PrivateScoringContent />
          </PermissionGate>

          <LegalFooter showLaws />
        </ScrollView>
      </KeyboardAvoidingView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
    minWidth: 0,
  },
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  collapsibleBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  rowBetween: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  unitRow: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  unitChip: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
