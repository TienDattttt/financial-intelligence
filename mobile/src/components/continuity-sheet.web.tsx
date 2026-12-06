import React, { useCallback, useImperativeHandle, useRef, useState } from "react";
import {
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type DimensionValue,
  type ScrollViewProps,
} from "react-native";

import { useReducedMotion, useTheme } from "@/theme/theme-context";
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

function resolveDetentDimension(detent: string | number): DimensionValue {
  if (typeof detent === "number") {
    return detent;
  }
  if (/^\d+(?:\.\d+)?%$/.test(detent)) {
    return detent as `${number}%`;
  }
  return "58%";
}

export const ContinuitySheetScrollView = ScrollView;
export const ContinuitySheetView = View;
export const ContinuitySheetTextInput = TextInput;

export function useContinuityBottomSheetScrollable<
  T extends ScrollViewProps = ScrollViewProps,
>() {
  return useCallback(
    (props: T, _ref?: never): React.ReactElement<T> =>
      React.createElement(ScrollView, props) as unknown as React.ReactElement<T>,
    [],
  );
}

export function ContinuitySheet({
  sheetRef,
  snapPoints = DEFAULT_SNAP_POINTS,
  initialSnapIndex = 1,
  onDismiss,
  title,
  subtitle,
  headerRight,
  children,
  testID,
}: ContinuitySheetProps): React.ReactElement {
  const { colors, radius, spacing, typography, zIndex } = useTheme();
  const reducedMotion = useReducedMotion();
  const [visible, setVisible] = useState(false);
  const [snapIndex, setSnapIndex] = useState(initialSnapIndex);
  const visibleRef = useRef(false);

  const maxSnapIndex = Math.max(0, snapPoints.length - 1);
  const clampedInitialIndex = Math.min(Math.max(initialSnapIndex, 0), maxSnapIndex);
  const collapsedSnapIndex =
    clampedInitialIndex < maxSnapIndex
      ? clampedInitialIndex
      : Math.max(0, clampedInitialIndex - 1);

  const handleDismiss = useCallback(() => {
    if (!visibleRef.current) {
      return;
    }
    visibleRef.current = false;
    setVisible(false);
    onDismiss?.();
  }, [onDismiss]);

  const handleToggleDetent = useCallback(() => {
    if (snapPoints.length <= 1) {
      return;
    }
    setSnapIndex((prev) => (prev === maxSnapIndex ? collapsedSnapIndex : maxSnapIndex));
  }, [collapsedSnapIndex, maxSnapIndex, snapPoints.length]);

  useImperativeHandle(
    sheetRef,
    () => ({
      present: () => {
        visibleRef.current = true;
        setSnapIndex(clampedInitialIndex);
        setVisible(true);
      },
      dismiss: handleDismiss,
      close: handleDismiss,
      snapToIndex: (index: number) => {
        if (index < 0) {
          handleDismiss();
        } else {
          visibleRef.current = true;
          setSnapIndex(index);
          setVisible(true);
        }
      },
    }),
    [clampedInitialIndex, handleDismiss],
  );

  const selectedDetent =
    snapPoints[Math.min(Math.max(snapIndex, 0), snapPoints.length - 1)] ?? "58%";
  const resolvedDetent = resolveDetentDimension(selectedDetent);

  return (
    <Modal
      transparent
      visible={visible}
      animationType={reducedMotion ? "none" : "fade"}
      onRequestClose={handleDismiss}
    >
      <View style={[styles.backdropRoot, { zIndex: zIndex.bottomSheet }]}>
        <Pressable
          testID={testID ? `${testID}-backdrop` : "continuity-sheet-backdrop"}
          onPress={handleDismiss}
          accessibilityRole="button"
          accessibilityLabel="Đóng bảng chi tiết"
          style={[StyleSheet.absoluteFillObject, { backgroundColor: colors.surface.scrim }]}
        />

        <KeyboardAvoidingView
          behavior={Platform.OS === "ios" ? "padding" : undefined}
          style={styles.keyboardWrap}
          pointerEvents="box-none"
        >
          <View
            testID={testID}
            accessibilityViewIsModal
            style={[
              styles.sheetCard,
              {
                backgroundColor: colors.surface.surface,
                borderColor: colors.border.default,
                borderTopLeftRadius: radius.sheetTop,
                borderTopRightRadius: radius.sheetTop,
                height: resolvedDetent,
                maxHeight: resolvedDetent,
                minHeight: 240,
              },
            ]}
          >
            {snapPoints.length > 1 ? (
              <Pressable
                testID={testID ? `${testID}-handle-btn` : "continuity-sheet-handle-btn"}
                onPress={handleToggleDetent}
                accessibilityRole="button"
                accessibilityLabel="Mở rộng hoặc thu gọn bảng"
                style={({ pressed }) => [
                  styles.handleRow,
                  {
                    paddingTop: spacing[2],
                    paddingBottom: spacing[1],
                    backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                  },
                ]}
              >
                <View
                  style={[
                    styles.handleBar,
                    {
                      backgroundColor: colors.surface.sheetHandle,
                      borderRadius: radius.pill,
                    },
                  ]}
                />
              </Pressable>
            ) : (
              <View style={[styles.handleRow, { paddingTop: spacing[2], paddingBottom: spacing[1] }]}>
                <View
                  style={[
                    styles.handleBar,
                    {
                      backgroundColor: colors.surface.sheetHandle,
                      borderRadius: radius.pill,
                    },
                  ]}
                />
              </View>
            )}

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
                    onPress={handleDismiss}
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
        </KeyboardAvoidingView>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdropRoot: {
    flex: 1,
    justifyContent: "flex-end",
  },
  keyboardWrap: {
    flex: 1,
    justifyContent: "flex-end",
    alignItems: "center",
  },
  sheetCard: {
    width: "100%",
    maxWidth: 640,
    borderTopWidth: 1,
    borderLeftWidth: 1,
    borderRightWidth: 1,
    overflow: "hidden",
  },
  handleRow: {
    alignItems: "center",
    justifyContent: "center",
  },
  handleBar: {
    width: 36,
    height: 4,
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
