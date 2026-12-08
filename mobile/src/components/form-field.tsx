import React, { useCallback, useRef, useState } from "react";
import {
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
  type StyleProp,
  type TextInputProps,
  type ViewStyle,
} from "react-native";

import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatNumberVi } from "@/utils/format-vn";
import { ContinuitySheetTextInput } from "./continuity-sheet";
import { CheckMarkIcon, CloseIcon, EyeToggleIcon } from "./icons";

export type FormFieldVariant = "text" | "password" | "resetToken";

export interface FormFieldProps extends Omit<TextInputProps, "style"> {
  readonly label: string;
  readonly variant?: FormFieldVariant;
  readonly errorText?: string | null;
  readonly helperText?: string;
  readonly rightAction?: React.ReactNode;
  readonly monospace?: boolean;
  readonly inSheet?: boolean;
  readonly containerStyle?: StyleProp<ViewStyle>;
  readonly onClear?: () => void;
}

export function FormField({
  label,
  variant = "text",
  errorText,
  helperText,
  rightAction,
  monospace = false,
  inSheet = false,
  containerStyle,
  onClear,
  value,
  onChangeText,
  secureTextEntry,
  onFocus,
  onBlur,
  testID,
  ...inputProps
}: FormFieldProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [focused, setFocused] = useState(false);
  const [passwordVisible, setPasswordVisible] = useState(false);

  const isPassword = variant === "password" || Boolean(secureTextEntry);
  const isResetToken = variant === "resetToken";
  const useMono = monospace || isResetToken;

  const handleWebPasteToken = useCallback(async () => {
    if (
      Platform.OS === "web" &&
      typeof navigator !== "undefined" &&
      navigator.clipboard?.readText
    ) {
      try {
        const text = await navigator.clipboard.readText();
        const cleaned = text.trim();
        if (cleaned) {
          onChangeText?.(cleaned);
        }
      } catch {
        // Ignore clipboard permission denials cleanly.
      }
    }
  }, [onChangeText]);

  const borderColor = errorText
    ? colors.risk.high
    : focused
      ? colors.brand.accentInk
      : colors.border.strong;

  const InputComponent = inSheet ? ContinuitySheetTextInput : TextInput;

  return (
    <View style={[{ gap: spacing["1_5"] }, containerStyle]}>
      <View style={styles.labelRow}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.label.fontSize,
            lineHeight: typography.scale.label.lineHeight,
            fontWeight: "600",
          }}
        >
          {label}
        </Text>
        {rightAction}
      </View>

      <View
        style={[
          styles.inputWrap,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderColor,
            borderRadius: radius.md,
          },
        ]}
      >
        <InputComponent
          {...inputProps}
          testID={testID}
          value={value}
          onChangeText={onChangeText}
          secureTextEntry={isPassword ? !passwordVisible : false}
          autoCapitalize={
            inputProps.autoCapitalize ?? (isPassword || isResetToken ? "none" : "sentences")
          }
          autoCorrect={
            inputProps.autoCorrect ?? !(isPassword || isResetToken)
          }
          placeholderTextColor={colors.ink.subtle}
          onFocus={(e) => {
            setFocused(true);
            onFocus?.(e);
          }}
          onBlur={(e) => {
            setFocused(false);
            onBlur?.(e);
          }}
          style={[
            styles.input,
            useMono ? TABULAR_NUMS_STYLE : undefined,
            {
              color: colors.ink.primary,
              fontFamily: useMono
                ? typography.fontFamily.monoPrimary
                : typography.fontFamily.sansPrimary,
              fontSize: isResetToken
                ? typography.scale.monoCell.fontSize
                : typography.scale.body.fontSize,
              paddingHorizontal: spacing[3],
            },
          ]}
        />

        {isPassword ? (
          <Pressable
            testID={testID ? `${testID}-toggle-visibility` : undefined}
            onPress={() => setPasswordVisible((prev) => !prev)}
            accessibilityRole="button"
            accessibilityLabel={passwordVisible ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
            style={({ pressed }) => [
              styles.iconActionBtn,
              {
                backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
              },
            ]}
          >
            <EyeToggleIcon color={colors.ink.muted} visible={passwordVisible} />
          </Pressable>
        ) : null}

        {isResetToken && Platform.OS === "web" && !value ? (
          <Pressable
            testID={testID ? `${testID}-paste-btn` : undefined}
            onPress={() => {
              void handleWebPasteToken();
            }}
            accessibilityRole="button"
            accessibilityLabel="Dán mã đặt lại mật khẩu"
            style={({ pressed }) => [
              styles.textActionBtn,
              {
                paddingHorizontal: spacing["2_5"],
                backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
              },
            ]}
          >
            <Text
              style={{
                color: colors.brand.accentInk,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "600",
              }}
            >
              Dán
            </Text>
          </Pressable>
        ) : null}

        {isResetToken && Boolean(value) ? (
          <Pressable
            testID={testID ? `${testID}-clear-btn` : undefined}
            onPress={() => {
              if (onClear) {
                onClear();
              } else {
                onChangeText?.("");
              }
            }}
            accessibilityRole="button"
            accessibilityLabel="Xóa mã đặt lại"
            style={({ pressed }) => [
              styles.iconActionBtn,
              {
                backgroundColor: pressed ? colors.surface.surfaceHover : "transparent",
              },
            ]}
          >
            <CloseIcon size={16} color={colors.ink.muted} />
          </Pressable>
        ) : null}
      </View>

      {errorText ? (
        <Text
          accessibilityLiveRegion="polite"
          style={{
            color: colors.risk.high,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          {errorText}
        </Text>
      ) : helperText ? (
        <Text
          style={{
            color: colors.ink.muted,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          {helperText}
        </Text>
      ) : null}
    </View>
  );
}

export interface NumericDirectInputProps {
  readonly label: string;
  readonly value: number;
  readonly min: number;
  readonly max: number;
  readonly step?: number;
  readonly unit?: string;
  readonly decimals?: number;
  readonly onChangeValue: (nextValue: number) => void;
  readonly helperText?: string;
  readonly testID?: string;
}

export function NumericDirectInput({
  label,
  value,
  min,
  max,
  step = 1,
  unit = "",
  decimals = 0,
  onChangeValue,
  helperText,
  testID,
}: NumericDirectInputProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();
  const [draftText, setDraftText] = useState<string | null>(null);
  const [trackWidth, setTrackWidth] = useState<number>(0);
  const draftTextRef = useRef<string | null>(null);

  const clampValue = useCallback(
    (raw: number): number => {
      if (!Number.isFinite(raw)) return value;
      const clamped = Math.min(max, Math.max(min, raw));
      const factor = Math.pow(10, decimals);
      return Math.round(clamped * factor) / factor;
    },
    [decimals, max, min, value],
  );

  const updateFromLocationX = useCallback(
    (locationX: number) => {
      if (trackWidth <= 0 || max <= min || !Number.isFinite(locationX)) {
        return;
      }
      const ratioPos = Math.min(1, Math.max(0, locationX / trackWidth));
      const raw = min + ratioPos * (max - min);
      const safeStep = step > 0 ? step : 1;
      const snapped = Math.round(raw / safeStep) * safeStep;
      const next = clampValue(snapped);
      if (next !== value) {
        onChangeValue(next);
      }
    },
    [clampValue, max, min, onChangeValue, step, trackWidth, value],
  );

  const ratio = max > min ? Math.min(1, Math.max(0, (value - min) / (max - min))) : 0;
  const fillPct = Math.round(ratio * 100);

  const handleChangeDraft = useCallback((nextText: string) => {
    draftTextRef.current = nextText;
    setDraftText(nextText);
  }, []);

  const commitDraft = useCallback(() => {
    const rawDraft = draftTextRef.current;
    if (rawDraft === null) {
      return;
    }
    draftTextRef.current = null;
    setDraftText(null);

    const normalized = rawDraft.replace(",", ".").replace(/\u2212/g, "-").trim();
    if (!normalized) {
      return;
    }
    const parsed = Number(normalized);
    if (Number.isFinite(parsed)) {
      onChangeValue(clampValue(parsed));
    }
  }, [clampValue, onChangeValue]);

  const formattedDisplay = `${formatNumberVi(value, decimals)}${unit ? ` ${unit}` : ""}`;

  return (
    <View
      testID={testID}
      accessibilityRole="adjustable"
      accessibilityLabel={`${label}: ${formattedDisplay}`}
      style={[
        styles.numericContainer,
        {
          backgroundColor: colors.surface.surface,
          borderColor: colors.border.default,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing[2],
        },
      ]}
    >
      <View style={styles.labelRow}>
        <Text
          style={{
            color: colors.ink.primary,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.label.fontSize,
            lineHeight: typography.scale.label.lineHeight,
            fontWeight: "600",
            flex: 1,
          }}
        >
          {label}
        </Text>
        <Text
          style={[
            TABULAR_NUMS_STYLE,
            {
              color: colors.brand.accentInk,
              fontFamily: typography.fontFamily.monoPrimary,
              fontSize: typography.scale.label.fontSize,
              fontWeight: "700",
            },
          ]}
        >
          {formattedDisplay}
        </Text>
      </View>

      <View
        testID={testID ? `${testID}-track` : undefined}
        hitSlop={{ top: 10, bottom: 10 }}
        onLayout={(e) => {
          const w = e.nativeEvent.layout.width;
          if (Number.isFinite(w) && w > 0) {
            setTrackWidth(w);
          }
        }}
        onStartShouldSetResponder={() => true}
        onMoveShouldSetResponder={() => true}
        onResponderTerminationRequest={() => false}
        onResponderGrant={(e) => updateFromLocationX(e.nativeEvent.locationX)}
        onResponderMove={(e) => updateFromLocationX(e.nativeEvent.locationX)}
        style={[
          styles.trackOuter,
          {
            backgroundColor: colors.surface.surfaceMuted,
            borderRadius: radius.pill,
          },
        ]}
      >
        <View
          pointerEvents="none"
          style={[
            styles.trackFill,
            {
              width: `${fillPct}%`,
              backgroundColor: colors.brand.accentInk,
              borderRadius: radius.pill,
            },
          ]}
        />
        <View
          pointerEvents="none"
          testID={testID ? `${testID}-thumb` : undefined}
          style={[
            styles.trackThumb,
            {
              left: `${fillPct}%`,
              backgroundColor: colors.brand.accentInk,
              borderColor: colors.surface.surface,
              borderRadius: radius.pill,
            },
          ]}
        />
      </View>

      <View style={[styles.numericControlsRow, { gap: spacing[2] }]}>
        <Pressable
          testID={testID ? `${testID}-dec` : undefined}
          onPress={() => onChangeValue(clampValue(value - step))}
          disabled={value <= min}
          accessibilityRole="button"
          accessibilityLabel={`Giảm ${label}`}
          style={({ pressed }) => [
            styles.stepperBtn,
            {
              backgroundColor:
                value <= min
                  ? colors.state.disabledBg
                  : pressed
                    ? colors.surface.surfaceHover
                    : colors.surface.surfaceMuted,
              borderColor: colors.border.strong,
              borderRadius: radius.md,
            },
          ]}
        >
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: value <= min ? colors.state.disabledFg : colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.monoKpi.fontSize,
                fontWeight: "700",
              },
            ]}
          >
            −
          </Text>
        </Pressable>

        <View
          style={[
            styles.numericFieldBox,
            {
              backgroundColor: colors.surface.surfaceMuted,
              borderColor: colors.border.strong,
              borderRadius: radius.md,
            },
          ]}
        >
          <TextInput
            testID={testID ? `${testID}-input` : undefined}
            value={draftText ?? String(value)}
            onChangeText={handleChangeDraft}
            onEndEditing={commitDraft}
            onBlur={commitDraft}
            keyboardType={
              Platform.OS === "ios" ? "numbers-and-punctuation" : "decimal-pad"
            }
            accessibilityLabel={`Nhập giá trị ${label}`}
            style={[
              styles.numericTextInput,
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.body.fontSize,
              },
            ]}
          />
          {unit ? (
            <Text
              numberOfLines={1}
              style={{
                color: colors.ink.subtle,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.caption.fontSize,
                flexShrink: 0,
                paddingRight: spacing[2],
              }}
            >
              {unit}
            </Text>
          ) : null}
        </View>

        <Pressable
          testID={testID ? `${testID}-inc` : undefined}
          onPress={() => onChangeValue(clampValue(value + step))}
          disabled={value >= max}
          accessibilityRole="button"
          accessibilityLabel={`Tăng ${label}`}
          style={({ pressed }) => [
            styles.stepperBtn,
            {
              backgroundColor:
                value >= max
                  ? colors.state.disabledBg
                  : pressed
                    ? colors.surface.surfaceHover
                    : colors.surface.surfaceMuted,
              borderColor: colors.border.strong,
              borderRadius: radius.md,
            },
          ]}
        >
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: value >= max ? colors.state.disabledFg : colors.ink.primary,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.monoKpi.fontSize,
                fontWeight: "700",
              },
            ]}
          >
            +
          </Text>
        </Pressable>
      </View>

      {helperText ? (
        <Text
          style={{
            color: colors.ink.subtle,
            fontFamily: typography.fontFamily.sansPrimary,
            fontSize: typography.scale.caption.fontSize,
            lineHeight: typography.scale.caption.lineHeight,
          }}
        >
          {helperText}
        </Text>
      ) : null}
    </View>
  );
}

export interface PdplCheckboxProps {
  readonly checked: boolean;
  readonly onToggle: () => void;
  readonly title: string;
  readonly description?: string;
  readonly required?: boolean;
  readonly disabled?: boolean;
  readonly testID?: string;
  readonly accessibilityLabel?: string;
}

export function PdplCheckbox({
  checked,
  onToggle,
  title,
  description,
  required = false,
  disabled = false,
  testID,
  accessibilityLabel,
}: PdplCheckboxProps): React.ReactElement {
  const { colors, radius, spacing, typography } = useTheme();

  return (
    <Pressable
      testID={testID}
      disabled={disabled}
      onPress={onToggle}
      role="checkbox"
      aria-checked={checked}
      aria-disabled={disabled}
      accessibilityRole="checkbox"
      accessibilityLabel={accessibilityLabel ?? title}
      accessibilityState={{ checked, disabled }}
      style={({ pressed }) => [
        styles.checkboxRow,
        {
          backgroundColor: pressed ? colors.surface.surfaceHover : colors.surface.surfaceMuted,
          borderColor: checked ? colors.brand.accentInk : colors.border.default,
          borderRadius: radius.md,
          padding: spacing[3],
          gap: spacing["2_5"],
          opacity: disabled ? 0.6 : 1,
        },
      ]}
    >
      <View
        style={[
          styles.checkboxBox,
          {
            backgroundColor: checked ? colors.brand.primary : colors.surface.surface,
            borderColor: checked ? colors.brand.primary : colors.border.strong,
            borderRadius: radius.sm,
          },
        ]}
      >
        {checked ? <CheckMarkIcon size={14} color={colors.brand.primaryForeground} /> : null}
      </View>

      <View style={styles.checkboxTextWrap}>
        <View style={[styles.checkboxHeaderRow, { gap: spacing[2] }]}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.label.fontSize,
              lineHeight: typography.scale.label.lineHeight,
              fontWeight: "600",
              flex: 1,
              flexShrink: 1,
            }}
          >
            {title}
          </Text>
          <View
            style={[
              styles.badgePill,
              {
                backgroundColor: required ? colors.brand.accentSoft : colors.surface.surface,
                borderRadius: radius.sm,
                paddingHorizontal: spacing["1_5"],
                paddingVertical: 2,
              },
            ]}
          >
            <Text
              style={{
                color: required ? colors.brand.accentInk : colors.ink.subtle,
                fontFamily: typography.fontFamily.sansPrimary,
                fontSize: typography.scale.caption.fontSize,
                fontWeight: "600",
              }}
            >
              {required ? "Bắt buộc" : "Tùy chọn"}
            </Text>
          </View>
        </View>
        {description ? (
          <Text
            style={{
              color: colors.ink.muted,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.bodyCompact.fontSize,
              lineHeight: typography.scale.bodyCompact.lineHeight,
              marginTop: spacing[1],
            }}
          >
            {description}
          </Text>
        ) : null}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  labelRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    minHeight: 22,
  },
  inputWrap: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: 46,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  input: {
    flex: 1,
    minHeight: 44,
  },
  iconActionBtn: {
    width: 44,
    height: 44,
    alignItems: "center",
    justifyContent: "center",
  },
  textActionBtn: {
    minHeight: 44,
    minWidth: 44,
    alignItems: "center",
    justifyContent: "center",
  },
  numericContainer: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  trackOuter: {
    height: 6,
    overflow: "visible",
    position: "relative",
    justifyContent: "center",
  },
  trackFill: {
    height: "100%",
  },
  trackThumb: {
    position: "absolute",
    width: 16,
    height: 16,
    marginLeft: -8,
    top: -5,
    borderWidth: 2,
  },
  numericControlsRow: {
    flexDirection: "row",
    alignItems: "center",
  },
  stepperBtn: {
    width: 44,
    height: 44,
    borderWidth: 1,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
    flexShrink: 0,
  },
  numericFieldBox: {
    flex: 1,
    minWidth: 0,
    flexDirection: "row",
    alignItems: "center",
    minHeight: 44,
    borderWidth: 1,
    borderCurve: "continuous",
    overflow: "hidden",
    gap: 4,
  },
  numericTextInput: {
    flex: 1,
    minWidth: 0,
    minHeight: 42,
    textAlign: "right",
    paddingLeft: 10,
    paddingRight: 2,
    paddingVertical: 0,
  },
  checkboxRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    minHeight: 44,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  checkboxBox: {
    width: 22,
    height: 22,
    marginTop: 1,
    borderWidth: 1.5,
    borderCurve: "continuous",
    alignItems: "center",
    justifyContent: "center",
  },
  checkboxTextWrap: {
    flex: 1,
    flexShrink: 1,
  },
  checkboxHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  badgePill: {
    borderCurve: "continuous",
  },
});
