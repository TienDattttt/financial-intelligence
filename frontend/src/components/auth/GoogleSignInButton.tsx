"use client";

import * as React from "react";
import { buttonVariants } from "@/components/ui/button";
import { authApi } from "@/lib/auth-api";

export function formatGoogleOAuthErrorVi(rawCode: string | null): string | null {
  if (!rawCode) return null;
  switch (rawCode.trim().toLowerCase()) {
    case "cancelled":
      return "Bạn đã hủy thao tác xác thực với Google.";
    case "invalid_state":
      return "Phiên xác thực Google đã hết hạn hoặc không hợp lệ. Vui lòng thử lại.";
    case "unverified_email":
      return "Tài khoản Google chưa xác thực địa chỉ email nên không thể đăng nhập.";
    case "account_disabled":
      return "Tài khoản này hiện đang bị tạm khóa hoặc vô hiệu hóa.";
    case "exchange_failed":
    case "upstream_error":
    case "missing_code":
      return "Không thể hoàn tất trao đổi xác thực với Google. Vui lòng thử lại.";
    default:
      return "Không thể hoàn tất xác thực với Google lúc này.";
  }
}

export function GoogleSignInButton({
  nextPath = "/",
}: {
  readonly nextPath?: string;
}) {
  const [enabled, setEnabled] = React.useState(false);

  React.useEffect(() => {
    if (typeof fetch !== "function") return;
    const controller = new AbortController();
    let mounted = true;
    authApi
      .getGoogleOAuthStatus(controller.signal)
      .then((res) => {
        if (mounted && res && res.enabled === true) {
          setEnabled(true);
        }
      })
      .catch(() => {
        if (mounted) setEnabled(false);
      });
    return () => {
      mounted = false;
      controller.abort();
    };
  }, []);

  if (!enabled) {
    return null;
  }

  return (
    <div className="space-y-3 pt-1">
      <div className="relative flex items-center justify-center">
        <div className="w-full border-t border-border" />
        <span className="bg-surface px-2.5 text-[11px] uppercase tracking-wider text-ink-subtle">
          Hoặc
        </span>
        <div className="w-full border-t border-border" />
      </div>
      <a
        href={authApi.getGoogleOAuthStartUrl(nextPath)}
        className={`${buttonVariants({ variant: "outline" })} h-9 w-full justify-center gap-2`}
      >
        <svg
          className="size-4 shrink-0"
          viewBox="0 0 24 24"
          aria-hidden="true"
          focusable="false"
        >
          <path
            fill="#4285F4"
            d="M23.49 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.47c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.54-5.17 3.54-8.97z"
          />
          <path
            fill="#34A853"
            d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24z"
          />
          <path
            fill="#FBBC05"
            d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14z"
          />
          <path
            fill="#EA4335"
            d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96z"
          />
        </svg>
        <span>Tiếp tục với Google</span>
      </a>
      <p className="text-center text-[11px] leading-4 text-ink-subtle">
        Khi tiếp tục với Google lần đầu, hệ thống tự động ghi nhận đồng ý xử lý dữ liệu tài khoản cốt lõi theo Luật Bảo vệ dữ liệu cá nhân 91/2025/QH15.
      </p>
    </div>
  );
}
