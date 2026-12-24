const ALLOWED_SCHEMES = new Set<string>(["http", "https", "finintel"]);
const CONTROL_OR_BACKSLASH_RE = /[\x00-\x1f\x7f\\]/;
const SCHEME_PREFIX_RE = /^([a-z][a-z0-9+.-]*):/i;
const PATH_TRAVERSAL_RE = /(?:^|\/)\.\.(?:\/|$)/;
const UNSAFE_QUERY_SCHEME_RE = /(?::\/\/|javascript:|data:|vbscript:)/i;
const MAX_DECODE_PASSES = 3;

const DEFAULT_ALLOWED_WEB_DOMAINS = [
  "app.finintel.vn",
  "finintel.vn",
  "finintel.vercel.app",
  "finintel-web.vercel.app",
] as const;

function normalizeAllowedHostname(raw: string): string {
  return raw
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/\/.*$/, "")
    .replace(/:\d+$/, "")
    .trim()
    .toLowerCase();
}

function parseAdditionalWebDomains(): string[] {
  const rawExtra: string =
    process.env.EXPO_PUBLIC_ADDITIONAL_WEB_DOMAINS?.trim() || "";
  if (!rawExtra) {
    return [];
  }
  return rawExtra
    .split(",")
    .map((entry: string) => normalizeAllowedHostname(entry))
    .filter((entry: string) => entry.length > 0);
}

function resolveAllowedWebDomains(): Set<string> {
  const extraDomains = parseAdditionalWebDomains();
  const raw = process.env.EXPO_PUBLIC_WEB_DOMAIN?.trim() || "";
  if (raw) {
    const normalized = normalizeAllowedHostname(raw);
    if (normalized) {
      return new Set<string>([normalized, ...extraDomains]);
    }
  }
  return new Set<string>([...DEFAULT_ALLOWED_WEB_DOMAINS, ...extraDomains]);
}

function decodeBounded(value: string, maxPasses: number = MAX_DECODE_PASSES): string {
  let current = value;
  for (let i = 0; i < maxPasses; i += 1) {
    const next = decodeURIComponent(current);
    if (next === current) {
      return current;
    }
    current = next;
  }
  return current;
}

function splitRelativePathAndSearch(rawValue: string): {
  readonly pathname: string;
  readonly search: string;
} {
  const hashIdx = rawValue.indexOf("#");
  const withoutHash = hashIdx >= 0 ? rawValue.slice(0, hashIdx) : rawValue;
  const qIdx = withoutHash.indexOf("?");
  const rawPath = qIdx >= 0 ? withoutHash.slice(0, qIdx) : withoutHash;
  const search = qIdx >= 0 ? withoutHash.slice(qIdx) : "";
  const cleanPath = rawPath.replace(/^\/+/, "");
  return {
    pathname: cleanPath ? `/${cleanPath}` : "/",
    search: search === "?" ? "" : search,
  };
}

function extractPathnameAndSearch(rawInput: string): {
  readonly pathname: string;
  readonly search: string;
} {
  if (typeof rawInput !== "string") {
    return { pathname: "/", search: "" };
  }

  const trimmed = rawInput.trim();
  if (!trimmed || CONTROL_OR_BACKSLASH_RE.test(trimmed)) {
    return { pathname: "/", search: "" };
  }

  const schemeMatch = trimmed.match(SCHEME_PREFIX_RE);
  if (schemeMatch) {
    const scheme = schemeMatch[1].toLowerCase();
    if (!ALLOWED_SCHEMES.has(scheme)) {
      return { pathname: "/", search: "" };
    }

    if (scheme === "http" || scheme === "https") {
      if (!/^https?:\/\//i.test(trimmed)) {
        return { pathname: "/", search: "" };
      }
      const parsed = new URL(trimmed);
      const allowedHosts = resolveAllowedWebDomains();
      if (!parsed.hostname || !allowedHosts.has(parsed.hostname.toLowerCase())) {
        return { pathname: "/", search: "" };
      }
      return {
        pathname: parsed.pathname || "/",
        search: parsed.search === "?" ? "" : parsed.search || "",
      };
    }

    if (!/^finintel:\/\//i.test(trimmed)) {
      return { pathname: "/", search: "" };
    }
    const withoutScheme = trimmed.replace(/^finintel:\/\//i, "");
    return splitRelativePathAndSearch(withoutScheme);
  }

  const hashIdx = trimmed.indexOf("#");
  const withoutHash = hashIdx >= 0 ? trimmed.slice(0, hashIdx) : trimmed;
  const qIdx = withoutHash.indexOf("?");
  const rawPath = qIdx >= 0 ? withoutHash.slice(0, qIdx) : withoutHash;
  const search = qIdx >= 0 ? withoutHash.slice(qIdx) : "";
  return {
    pathname: rawPath.startsWith("/") ? rawPath : `/${rawPath}`,
    search: search === "?" ? "" : search,
  };
}

function hasUnsafeEncodingOrTraversal(pathname: string, search: string): boolean {
  const decodedPath = decodeBounded(pathname);
  if (
    CONTROL_OR_BACKSLASH_RE.test(decodedPath) ||
    PATH_TRAVERSAL_RE.test(pathname) ||
    PATH_TRAVERSAL_RE.test(decodedPath)
  ) {
    return true;
  }

  if (search) {
    if (UNSAFE_QUERY_SCHEME_RE.test(search)) {
      return true;
    }
    const decodedSearch = decodeBounded(search);
    if (
      /[\x00-\x1f\x7f]/.test(decodedSearch) ||
      UNSAFE_QUERY_SCHEME_RE.test(decodedSearch)
    ) {
      return true;
    }
  }

  return false;
}

/**
 * Normalizes incoming Universal Links, Android App Links, and custom-scheme URLs
 * before Expo Router resolves them (`+native-intent.tsx`).
 */
export function redirectSystemPath(event: {
  path: string;
  initial?: boolean;
}): string {
  try {
    const { pathname, search } = extractPathnameAndSearch(event.path);

    if (hasUnsafeEncodingOrTraversal(pathname, search)) {
      return "/";
    }

    const collapsedPath = pathname.replace(/\/{2,}/g, "/");
    const trimmedPath =
      collapsedPath.length > 1 ? collapsedPath.replace(/\/+$/, "") : collapsedPath;

    let normalizedPath = trimmedPath;
    const authMatch = trimmedPath.match(
      /^\/auth\/(reset-password|verify-email|google-callback|login|register)$/i,
    );
    if (authMatch) {
      normalizedPath = `/${authMatch[1].toLowerCase()}`;
    } else if (/^\/company(?:\/|$)/i.test(trimmedPath)) {
      normalizedPath = trimmedPath.replace(/^\/company(?=\/|$)/i, "/companies");
    }

    return `${normalizedPath}${search}`;
  } catch {
    return "/";
  }
}
