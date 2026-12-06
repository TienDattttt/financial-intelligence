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
  return {
    available: false,
    hasHardware: false,
    isEnrolled: false,
    securityLevel: 0,
    supportedTypes: [],
  };
}

export async function authenticateWithBiometrics(
  _options?: AuthenticateBiometricsOptions,
): Promise<BiometricAuthResult> {
  return {
    success: false,
    error: "not_available",
  };
}
