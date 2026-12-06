import * as LocalAuthentication from "expo-local-authentication";

import type {
  AuthenticateBiometricsOptions,
  BiometricAuthResult,
  BiometricAvailability,
} from "./biometrics-types";

export type {
  AuthenticateBiometricsOptions,
  BiometricAuthResult,
  BiometricAvailability,
};

export async function getBiometricAvailability(): Promise<BiometricAvailability> {
  try {
    const [hasHardware, isEnrolled, securityLevel, supportedTypes] = await Promise.all([
      LocalAuthentication.hasHardwareAsync(),
      LocalAuthentication.isEnrolledAsync(),
      LocalAuthentication.getEnrolledLevelAsync(),
      LocalAuthentication.supportedAuthenticationTypesAsync(),
    ]);
    return {
      available: Boolean(hasHardware && isEnrolled) || securityLevel > 0,
      hasHardware: Boolean(hasHardware),
      isEnrolled: Boolean(isEnrolled),
      securityLevel,
      supportedTypes,
    };
  } catch {
    return {
      available: false,
      hasHardware: false,
      isEnrolled: false,
      securityLevel: 0,
      supportedTypes: [],
    };
  }
}

export async function authenticateWithBiometrics(
  options?: AuthenticateBiometricsOptions,
): Promise<BiometricAuthResult> {
  try {
    const result = await LocalAuthentication.authenticateAsync({
      promptMessage: options?.promptMessage ?? "Xác thực để mở khóa FinIntel",
      cancelLabel: options?.cancelLabel ?? "Hủy",
      fallbackLabel: options?.fallbackLabel ?? "Dùng mật mã thiết bị",
      disableDeviceFallback: false,
    });
    if (result.success) {
      return { success: true };
    }
    return {
      success: false,
      error: result.error,
      warning: result.warning,
    };
  } catch {
    return {
      success: false,
      error: "unavailable",
    };
  }
}
