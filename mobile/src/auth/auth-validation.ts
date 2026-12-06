import { Platform } from "react-native";

export const MIN_PASSWORD_LENGTH = 12;
export const MAX_PASSWORD_LENGTH = 128;
export const RESET_TOKEN_EXPECTED_LENGTH = 43;
export const MAX_DEVICE_LABEL_LENGTH = 48;

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function isValidEmail(rawEmail: string): boolean {
  const cleaned = rawEmail.trim().toLowerCase();
  return cleaned.length >= 3 && cleaned.length <= 254 && EMAIL_RE.test(cleaned);
}

/**
 * Mirrors backend `validate_password_strength` in `src/finintel/auth/passwords.py`:
 * 12–128 characters, not whitespace-only, and mixes letters with digits or symbols.
 */
export function validatePasswordStrengthVi(password: string): string | null {
  if (password.length < MIN_PASSWORD_LENGTH) {
    return `Mật khẩu phải có ít nhất ${MIN_PASSWORD_LENGTH} ký tự.`;
  }
  if (password.length > MAX_PASSWORD_LENGTH) {
    return `Mật khẩu không được vượt quá ${MAX_PASSWORD_LENGTH} ký tự.`;
  }
  if (!password.trim()) {
    return "Mật khẩu không được chỉ gồm khoảng trắng.";
  }
  const hasLetter = /[A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F\u1E00-\u1EFF]/.test(password);
  const hasDigitOrSymbol =
    /[^A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F\u1E00-\u1EFF\s]/.test(password) ||
    /\d/.test(password);
  if (!hasLetter || !hasDigitOrSymbol) {
    return "Mật khẩu cần kết hợp cả chữ cái và chữ số hoặc ký tự đặc biệt.";
  }
  return null;
}

/**
 * Builds a strictly non-PII device label capped at 48 chars for `/api/v3/auth/mobile/login`.
 * Never includes user name, email, phone model owner string, or device identifiers.
 */
export function buildNonPiiDeviceLabel(): string {
  let raw = "FinIntel Mobile";
  if (Platform.OS === "ios") {
    const isPad = Boolean((Platform as { isPad?: boolean }).isPad);
    const ver = typeof Platform.Version === "string" || typeof Platform.Version === "number"
      ? String(Platform.Version).trim()
      : "";
    raw = isPad ? `FinIntel iPadOS ${ver}` : `FinIntel iOS ${ver}`;
  } else if (Platform.OS === "android") {
    const ver = typeof Platform.Version === "string" || typeof Platform.Version === "number"
      ? String(Platform.Version).trim()
      : "";
    raw = `FinIntel Android ${ver}`;
  } else if (Platform.OS === "web") {
    raw = "FinIntel Web";
  }

  return raw
    .replace(/[^\x20-\x7E]/g, "")
    .trim()
    .slice(0, MAX_DEVICE_LABEL_LENGTH)
    .trim();
}
