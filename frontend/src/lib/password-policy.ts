export const STRONG_PASSWORD_ERROR_VI =
  "Mật khẩu tối thiểu 12 ký tự và phải kết hợp chữ cái với chữ số hoặc ký tự đặc biệt.";

export function validateStrongPasswordVi(password: string): string | null {
  if (
    password.length < 12 ||
    !/[a-zA-ZÀ-ỹ]/.test(password) ||
    !/[^a-zA-ZÀ-ỹ\s]/.test(password)
  ) {
    return STRONG_PASSWORD_ERROR_VI;
  }
  return null;
}
