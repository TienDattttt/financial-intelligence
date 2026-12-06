import React, { useCallback, useEffect, useState } from "react";
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  useWindowDimensions,
} from "react-native";

import {
  type PrivateDossierPreviewResponse,
  type PrivateScoreResponse,
  type PrivateTaxonomyOption,
  useDeletePrivateCreditDossierMutation,
  useParsePrivateCreditMutation,
  usePrivateCreditDossierQuery,
  usePrivateCreditDossiersQuery,
  useScorePrivateCreditMutation,
} from "@/api/queries/private-b2b-ops";
import {
  Button,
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
} from "./private-scoring-parts";
import {
  buildPrivateCreditFormData,
  downloadPrivateCreditTemplate,
  pickPrivateCreditXlsxFile,
  type PickedXlsxFile,
} from "./xlsx-io";

const TAXONOMY_OPTIONS: readonly TabOption<PrivateTaxonomyOption>[] = [
  { key: "VAS_TT99_2025", label: "TT99/2025", testID: "s21-tax-tt99" },
  { key: "VAS_TT200_2014", label: "TT200/2014", testID: "s21-tax-tt200" },
];

const SCOPE_OPTIONS: readonly TabOption<"SEPARATE" | "CONSOLIDATED">[] = [
  { key: "SEPARATE", label: "Riêng lẻ", testID: "s21-scope-separate" },
  { key: "CONSOLIDATED", label: "Hợp nhất", testID: "s21-scope-consolidated" },
];

const UNIT_OPTIONS: readonly { readonly value: "1" | "1000000" | "1000000000"; readonly label: string }[] = [
  { value: "1", label: "Đồng" },
  { value: "1000000", label: "Triệu đ" },
  { value: "1000000000", label: "Tỷ đ" },
];

function PrivateScoringContent(): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();

  const [templateTax, setTemplateTax] = useState<PrivateTaxonomyOption>("VAS_TT99_2025");
  const [downloadingTemplate, setDownloadingTemplate] = useState(false);

  const [companyName, setCompanyName] = useState("");
  const [taxCode, setTaxCode] = useState("");
  const [statementScope, setStatementScope] = useState<"SEPARATE" | "CONSOLIDATED">("SEPARATE");
  const [unitMultiplier, setUnitMultiplier] = useState<"1" | "1000000" | "1000000000">("1000000");
  const [pickedFile, setPickedFile] = useState<PickedXlsxFile | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);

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

  useEffect(() => {
    if (dossierDetailQuery.data?.qg1) {
      setParsedPreview(dossierDetailQuery.data);
    }
  }, [dossierDetailQuery.data]);

  const handleDownloadTemplate = useCallback(async () => {
    if (downloadingTemplate) return;
    void triggerPrimaryActionHaptic();
    setDownloadingTemplate(true);
    try {
      const outcome = await downloadPrivateCreditTemplate(templateTax);
      showToast(`Đã tải biểu mẫu ${outcome.filename}`, "success");
    } catch (err) {
      showToast(
        err instanceof Error ? err.message : "Không thể tải biểu mẫu .xlsx.",
        "error",
      );
    } finally {
      setDownloadingTemplate(false);
    }
  }, [downloadingTemplate, showToast, templateTax]);

  const handlePickXlsx = useCallback(async () => {
    setFileError(null);
    setSubmitError(null);
    const outcome = await pickPrivateCreditXlsxFile();
    if (outcome.status === "canceled") {
      return;
    }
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

    const formData = buildPrivateCreditFormData(pickedFile, {
      companyName,
      taxCode,
      statementScope,
      taxonomyVersion: templateTax,
      unitMultiplier,
      periodType: "ANNUAL",
    });

    try {
      const preview = await parseMutation.mutateAsync(formData);
      setParsedPreview(preview);
      setSelectedDossierId(preview.dossier_id);
      setScoreResult(null);
      showToast("Đã phân tích bảng tính BCTC (.xlsx) thành công.", "success");
    } catch (err) {
      setSubmitError(
        err instanceof Error ? err.message : "Không thể đọc tệp .xlsx đã tải lên.",
      );
    }
  }, [
    companyName,
    parseMutation,
    pickedFile,
    showToast,
    statementScope,
    taxCode,
    templateTax,
    unitMultiplier,
  ]);

  const handleScoreDossier = useCallback(async () => {
    if (!parsedPreview) return;
    setSubmitError(null);
    try {
      const result = await scoreMutation.mutateAsync({
        dossierId: parsedPreview.dossier_id,
      });
      setScoreResult(result);
      showToast("Đã hoàn tất ước tính rủi ro cô lập.", "success");
    } catch (err) {
      setSubmitError(
        err instanceof Error ? err.message : "Không thể chấm điểm hồ sơ này.",
      );
    }
  }, [parsedPreview, scoreMutation, showToast]);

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
      showToast(err instanceof Error ? err.message : "Không thể xóa hồ sơ.", "error");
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
          Chế độ xử lý cô lập trên máy chủ (LOCAL_SERVER_ONLY) · Tự động xóa sau 30 ngày · Không lưu vào cơ sở dữ liệu công khai và không tạo dữ liệu mẫu giả lập.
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
          options={TAXONOMY_OPTIONS}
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
          2. Tải lên tệp .xlsx & Kiểm tra QG1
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
          title="Phân tích tệp .xlsx & Kiểm tra QG1"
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
            message={dossiersQuery.error.message}
            onRetry={() => {
              void dossiersQuery.refetch();
            }}
          />
        ) : !dossiersQuery.data || dossiersQuery.data.items.length === 0 ? (
          <EmptyState
            testID="s21-dossiers-empty"
            title="Chưa có hồ sơ chưa niêm yết nào"
            description="Tải biểu mẫu .xlsx chuẩn ở bước 1 và gửi tệp bảng cân đối kế toán thật để kiểm tra QG1."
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
        description="Toàn bộ dữ liệu phân tích và lịch sử QG1 của hồ sơ này sẽ bị xóa vĩnh viễn khỏi máy chủ."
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
        subtitle="Biểu mẫu VAS .xlsx · Kiểm tra QG1 cô lập"
      />

      <ScrollView
        style={styles.flexOne}
        contentInsetAdjustmentBehavior="automatic"
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{
          paddingHorizontal: gutter,
          paddingTop: spacing[3],
          paddingBottom: spacing[8],
          gap: spacing[3],
        }}
      >
        <PermissionGate allowedRoles={["RESEARCHER", "INTERNAL_OPS"]}>
          <PrivateScoringContent />
        </PermissionGate>

        <LegalFooter showLaws />
      </ScrollView>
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
  unitRow: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  unitChip: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
});
