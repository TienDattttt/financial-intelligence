"use client";

import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, MailCheck } from "lucide-react";
import { AuthFormShell } from "@/components/auth/AuthFormShell";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/primitives";
import { useInvalidateAuthAndWorkspace } from "@/hooks/use-auth-workspace";
import { ApiError } from "@/lib/api-client";
import { authApi } from "@/lib/auth-api";

function VerifyEmailInner() {
  const searchParams = useSearchParams();
  const invalidateAll = useInvalidateAuthAndWorkspace();
  const queryToken = (searchParams.get("token") ?? "").trim();

  const [token, setToken] = React.useState(queryToken);
  const [submitting, setSubmitting] = React.useState(Boolean(queryToken));
  const [verified, setVerified] = React.useState(false);
  const [formError, setFormError] = React.useState<string | null>(null);
  const autoAttemptedRef = React.useRef<string | null>(null);
  const alertRef = React.useRef<HTMLDivElement | null>(null);

  const runConfirm = React.useCallback(
    async (candidateToken: string) => {
      const cleaned = candidateToken.trim();
      if (cleaned.length < 16) {
        setFormError("Vui lòng nhập mã xác thực email hợp lệ.");
        return;
      }
      setFormError(null);
      setSubmitting(true);
      try {
        await authApi.confirmEmailVerification({ token: cleaned });
        setVerified(true);
        await invalidateAll();
      } catch (err) {
        const msg =
          err instanceof ApiError
            ? err.message
            : "Mã xác thực email không hợp lệ hoặc đã hết hạn.";
        setFormError(msg);
        requestAnimationFrame(() => alertRef.current?.focus());
      } finally {
        setSubmitting(false);
      }
    },
    [invalidateAll],
  );

  React.useEffect(() => {
    if (!queryToken || autoAttemptedRef.current === queryToken) {
      return;
    }
    autoAttemptedRef.current = queryToken;
    setToken(queryToken);
    void runConfirm(queryToken);
  }, [queryToken, runConfirm]);

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    await runConfirm(token);
  };

  return (
    <AuthFormShell
      title="Xác thực địa chỉ email"
      subtitle="Xác thực email giúp bảo vệ tài khoản và đảm bảo nhận thông báo cảnh báo định lượng chính xác."
      footerLinks={
        <>
          <Link href="/profile" className="text-accent-ink hover:underline">
            ← Hồ sơ cá nhân
          </Link>
          <Link href="/auth/login" className="text-ink-muted hover:text-ink hover:underline">
            Đăng nhập
          </Link>
        </>
      }
    >
      {verified ? (
        <div className="space-y-3">
          <div
            role="status"
            className="flex items-start gap-2.5 rounded-md border border-risk-low/30 bg-risk-low-soft px-3 py-2.5 text-xs text-risk-low"
          >
            <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">
                Địa chỉ email của bạn đã được xác thực thành công.
              </p>
              <p className="mt-0.5 opacity-90">
                Trạng thái xác thực đã được cập nhật vào hồ sơ tài khoản FinIntel.
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Link
              href="/profile"
              className={`${buttonVariants({ variant: "default", size: "sm" })} flex-1 justify-center`}
            >
              Về trang Hồ sơ
            </Link>
            <Link
              href="/"
              className={`${buttonVariants({ variant: "outline", size: "sm" })} flex-1 justify-center`}
            >
              Mở Bảng điều khiển
            </Link>
          </div>
        </div>
      ) : (
        <>
          {formError ? (
            <div
              ref={alertRef}
              tabIndex={-1}
              role="alert"
              className="rounded-md border border-risk-high/30 bg-risk-high-soft px-3 py-2 text-xs text-risk-high outline-none"
            >
              {formError}
            </div>
          ) : null}

          <form onSubmit={handleSubmit} noValidate className="space-y-3.5">
            <div className="space-y-1">
              <label
                htmlFor="verify-email-token"
                className="block text-xs font-medium text-ink"
              >
                Mã xác thực từ email
              </label>
              <Input
                id="verify-email-token"
                type="text"
                value={token}
                onChange={(e) => {
                  setToken(e.target.value);
                  if (formError) setFormError(null);
                }}
                aria-invalid={Boolean(formError)}
                placeholder="Dán mã xác thực nhận được qua email"
                className="h-9 font-mono text-xs"
              />
            </div>

            <Button type="submit" disabled={submitting} className="h-9 w-full">
              <MailCheck className="size-3.5" aria-hidden="true" />
              <span>
                {submitting ? "Đang xác thực email..." : "Xác nhận mã email"}
              </span>
            </Button>
          </form>
        </>
      )}
    </AuthFormShell>
  );
}

export default function VerifyEmailPage() {
  return (
    <React.Suspense
      fallback={
        <div className="mx-auto max-w-md py-8 text-xs text-ink-muted">
          Đang kiểm tra liên kết xác thực email...
        </div>
      }
    >
      <VerifyEmailInner />
    </React.Suspense>
  );
}
