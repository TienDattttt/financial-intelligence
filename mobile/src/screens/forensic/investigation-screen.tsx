import React, { useContext } from "react";
import {
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  View,
  useWindowDimensions,
} from "react-native";
import { useRouter, type Href } from "expo-router";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";

import { FORENSIC_ANALYST_ROLES } from "@/api/queries/forensic-agent";
import {
  ContinuityTopBar,
  EmptyState,
  LegalFooter,
  PermissionGate,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { InvestigationBody } from "./investigation-body";

const ZERO_INSETS = { top: 0, bottom: 0, left: 0, right: 0 };
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface InvestigationScreenProps {
  readonly runId?: string | null;
}

export function InvestigationScreen({ runId }: InvestigationScreenProps): React.ReactElement {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const insets = useContext(SafeAreaInsetsContext) ?? ZERO_INSETS;
  const { colors, platform, spacing } = useTheme();
  const isCompactPhone = width <= platform.breakpoints.compactPhone + 8;
  const gutter = isCompactPhone
    ? spacing.semantic.gutterCompact375
    : spacing.semantic.gutterStandard390;

  const cleanRunId = typeof runId === "string" ? runId.trim() : "";
  const isValidUuid = UUID_RE.test(cleanRunId);

  return (
    <View
      testID="forensic-investigation-screen"
      style={[styles.flexOne, { backgroundColor: colors.surface.canvas }]}
    >
      <ContinuityTopBar
        variant="push"
        title="Hồ sơ điều tra AI"
        subtitle="Cảnh báo sớm định lượng có kiểm chứng"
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
          <PermissionGate allowedRoles={FORENSIC_ANALYST_ROLES}>
            {isValidUuid ? (
              <InvestigationBody runId={cleanRunId} />
            ) : (
              <View style={{ gap: spacing[3] }}>
                <EmptyState
                  testID="forensic-invalid-run-id"
                  title="Mã phiên điều tra không hợp lệ"
                  description="Vui lòng mở hồ sơ điều tra từ trang doanh nghiệp hoặc hộp thư cảnh báo."
                  actionLabel="Về hộp thư cảnh báo"
                  onAction={() => router.replace("/alerts" as Href)}
                />
                <LegalFooter showLaws />
              </View>
            )}
          </PermissionGate>
        </ScrollView>
      </KeyboardAvoidingView>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: { flex: 1, minWidth: 0 },
});
