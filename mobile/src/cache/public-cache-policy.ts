import type { QueryKey } from "@tanstack/react-query";

export const PRIVATE_QUERY_PREFIXES = [
  "auth",
  "workspace",
  "alerts",
  "private-credit",
  "b2b",
  "ops",
  "hitl",
  "quota",
  "audit",
  "forensic-agent",
] as const;

export const PUBLIC_PERSISTABLE_QUERY_PREFIXES = [
  "overview",
  "screener",
  "issuers",
  "company",
  "filings",
  "benchmarks",
  "lineage",
  "methodology",
  "meta",
  "sectors",
  "market-changes",
  "bond-signals",
  "stress-test",
  "compare",
] as const;

const PRIVATE_PREFIX_SET = new Set<string>(PRIVATE_QUERY_PREFIXES);
const PUBLIC_PREFIX_SET = new Set<string>(PUBLIC_PERSISTABLE_QUERY_PREFIXES);

/**
 * Strict allowlist + explicit denylist gate controlling which TanStack Query entries
 * may ever be persisted to on-device SQLite or Web offline cache.
 */
export function isPublicPersistableQueryKey(queryKey: QueryKey): boolean {
  if (!Array.isArray(queryKey) || queryKey.length === 0) {
    return false;
  }

  const head = queryKey[0];
  if (typeof head !== "string") {
    return false;
  }

  const normalizedHead = head.trim().toLowerCase();
  if (!normalizedHead || PRIVATE_PREFIX_SET.has(normalizedHead)) {
    return false;
  }

  if (!PUBLIC_PREFIX_SET.has(normalizedHead)) {
    return false;
  }

  for (const segment of queryKey) {
    if (typeof segment === "string" && PRIVATE_PREFIX_SET.has(segment.trim().toLowerCase())) {
      return false;
    }
  }

  return true;
}
