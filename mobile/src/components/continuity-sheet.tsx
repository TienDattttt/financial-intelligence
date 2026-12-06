import React, { useCallback, useMemo } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
  BottomSheetTextInput,
  BottomSheetView,
  useBottomSheetScrollableCreator,
  type BottomSheetBackdropProps,
} from "@gorhom/bottom-sheet";
import { FullWindowOverlay } from "react-native-screens";

import { useTheme } from "@/theme/theme-context";
import { triggerFilterToggleHaptic } from "@/utils/haptics";
import { CloseIcon } from "./icons";

export interface ContinuitySheetRef {
  present: () => void;
  dismiss: () => void;
  snapToIndex?: (index: number) => void;
  close?: () => void;
}

export interface ContinuitySheetProps {
  readonly sheetRef: React.RefObject<ContinuitySheetRef | null>;
  readonly snapPoints?: (string | number)[];
  readonly initialSnapIndex?: number;
  readonly onDismiss?: () => void;
  readonly title?: string;
  readonly subtitle?: string;
  readonly headerRight?: React.ReactNode;
  readonly keyboardBehavior?: "extend" | "fillParent" | "interactive";
  readonly children: React.ReactNode;
  readonly testID?: string;
}

const DEFAULT_SNAP_POINTS: (string | number)[] = ["36%", "58%", "92%"];

export const ContinuitySheetScrollView = BottomSheetScrollView;
export const ContinuitySheetView = BottomSheetView;
export const ContinuitySheetTextInput = BottomSheetTextInput;

export function useContinuityBottomSheetScrollable<T = Record<string, unknown>>() {
  return useBottomSheetScrollableCreator<T>();
}

export function ContinuitySheet({
  sheetRef,
  snapPoints = DEFAULT_SNAP_POINTS,
  initialSnapIndex = 1,
  onDismiss,
  title,
  subtitle,
  headerRight,
  keyboardBehavior = "interactive",
  children,
  testID,
}: ContinuitySheetProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const memoSnapPoints = useMemo(() => snapPoints, [snapPoints]);

  const handleClose = useCallback(() => {
    sheetRef.current?.dismiss();
  }, [sheetRef]);

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop
        {...props}
        appearsOnIndex={0}
        disappearsOnIndex={-1}
        pressBehavior="close"
        opacity={1}
        style={[props.style, { backgroundColor: colors.surface.scrim }]}
      />
    ),
    [colors.surface.scrim],
  );

  const renderIosOverlay = useCallback(
    (overlayProps: { children?: React.ReactNode }) => (
      <FullWindowOverlay>{overlayProps.children}</FullWindowOverlay>
    ),
    [],
  );

  const handleChange = useCallback((index: number) => {
    if (index >= 0) {
      void triggerFilterToggleHaptic();
    }
  }, []);

  return (
    <BottomSheetModal
      ref={sheetRef as React.RefObject<BottomSheetModal>}
      index={initialSnapIndex}
      snapPoints={memoSnapPoints}
      enableDynamicSizing={false}
      enablePanDownToClose={true}
      enableDismissOnClose={true}
      keyboardBehavior={keyboardBehavior}
      keyboardBlurBehavior="restore"
      enableBlurKeyboardOnGesture={true}
      backdropComponent={renderBackdrop}
      containerComponent={Platform.OS === "ios" ? renderIosOverlay : undefined}
      onChange={handleChange}
      onDismiss={onDismiss}
      backgroundStyle={{
        backgroundColor: colors.surface.surface,
        borderTopLeftRadius: radius.sheetTop,
        borderTopRightRadius: radius.sheetTop,
        borderTopWidth: 1,
        borderColor: colors.border.default,
      }}
      handleIndicatorStyle={{
        backgroundColor: colors.surface.sheetHandle,
        width: 36,
        height: 4,
        borderRadius: radius.pill,
      }}
    >
      <View testID={testID} style={styles.sheetContainer}>
        {title || headerRight ? (
          <View
            style={[
              styles.header,
              {
                borderBottomColor: colors.border.default,
                paddingHorizontal: spacing[4],
                paddingBottom: spacing["2_5"],
                gap: spacing[2],
              },
            ]}
          >
            <View style={styles.headerTextCol}>
              {title ? (
                <Text
                  numberOfLines={1}
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.screenTitle.fontSize,
                    lineHeight: typography.scale.screenTitle.lineHeight,
                    fontWeight: "700",
                  }}
                >
                  {title}
                </Text>
              ) : null}
              {subtitle ? (
                <Text
                  numberOfLines={2}
                  style={{
                    color: colors.ink.muted,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.bodyCompact.fontSize,
                    lineHeight: typography.scale.bodyCompact.lineHeight,
                  }}
                >
                  {subtitle}
                </Text>
              ) : null}
            </View>

            <View style={[styles.headerRightCol, { gap: spacing[1] }]}>
              {headerRight}
              <Pressable
                testID={testID ? `${testID}-close-btn` : "continuity-sheet-close-btn"}
                onPress={handleClose}
                accessibilityRole="button"
                accessibilityLabel="Đóng bảng chi tiết"
                style={({ pressed }) => [
                  styles.closeBtn,
                  {
                    borderRadius: radius.md,
                    backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                  },
                ]}
              >
                <CloseIcon size={18} color={colors.ink.muted} />
              </Pressable>
            </View>
          </View>
        ) : null}

        <View style={styles.body}>{children}</View>
      </View>
    </BottomSheetModal>
  );
}

const styles = StyleSheet.create({
  sheetContainer: {
    flex: 1,
  },
  header: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderBottomWidth: 1,
  },
  headerTextCol: {
    flex: 1,
    flexShrink: 1,
    minWidth: 0,
  },
  headerRightCol: {
    flexDirection: "row",
    alignItems: "center",
  },
  closeBtn: {
    width: 44,
    height: 44,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  body: {
    flex: 1,
    minHeight: 0,
  },
});
