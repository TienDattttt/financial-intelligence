function extractPathnameAndSearch(rawInput: string): {
  pathname: string;
  search: string;
} {
  const trimmed = rawInput.trim();
  if (!trimmed) {
    return { pathname: "/", search: "" };
  }

  if (/^https?:\/\//i.test(trimmed)) {
    const parsed = new URL(trimmed);
    return {
      pathname: parsed.pathname || "/",
      search: parsed.search || "",
    };
  }

  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(trimmed)) {
    const withoutScheme = trimmed.replace(/^[a-z][a-z0-9+.-]*:\/\//i, "");
    const hashIdx = withoutScheme.indexOf("#");
    const withoutHash = hashIdx >= 0 ? withoutScheme.slice(0, hashIdx) : withoutScheme;
    const qIdx = withoutHash.indexOf("?");
    const rawPath = qIdx >= 0 ? withoutHash.slice(0, qIdx) : withoutHash;
    const search = qIdx >= 0 ? withoutHash.slice(qIdx) : "";
    const cleanPath = rawPath.replace(/^\/+/, "");
    return {
      pathname: cleanPath ? `/${cleanPath}` : "/",
      search,
    };
  }

  const hashIdx = trimmed.indexOf("#");
  const withoutHash = hashIdx >= 0 ? trimmed.slice(0, hashIdx) : trimmed;
  const qIdx = withoutHash.indexOf("?");
  const rawPath = qIdx >= 0 ? withoutHash.slice(0, qIdx) : withoutHash;
  const search = qIdx >= 0 ? withoutHash.slice(qIdx) : "";
  return {
    pathname: rawPath.startsWith("/") ? rawPath : `/${rawPath}`,
    search,
  };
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
    const trimmedPath =
      pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;

    let normalizedPath = trimmedPath;
    if (/^\/auth\/(reset-password|login|register)$/i.test(trimmedPath)) {
      normalizedPath = trimmedPath.replace(/^\/auth/i, "");
    } else if (/^\/company(?:\/|$)/i.test(trimmedPath)) {
      normalizedPath = trimmedPath.replace(/^\/company(?=\/|$)/i, "/companies");
    }

    return `${normalizedPath}${search}`;
  } catch {
    return "/";
  }
}
