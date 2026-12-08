import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  type LayoutChangeEvent,
  type StyleProp,
  type ViewStyle,
} from "react-native";
import { FlashList } from "@shopify/flash-list";
import { Gesture, GestureDetector } from "react-native-gesture-handler";
import Animated, {
  useAnimatedStyle,
  useSharedValue,
  withDecay,
  withTiming,
} from "react-native-reanimated";

import { useReducedMotion, useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE } from "@/utils/format-vn";
import { triggerFilterToggleHaptic } from "@/utils/haptics";
import { Button } from "./button";
import {
  StatementTrendBarSvg,
  type StatementTrendBarPoint,
} from "./charts/statement-trend-bar-svg";
import { CloseIcon } from "./icons";

export const PINNED_LEFT_COLUMN_WIDTH = 138;
export const DEFAULT_MIN_COL_WIDTH = 72;
const COMPACT_CELL_MAX_SCALE = 1.35;
const SCROLL_STEP_PX = 144;

export function resolvePinnedColumnWidth(minWidth?: number): number {
  if (typeof minWidth !== "number" || !Number.isFinite(minWidth)) {
    return DEFAULT_MIN_COL_WIDTH;
  }
  return Math.max(DEFAULT_MIN_COL_WIDTH, Math.round(minWidth));
}

export interface PinnedTableColumn<T> {
  readonly key: string;
  readonly label: string;
  readonly minWidth?: number;
  readonly align?: "left" | "right";
  readonly sortable?: boolean;
  readonly renderCell: (row: T, index: number) => React.ReactNode;
  readonly formatDetailValue?: (row: T) => string;
  readonly getNumericValue?: (row: T) => number | null | undefined;
  readonly isTaxonomyBoundary?: boolean;
}

export interface PinnedDataTableProps<T> {
  readonly data: readonly T[];
  readonly keyExtractor: (row: T, index: number) => string;
  readonly pinnedColumnHeader: string;
  readonly renderPinnedCell: (row: T, index: number) => React.ReactNode;
  readonly getRowTitle: (row: T) => string;
  readonly getRowSubtitle?: (row: T) => string | null;
  readonly columns: readonly PinnedTableColumn<T>[];
  readonly sortBy?: string;
  readonly sortDir?: "asc" | "desc";
  readonly onSortChange?: (columnKey: string) => void;
  readonly onRowPress?: (row: T) => void;
  readonly rowActionLabel?: string;
  readonly onEndReached?: () => void;
  readonly ListHeaderComponent?: React.ReactElement | null;
  readonly ListFooterComponent?: React.ReactElement | null;
  readonly ListEmptyComponent?: React.ReactElement | null;
  readonly style?: StyleProp<ViewStyle>;
  readonly testID?: string;
}

interface ResolvedColumn<T> extends PinnedTableColumn<T> {
  readonly resolvedWidth: number;
}

function clampValue(value: number, min: number, max: number): number {
  "worklet";
  return Math.min(max, Math.max(min, value));
}

export function PinnedDataTable<T>({
  data,
  keyExtractor,
  pinnedColumnHeader,
  renderPinnedCell,
  getRowTitle,
  getRowSubtitle,
  columns,
  sortBy,
  sortDir = "desc",
  onSortChange,
  onRowPress,
  rowActionLabel = "Mở hồ sơ doanh nghiệp",
  onEndReached,
  ListHeaderComponent,
  ListFooterComponent,
  ListEmptyComponent,
  style,
  testID,
}: PinnedDataTableProps<T>): React.ReactElement {
  const { colors, radius, spacing, typography, zIndex } = useTheme();
  const reducedMotion = useReducedMotion();

  const [containerWidth, setContainerWidth] = useState<number>(351);
  const [detailRow, setDetailRow] = useState<T | null>(null);

  const latestPropsRef = useRef({
    keyExtractor,
    getRowTitle,
    getRowSubtitle,
    renderPinnedCell,
  });
  useEffect(() => {
    latestPropsRef.current = {
      keyExtractor,
      getRowTitle,
      getRowSubtitle,
      renderPinnedCell,
    };
  }, [getRowSubtitle, getRowTitle, keyExtractor, renderPinnedCell]);

  const stableKeyExtractor = useCallback(
    (row: T, index: number) => latestPropsRef.current.keyExtractor(row, index),
    [],
  );

  const resolvedColumns = useMemo<readonly ResolvedColumn<T>[]>(
    () =>
      columns.map((col) => ({
        ...col,
        resolvedWidth: resolvePinnedColumnWidth(col.minWidth),
      })),
    [columns],
  );

  const totalRightWidth = useMemo(
    () => resolvedColumns.reduce((acc, col) => acc + col.resolvedWidth, 0),
    [resolvedColumns],
  );

  const rightViewportWidth = Math.max(120, containerWidth - PINNED_LEFT_COLUMN_WIDTH);
  const maxScrollX = Math.max(0, totalRightWidth - rightViewportWidth);

  const scrollX = useSharedValue(0);
  const panStartX = useSharedValue(0);

  const handleLayout = useCallback(
    (event: LayoutChangeEvent) => {
      const nextWidth = Math.round(event.nativeEvent.layout.width);
      if (nextWidth > 0 && nextWidth !== containerWidth) {
        setContainerWidth(nextWidth);
        const nextMax = Math.max(
          0,
          totalRightWidth - Math.max(120, nextWidth - PINNED_LEFT_COLUMN_WIDTH),
        );
        if (scrollX.get() > nextMax) {
          scrollX.set(nextMax);
        }
      }
    },
    [containerWidth, scrollX, totalRightWidth],
  );

  const panGesture = useMemo(
    () =>
      Gesture.Pan()
        .enabled(maxScrollX > 0)
        .hitSlop({ left: -PINNED_LEFT_COLUMN_WIDTH })
        .activeOffsetX([-15, 15])
        .failOffsetY([-10, 10])
        .onStart(() => {
          "worklet";
          panStartX.set(scrollX.get());
        })
        .onUpdate((event) => {
          "worklet";
          const next = clampValue(panStartX.get() - event.translationX, 0, maxScrollX);
          scrollX.set(next);
        })
        .onEnd((event) => {
          "worklet";
          scrollX.set(
            withDecay({
              velocity: -event.velocityX,
              clamp: [0, maxScrollX],
            }),
          );
        }),
    [maxScrollX, panStartX, scrollX],
  );

  const rightTrackAnimatedStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: -scrollX.get() }],
  }));

  const handleStepHorizontal = useCallback(
    (direction: -1 | 1) => {
      if (maxScrollX <= 0) return;
      const target = Math.min(
        maxScrollX,
        Math.max(0, scrollX.get() + direction * SCROLL_STEP_PX),
      );
      if (reducedMotion) {
        scrollX.set(target);
      } else {
        scrollX.set(withTiming(target, { duration: 180 }));
      }
    },
    [maxScrollX, reducedMotion, scrollX],
  );

  const handleOpenRowDetail = useCallback((row: T) => {
    void triggerFilterToggleHaptic();
    setDetailRow(row);
  }, []);

  const handleCloseDetail = useCallback(() => {
    setDetailRow(null);
  }, []);

  const detailTrendPoints = useMemo<readonly StatementTrendBarPoint[]>(() => {
    if (!detailRow) return [];
    const extracted = resolvedColumns
      .map((col) => {
        if (!col.getNumericValue) return null;
        const rawNum = col.getNumericValue(detailRow);
        const numeric =
          typeof rawNum === "number" && Number.isFinite(rawNum) ? rawNum : null;
        const formatted = col.formatDetailValue
          ? col.formatDetailValue(detailRow)
          : String(col.renderCell(detailRow, 0) ?? "—");
        return {
          key: col.key,
          label: col.label,
          value: numeric,
          formattedValue: formatted,
          isTaxonomyBoundary: col.isTaxonomyBoundary,
        };
      })
      .filter((item): item is NonNullable<typeof item> => item !== null);
    if (!extracted.some((item) => item.value !== null)) {
      return [];
    }
    const isoRe = /^\d{4}-\d{2}-\d{2}/;
    if (
      extracted.length >= 2 &&
      isoRe.test(extracted[0].key) &&
      isoRe.test(extracted[extracted.length - 1].key) &&
      extracted[0].key.localeCompare(extracted[extracted.length - 1].key) > 0
    ) {
      return [...extracted].reverse();
    }
    return extracted;
  }, [detailRow, resolvedColumns]);

  const maxCellScale = Math.min(
    COMPACT_CELL_MAX_SCALE,
    typography.numericRules.dynamicType.tableCellMaxScale,
  );

  const renderHeaderRow = () => (
    <View
      testID={testID ? `${testID}-header` : undefined}
      style={[
        styles.rowOuter,
        styles.headerOuter,
        {
          backgroundColor: colors.surface.surfaceMuted,
          borderColor: colors.border.strong,
        },
      ]}
    >
      <View
        style={[
          styles.pinnedCell,
          {
            width: PINNED_LEFT_COLUMN_WIDTH,
            backgroundColor: colors.surface.surfaceMuted,
            borderRightColor: colors.border.strong,
            paddingHorizontal: spacing["2_5"],
            zIndex: zIndex.pinnedColumn,
          },
        ]}
      >
        <Text
          numberOfLines={1}
          maxFontSizeMultiplier={maxCellScale}
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
            fontWeight: "700",
          }}
        >
          {pinnedColumnHeader}
        </Text>
      </View>

      <View style={styles.rightViewport}>
        <Animated.View
          style={[
            styles.rightTrack,
            { width: totalRightWidth },
            rightTrackAnimatedStyle,
          ]}
        >
          {resolvedColumns.map((col) => {
            const isSorted = sortBy === col.key;
            const sortGlyph = isSorted ? (sortDir === "asc" ? " ↑" : " ↓") : "";
            const headerContent = (
              <Text
                numberOfLines={1}
                maxFontSizeMultiplier={maxCellScale}
                style={{
                  color: isSorted ? colors.brand.accentInk : colors.ink.muted,
                  fontFamily: typography.fontFamily.sansPrimary,
                  fontSize: typography.scale.caption.fontSize,
                  lineHeight: typography.scale.caption.lineHeight,
                  fontWeight: "700",
                  textAlign: col.align === "left" ? "left" : "right",
                }}
              >
                {`${col.label}${sortGlyph}`}
              </Text>
            );

            if (col.sortable && onSortChange) {
              return (
                <Pressable
                  key={col.key}
                  testID={testID ? `${testID}-col-header-${col.key}` : undefined}
                  onPress={() => {
                    void triggerFilterToggleHaptic();
                    onSortChange(col.key);
                  }}
                  accessibilityRole="button"
                  accessibilityLabel={`Sắp xếp theo ${col.label}`}
                  style={({ pressed }) => [
                    styles.headerCell,
                    {
                      width: col.resolvedWidth,
                      paddingHorizontal: spacing[2],
                      backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                    },
                  ]}
                >
                  {headerContent}
                </Pressable>
              );
            }

            return (
              <View
                key={col.key}
                testID={testID ? `${testID}-col-header-${col.key}` : undefined}
                style={[
                  styles.headerCell,
                  {
                    width: col.resolvedWidth,
                    paddingHorizontal: spacing[2],
                  },
                  col.isTaxonomyBoundary
                    ? {
                        borderLeftWidth: 2,
                        borderLeftColor: colors.risk.mid,
                      }
                    : null,
                ]}
              >
                {headerContent}
                {col.isTaxonomyBoundary ? (
                  <Text
                    numberOfLines={1}
                    maxFontSizeMultiplier={maxCellScale}
                    style={{
                      color: colors.risk.mid,
                      fontFamily: typography.fontFamily.sansPrimary,
                      // optical: 9px taxonomy boundary tag under header period label
                      fontSize: 9,
                      fontWeight: "700",
                      textAlign: col.align === "left" ? "left" : "right",
                    }}
                  >
                    TT200→TT99
                  </Text>
                ) : null}
              </View>
            );
          })}
        </Animated.View>

        {maxScrollX > 0 ? (
          <View
            pointerEvents="none"
            style={[
              styles.scrollHintEdgeStrip,
              {
                backgroundColor: colors.surface.surfaceHover,
                borderLeftColor: colors.border.strong,
              },
            ]}
          />
        ) : null}
      </View>
    </View>
  );

  const renderRow = useCallback(
    ({ item, index }: { item: T; index: number }) => {
      const {
        keyExtractor: latestKeyExtractor,
        getRowTitle: latestGetRowTitle,
        renderPinnedCell: latestRenderPinnedCell,
      } = latestPropsRef.current;
      const rowKey = latestKeyExtractor(item, index);
      const rowTitle = latestGetRowTitle(item);
      const isEven = index % 2 === 0;
      const rowBg = isEven ? colors.surface.surface : colors.surface.canvas;

      return (
        <View
          testID={testID ? `${testID}-row-${rowKey}` : undefined}
          style={[
            styles.rowOuter,
            {
              backgroundColor: rowBg,
              borderBottomColor: colors.border.default,
            },
          ]}
        >
          <Pressable
            testID={testID ? `${testID}-row-pin-${rowKey}` : undefined}
            onPress={() => handleOpenRowDetail(item)}
            accessibilityRole="button"
            accessibilityLabel={`Xem chi tiết đầy đủ ${rowTitle}`}
            style={({ pressed }) => [
              styles.pinnedCell,
              {
                width: PINNED_LEFT_COLUMN_WIDTH,
                backgroundColor: pressed ? colors.surface.surfaceHover : rowBg,
                borderRightColor: colors.border.strong,
                paddingHorizontal: spacing["2_5"],
                zIndex: zIndex.pinnedColumn,
              },
            ]}
          >
            {latestRenderPinnedCell(item, index)}
          </Pressable>

          <Pressable
            onPress={() => handleOpenRowDetail(item)}
            accessibilityRole="button"
            accessibilityLabel={`Mở chi tiết dòng ${rowTitle}`}
            style={styles.rightViewport}
          >
            <Animated.View
              style={[
                styles.rightTrack,
                { width: totalRightWidth },
                rightTrackAnimatedStyle,
              ]}
            >
              {resolvedColumns.map((col) => {
                const rawNode = col.renderCell(item, index);
                const isPrimitive =
                  typeof rawNode === "string" || typeof rawNode === "number";

                return (
                  <View
                    key={col.key}
                    style={[
                      styles.dataCell,
                      {
                        width: col.resolvedWidth,
                        paddingHorizontal: spacing[2],
                        alignItems: col.align === "left" ? "flex-start" : "flex-end",
                      },
                      col.isTaxonomyBoundary
                        ? {
                            borderLeftWidth: 2,
                            borderLeftColor: colors.risk.mid,
                          }
                        : null,
                    ]}
                  >
                    {isPrimitive ? (
                      <Text
                        testID={
                          testID ? `${testID}-cell-${rowKey}-${col.key}` : undefined
                        }
                        numberOfLines={1}
                        maxFontSizeMultiplier={maxCellScale}
                        style={[
                          TABULAR_NUMS_STYLE,
                          {
                            color: colors.ink.primary,
                            fontFamily: typography.fontFamily.monoPrimary,
                            fontSize: typography.scale.monoCell.fontSize,
                            lineHeight: typography.scale.monoCell.lineHeight,
                            fontWeight: "500",
                            textAlign: col.align === "left" ? "left" : "right",
                          },
                        ]}
                      >
                        {String(rawNode)}
                      </Text>
                    ) : (
                      rawNode
                    )}
                  </View>
                );
              })}
            </Animated.View>
          </Pressable>
        </View>
      );
    },
    [
      colors.border.default,
      colors.border.strong,
      colors.ink.primary,
      colors.risk.mid,
      colors.surface.canvas,
      colors.surface.surface,
      colors.surface.surfaceHover,
      handleOpenRowDetail,
      maxCellScale,
      resolvedColumns,
      rightTrackAnimatedStyle,
      spacing,
      testID,
      totalRightWidth,
      typography.fontFamily.monoPrimary,
      typography.scale.monoCell.fontSize,
      typography.scale.monoCell.lineHeight,
      zIndex.pinnedColumn,
    ],
  );

  const webWheelProps =
    Platform.OS === "web"
      ? ({
          onWheel: (event: {
            nativeEvent?: { deltaX?: number; deltaY?: number; shiftKey?: boolean };
          }) => {
            const dx = event.nativeEvent?.deltaX ?? 0;
            const dy = event.nativeEvent?.deltaY ?? 0;
            const delta = Math.abs(dx) > 0 ? dx : event.nativeEvent?.shiftKey ? dy : 0;
            if (delta !== 0 && maxScrollX > 0) {
              const next = Math.min(maxScrollX, Math.max(0, scrollX.get() + delta));
              scrollX.set(next);
            }
          },
        } as Record<string, unknown>)
      : {};

  return (
    <View
      testID={testID}
      onLayout={handleLayout}
      style={[
        styles.tableContainer,
        {
          borderColor: colors.border.default,
          borderRadius: radius.lg,
          backgroundColor: colors.surface.surface,
        },
        style,
      ]}
    >
      {maxScrollX > 0 ? (
        <View
          style={[
            styles.scrollHintBanner,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderBottomColor: colors.border.default,
              paddingHorizontal: spacing[3],
              paddingVertical: spacing["1_5"],
            },
          ]}
        >
          <Text
            maxFontSizeMultiplier={maxCellScale}
            style={{
              color: colors.ink.subtle,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.caption.fontSize,
              flex: 1,
            }}
          >
            Vuốt ngang vùng số liệu để xem thêm · Chạm dòng để xem cỡ chữ lớn
          </Text>
          <View style={[styles.hintButtons, { gap: spacing[1] }]}>
            <Pressable
              onPress={() => handleStepHorizontal(-1)}
              hitSlop={8}
              accessibilityRole="button"
              accessibilityLabel="Cuộn bảng sang trái"
              style={[
                styles.stepBtn,
                {
                  borderColor: colors.border.strong,
                  borderRadius: radius.sm,
                  backgroundColor: colors.surface.surface,
                },
              ]}
            >
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.monoCell.fontSize,
                  fontWeight: "700",
                }}
              >
                ‹
              </Text>
            </Pressable>
            <Pressable
              onPress={() => handleStepHorizontal(1)}
              hitSlop={8}
              accessibilityRole="button"
              accessibilityLabel="Cuộn bảng sang phải"
              style={[
                styles.stepBtn,
                {
                  borderColor: colors.border.strong,
                  borderRadius: radius.sm,
                  backgroundColor: colors.surface.surface,
                },
              ]}
            >
              <Text
                style={{
                  color: colors.ink.primary,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.monoCell.fontSize,
                  fontWeight: "700",
                }}
              >
                ›
              </Text>
            </Pressable>
          </View>
        </View>
      ) : null}

      <GestureDetector gesture={panGesture} touchAction="pan-y">
        <View style={styles.flexOne} {...webWheelProps}>
          {renderHeaderRow()}

          <FlashList
            data={data}
            keyExtractor={stableKeyExtractor}
            renderItem={renderRow}
            ListHeaderComponent={ListHeaderComponent}
            ListFooterComponent={ListFooterComponent}
            ListEmptyComponent={ListEmptyComponent}
            onEndReached={onEndReached}
            onEndReachedThreshold={0.4}
          />
        </View>
      </GestureDetector>

      <Modal
        transparent
        statusBarTranslucent
        navigationBarTranslucent
        visible={detailRow !== null}
        animationType={reducedMotion ? "none" : "fade"}
        onRequestClose={handleCloseDetail}
      >
        <View
          testID={testID ? `${testID}-detail-modal` : "pinned-table-detail-modal"}
          accessibilityViewIsModal
          style={[styles.modalOverlay, { backgroundColor: colors.surface.scrim }]}
        >
          <Pressable
            testID={testID ? `${testID}-detail-backdrop` : "pinned-table-detail-backdrop"}
            onPress={handleCloseDetail}
            accessibilityRole="button"
            accessibilityLabel="Đóng chi tiết hàng"
            style={StyleSheet.absoluteFill}
          />
          <View
            style={[
              styles.modalCard,
              {
                backgroundColor: colors.surface.surface,
                borderColor: colors.border.default,
                borderRadius: radius.xl,
                padding: spacing[4],
                gap: spacing[3],
              },
            ]}
          >
            <View style={[styles.modalHeader, { gap: spacing[2] }]}>
              <View style={styles.modalTitleCol}>
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.screenTitle.fontSize,
                    lineHeight: typography.scale.screenTitle.lineHeight,
                    fontWeight: "700",
                  }}
                >
                  {detailRow ? getRowTitle(detailRow) : ""}
                </Text>
                {detailRow && getRowSubtitle?.(detailRow) ? (
                  <Text
                    style={{
                      color: colors.ink.muted,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.bodyCompact.fontSize,
                      lineHeight: typography.scale.bodyCompact.lineHeight,
                      marginTop: 2,
                    }}
                  >
                    {getRowSubtitle(detailRow)}
                  </Text>
                ) : null}
              </View>

              <Pressable
                testID={testID ? `${testID}-detail-close` : "pinned-table-detail-close"}
                onPress={handleCloseDetail}
                accessibilityRole="button"
                accessibilityLabel="Đóng chi tiết dòng"
                style={({ pressed }) => [
                  styles.modalCloseBtn,
                  {
                    borderRadius: radius.md,
                    backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
                  },
                ]}
              >
                <CloseIcon size={18} color={colors.ink.muted} />
              </Pressable>
            </View>

            <ScrollView style={styles.modalScroll} contentContainerStyle={{ gap: spacing[2] }}>
              {detailTrendPoints.length > 0 ? (
                <StatementTrendBarSvg
                  testID={
                    testID ? `${testID}-detail-trend` : "pinned-table-detail-trend"
                  }
                  points={detailTrendPoints}
                />
              ) : null}
              {detailRow
                ? resolvedColumns.map((col) => {
                    const valueText = col.formatDetailValue
                      ? col.formatDetailValue(detailRow)
                      : col.renderCell(detailRow, 0);
                    return (
                      <View
                        key={col.key}
                        style={[
                          styles.detailItemRow,
                          {
                            borderBottomColor: colors.border.default,
                            paddingVertical: spacing[2],
                          },
                        ]}
                      >
                        <Text
                          style={{
                            color: colors.ink.muted,
                            fontFamily: typography.fontFamily.sansPrimary,
                            fontSize: typography.scale.body.fontSize,
                            lineHeight: typography.scale.body.lineHeight,
                            flex: 1,
                            paddingRight: spacing[2],
                          }}
                        >
                          {col.label}
                        </Text>
                        {typeof valueText === "string" || typeof valueText === "number" ? (
                          <Text
                            selectable
                            style={[
                              TABULAR_NUMS_STYLE,
                              {
                                color: colors.ink.primary,
                                fontFamily: typography.fontFamily.monoPrimary,
                                fontSize: typography.scale.body.fontSize,
                                lineHeight: typography.scale.body.lineHeight,
                                fontWeight: "700",
                              },
                            ]}
                          >
                            {String(valueText)}
                          </Text>
                        ) : (
                          valueText
                        )}
                      </View>
                    );
                  })
                : null}
            </ScrollView>

            <View style={[styles.modalActions, { gap: spacing[2] }]}>
              <Button
                title="Đóng"
                variant="secondary"
                size="md"
                onPress={handleCloseDetail}
                style={styles.flexOne}
              />
              {onRowPress && detailRow ? (
                <Button
                  testID={
                    testID ? `${testID}-detail-open-company` : "pinned-table-detail-open"
                  }
                  title={rowActionLabel}
                  variant="primary"
                  size="md"
                  onPress={() => {
                    const target = detailRow;
                    setDetailRow(null);
                    onRowPress(target);
                  }}
                  style={styles.flexOne}
                />
              ) : null}
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = StyleSheet.create({
  flexOne: {
    flex: 1,
  },
  tableContainer: {
    flex: 1,
    borderWidth: 1,
    borderCurve: "continuous",
    overflow: "hidden",
  },
  scrollHintBanner: {
    flexDirection: "row",
    alignItems: "center",
    borderBottomWidth: 1,
  },
  hintButtons: {
    flexDirection: "row",
    alignItems: "center",
  },
  stepBtn: {
    minWidth: 28,
    minHeight: 28,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
  rowOuter: {
    flexDirection: "row",
    alignItems: "stretch",
    minHeight: 52,
    borderBottomWidth: 1,
  },
  headerOuter: {
    minHeight: 44,
  },
  pinnedCell: {
    justifyContent: "center",
    borderRightWidth: 1,
    flexShrink: 0,
  },
  rightViewport: {
    flex: 1,
    overflow: "hidden",
    position: "relative",
    justifyContent: "center",
  },
  rightTrack: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: 44,
  },
  headerCell: {
    minHeight: 44,
    justifyContent: "center",
  },
  dataCell: {
    minHeight: 52,
    justifyContent: "center",
  },
  scrollHintEdgeStrip: {
    position: "absolute",
    right: 0,
    top: 0,
    bottom: 0,
    width: 4,
    borderLeftWidth: 1,
    opacity: 0.75,
  },
  modalOverlay: {
    flex: 1,
    justifyContent: "center",
    alignItems: "center",
    padding: 16,
  },
  modalCard: {
    width: "100%",
    maxWidth: 440,
    maxHeight: "82%",
    borderWidth: 1,
    borderCurve: "continuous",
  },
  modalHeader: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
  },
  modalTitleCol: {
    flex: 1,
    minWidth: 0,
  },
  modalCloseBtn: {
    width: 44,
    height: 44,
    alignItems: "center",
    justifyContent: "center",
  },
  modalScroll: {
    flexGrow: 0,
  },
  detailItemRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    borderBottomWidth: 1,
  },
  modalActions: {
    flexDirection: "row",
    alignItems: "center",
  },
});
