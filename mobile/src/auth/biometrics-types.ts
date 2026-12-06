export interface BiometricAvailability {
  readonly available: boolean;
  readonly hasHardware: boolean;
  readonly isEnrolled: boolean;
  readonly securityLevel: number;
  readonly supportedTypes: readonly number[];
}

export interface BiometricAuthResult {
  readonly success: boolean;
  readonly error?: string;
  readonly warning?: string;
}

export interface AuthenticateBiometricsOptions {
  readonly promptMessage?: string;
  readonly cancelLabel?: string;
  readonly fallbackLabel?: string;
}
