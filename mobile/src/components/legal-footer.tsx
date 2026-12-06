import React from "react";
import { StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";

import {
  COMPLIANCE_DISCLAIMER_VI,
  COMPLIANCE_LAW_REFERENCES_VI,
} from "@/compliance/legal";
import { useTheme } from "@/theme/theme-context";

export interface LegalFooterProps {
  readonly showLaws?: boolean;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

export function LegalFooter({
  showLaws = false,
  style,
  testID,
}: LegalFooterProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const bodyMaxScale = typography.numericRules.dynamicType.bodyMaxScale;

  return (
    <View
      testID={testID ?? "legal-footer"}
      style={[
        styles.container,
        {
          borderTopColor: colors.border.default,
          backgroundColor: colors.surface.surfaceMuted,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing["1_5"],
        },
        style,
      ]}
    >
      <Text
        selectable
        maxFontSizeMultiplier={bodyMaxScale}
        style={{
          color: colors.ink.subtle,
          fontFamily: typography.fontFamily.sansPrimary,
          fontSize: typography.scale.caption.fontSize,
          lineHeight: typography.scale.caption.lineHeight,
        }}
      >
        {COMPLIANCE_DISCLAIMER_VI}
      </Text>

      {showLaws ? (
        <Text
          maxFontSizeMultiplier={bodyMaxScale}
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
            fontWeight: "500",
          }}
        >
          {`Căn cứ tham chiếu: ${COMPLIANCE_LAW_REFERENCES_VI.join(" · ")}`}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    borderTopWidth: 1,
    borderCurve: "continuous",
  },
});
