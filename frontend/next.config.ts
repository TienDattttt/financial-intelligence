import type { NextConfig } from "next";

const DEFAULT_LOCAL_API_ORIGIN = "http://127.0.0.1:8000";

// Scoped static CSP for public assets bypassed by src/proxy.ts per-request nonce CSP.
// Source: https://nextjs.org/docs/app/guides/content-security-policy
const STATIC_CSP_SOURCES = [
  "/privacy",
  "/privacy.html",
  "/account-deletion",
  "/account-deletion.html",
  "/theme-init.js",
  "/favicon.ico",
  "/_next/static/:path*",
  "/.well-known/:path*",
] as const;

const STATIC_FALLBACK_CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "script-src-attr 'none'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "base-uri 'self'",
  "frame-ancestors 'none'",
  "object-src 'none'",
  "form-action 'self'",
].join("; ");

export function resolveApiOrigin(
  env: NodeJS.ProcessEnv = process.env,
  warn: (msg: string) => void = console.warn,
): string {
  const raw = (
    env.FININTEL_API_ORIGIN ??
    env.NEXT_PUBLIC_API_ORIGIN ??
    ""
  )
    .trim()
    .replace(/\/+$/, "");

  if (raw) {
    if (/^https?:\/\/[^\s/$.?#].[^\s]*$/i.test(raw)) {
      return raw;
    }
    warn(
      `[finintel-web] Ignoring malformed FININTEL_API_ORIGIN "${raw}"; falling back to ${DEFAULT_LOCAL_API_ORIGIN}.`,
    );
    return DEFAULT_LOCAL_API_ORIGIN;
  }

  if (env.VERCEL === "1") {
    warn(
      "[finintel-web] FININTEL_API_ORIGIN is unset during Vercel build; /api/* rewrites will default to http://127.0.0.1:8000 unless configured in Vercel Project Environment Variables.",
    );
  }
  return DEFAULT_LOCAL_API_ORIGIN;
}

const apiOrigin = resolveApiOrigin();

const nextConfig: NextConfig = {
  output: "standalone",
  images: {
    unoptimized: true,
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          {
            key: "Referrer-Policy",
            value: "strict-origin-when-cross-origin",
          },
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=()",
          },
        ],
      },
      ...STATIC_CSP_SOURCES.map((source) => ({
        source,
        headers: [
          { key: "Content-Security-Policy", value: STATIC_FALLBACK_CSP },
        ],
      })),
    ];
  },
  async redirects() {
    return [
      {
        source: "/verify-email",
        destination: "/auth/verify-email",
        permanent: false,
      },
    ];
  },
  // Next.js 16 phased rewrites so static PDPL legal HTML pages resolve before dynamic routes.
  // Source: https://nextjs.org/docs/app/api-reference/config/next-config-js/rewrites
  async rewrites() {
    return {
      beforeFiles: [
        { source: "/privacy", destination: "/privacy.html" },
        { source: "/account-deletion", destination: "/account-deletion.html" },
      ],
      afterFiles: [
        {
          source: "/api/:path*",
          destination: `${apiOrigin}/api/:path*`,
        },
      ],
    };
  },
};

export default nextConfig;
