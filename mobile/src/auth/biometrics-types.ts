export interface BiometricAvailability {
  readonly available: boolean;
  readonly hasHardware: boolean;
  readonly isEnrolled: boolean;
  readonly securityLevel: number;
  readonly supportedTypes: readonly number[];
}

export type BiometricAuthError =
  | "session_expired"
  | "not_available"
  | "unavailable"
  | "user_cancel"
  | "system_cancel"
  | "not_enrolled"
  | "passcode_not_set"
  | "lockout"
  | (string & {});

export interface BiometricAuthResult {
  readonly success: boolean;
  readonly error?: BiometricAuthError;
  readonly warning?: string;
}

export interface AuthenticateBiometricsOptions {
  readonly promptMessage?: string;
  readonly cancelLabel?: string;
  readonly fallbackLabel?: string;
}
