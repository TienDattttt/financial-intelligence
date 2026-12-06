import React from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";

import { ContinuityTopBar, LegalFooter, SkeletonShimmer } from "@/components";
import { useTheme } from "@/theme/theme-context";

export default function ScreenerTabStub(): React.ReactElement {
  const { colors, spacing, typography } = useTheme();

  return (
    <View style={[styles.flex, { backgroundColor: colors.surface.canvas }]}>
      <ContinuityTopBar variant="root" />
      <ScrollView
        style={styles.flex}
        contentContainerStyle={{
          padding: spacing.semantic.gutterStandard390,
          gap: spacing[3],
        }}
      >
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.screenTitle.fontSize,
            lineHeight: typography.scale.screenTitle.lineHeight,
            fontWeight: "700",
          }}
        >
          Sàng lọc doanh nghiệp
        </Text>
        <SkeletonShimmer height={96} />
        <LegalFooter />
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
});
