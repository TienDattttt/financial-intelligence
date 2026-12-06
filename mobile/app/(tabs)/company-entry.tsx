import React from "react";
import { StyleSheet, View } from "react-native";

import { useTheme } from "@/theme/theme-context";

/**
 * Inert Tab 3 route entry. Navigation to `/companies/[ticker]` is intercepted
 * in `(tabs)/_layout.tsx` via `listeners.tabPress` so back navigation never loops.
 */
export default function CompanyEntryPlaceholder(): React.ReactElement {
  const { colors } = useTheme();
  return <View style={[styles.container, { backgroundColor: colors.surface.canvas }]} />;
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
});
