import { resolveApiBaseUrl, DEFAULT_API_BASE_URL } from "@/api/config";
import { INTERNAL_LEAK_RE, sanitizeClientError } from "@/api/sanitizer";
import {
  ApiError,
  apiRequest,
  configureApiAuthHandlers,
  getPinnedSnapshotId,
  resetApiClientForTests,
  setPinnedSnapshotId,
  subscribeObservedSnapshotId,
} from "@/api/client";

function makeJsonResponse(
  status: number,
  body: unknown,
  headers: Record<string, string> = {},
): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...headers,
    },
  });
}

describe("API Config & Error Sanitizer", () => {
  const prevEnvUrl = process.env.EXPO_PUBLIC_API_BASE_URL;

  afterEach(() => {
    if (prevEnvUrl === undefined) {
      delete process.env.EXPO_PUBLIC_API_BASE_URL;
    } else {
      process.env.EXPO_PUBLIC_API_BASE_URL = prevEnvUrl;
    }
  });

  it("resolves EXPO_PUBLIC_API_BASE_URL and strips trailing slashes with clean localhost default", () => {
    delete process.env.EXPO_PUBLIC_API_BASE_URL;
    expect(resolveApiBaseUrl()).toBe(DEFAULT_API_BASE_URL);
    expect(DEFAULT_API_BASE_URL).toBe("http://127.0.0.1:8010");

    process.env.EXPO_PUBLIC_API_BASE_URL = "https://api.finintel.vn///";
    expect(resolveApiBaseUrl()).toBe("https://api.finintel.vn");
    expect(resolveApiBaseUrl("http://localhost:8000/")).toBe("http://localhost:8000");
  });

  it("sanitizes internal leaks and maps 403 to generic VN copy without legacy RAG text", () => {
    expect(INTERNAL_LEAK_RE.test("Traceback /src/foo.py")).toBe(true);

    const msg403 = sanitizeClientError("Traceback /src/foo.py", 403);
    expect(msg403).not.toContain("/src/");
    expect(msg403).not.toContain("Traceback");
    expect(msg403).not.toContain("/profile");
    expect(msg403.toLowerCase()).not.toContain("rag");
    expect(msg403).toContain("không có quyền");
    expect(msg403).toContain("quản trị viên");

    const msg404 = sanitizeClientError("C:\\finintel\\snap.parquet missing", 404);
    expect(msg404).toContain("Không tìm thấy dữ liệu");

    const msg422 = sanitizeClientError("BS_110 invalid", 422);
    expect(msg422).toContain("chưa hợp lệ");

    const msgStress = sanitizeClientError("missing required stress-test intermediate columns", 422);
    expect(msgStress).not.toContain("cột trung gian");
    expect(msgStress).not.toContain("V2");
    expect(msgStress).toContain("mô phỏng kịch bản sốc");

    const msg429 = sanitizeClientError("", 429);
    expect(msg429).toContain("quá nhiều yêu cầu");

    const msg503 = sanitizeClientError("postgresql://user:pass@db/fin", 503);
    expect(msg503).toContain("chưa sẵn sàng");
  });
});

describe("HTTP Client, Snapshot Pinning & Single-Flight Refresh", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    resetApiClientForTests();
    jest.useRealTimers();
  });

  afterEach(() => {
    global.fetch = originalFetch;
    resetApiClientForTests();
  });

  it("sends credentials: omit, X-Requested-With: FinIntel-Mobile, and pins X-Snapshot-ID except health & meta periods", async () => {
    const capturedCalls: Array<{ url: string; init: RequestInit }> = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      capturedCalls.push({ url, init: init ?? {} });
      if (url.endsWith("/api/v1/health")) {
        return makeJsonResponse(200, { status: "ok" }, { "X-Snapshot-ID": "snap-2026-01" });
      }
      if (url.includes("/api/v2/meta/periods")) {
        return makeJsonResponse(200, { periods: [] }, { "X-Snapshot-ID": "snap-2026-01" });
      }
      return makeJsonResponse(200, { ok: true }, { "X-Snapshot-ID": "snap-2026-01" });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => "token-abc",
    });

    const observed: string[] = [];
    const unsubscribe = subscribeObservedSnapshotId((sid) => observed.push(sid), 0);

    // 1. Health check must NOT send X-Pin-Snapshot-ID even if pinned
    setPinnedSnapshotId("snap-old");
    await apiRequest("/api/v1/health");
    const healthHeaders = new Headers(capturedCalls[0].init.headers);
    expect(capturedCalls[0].init.credentials).toBe("omit");
    expect(healthHeaders.get("X-Requested-With")).toBe("FinIntel-Mobile");
    expect(healthHeaders.get("Authorization")).toBe("Bearer token-abc");
    expect(healthHeaders.get("X-Pin-Snapshot-ID")).toBeNull();
    expect(getPinnedSnapshotId()).toBe("snap-2026-01");

    // 2. Meta periods must NOT send X-Pin-Snapshot-ID
    await apiRequest("/api/v2/meta/periods?limit=10");
    const periodsHeaders = new Headers(capturedCalls[1].init.headers);
    expect(capturedCalls[1].init.credentials).toBe("omit");
    expect(periodsHeaders.get("X-Requested-With")).toBe("FinIntel-Mobile");
    expect(periodsHeaders.get("X-Pin-Snapshot-ID")).toBeNull();

    // 3. Analytical read MUST send X-Pin-Snapshot-ID
    await apiRequest("/api/v1/companies/DGC/profile", { method: "POST", body: JSON.stringify({ a: 1 }) });
    const profileHeaders = new Headers(capturedCalls[2].init.headers);
    expect(capturedCalls[2].init.credentials).toBe("omit");
    expect(profileHeaders.get("X-Requested-With")).toBe("FinIntel-Mobile");
    expect(profileHeaders.get("X-Pin-Snapshot-ID")).toBe("snap-2026-01");

    await new Promise((r) => setTimeout(r, 20));
    expect(observed).toEqual(["snap-2026-01"]);
    unsubscribe();
  });

  it("recovers transparently from stale-snapshot 410/404 rollover by clearing pin and retrying once", async () => {
    setPinnedSnapshotId("snap-gc-expired");
    const pinHeadersSeen: Array<string | null> = [];

    global.fetch = jest.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      const sentPin = headers.get("X-Pin-Snapshot-ID");
      pinHeadersSeen.push(sentPin);

      if (sentPin === "snap-gc-expired") {
        return makeJsonResponse(410, { detail: "Snapshot no longer active" });
      }
      return makeJsonResponse(
        200,
        { ticker: "DGC" },
        { "X-Snapshot-ID": "snap-active-v2" },
      );
    }) as typeof fetch;

    const result = await apiRequest<{ ticker: string }>("/api/v1/companies/DGC/profile");
    expect(result).toEqual({ ticker: "DGC" });
    expect(pinHeadersSeen).toEqual(["snap-gc-expired", null]);
    expect(getPinnedSnapshotId()).toBe("snap-active-v2");
  });

  it("also recovers transparently on stale-snapshot 404 rollover when pin header was sent", async () => {
    setPinnedSnapshotId("snap-gc-404");
    const pinHeadersSeen: Array<string | null> = [];

    global.fetch = jest.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      const sentPin = headers.get("X-Pin-Snapshot-ID");
      pinHeadersSeen.push(sentPin);

      if (sentPin === "snap-gc-404") {
        return makeJsonResponse(404, { detail: "Snapshot not found" });
      }
      return makeJsonResponse(
        200,
        { ticker: "FPT" },
        { "X-Snapshot-ID": "snap-active-v3" },
      );
    }) as typeof fetch;

    const result = await apiRequest<{ ticker: string }>("/api/v1/companies/FPT/profile");
    expect(result).toEqual({ ticker: "FPT" });
    expect(pinHeadersSeen).toEqual(["snap-gc-404", null]);
    expect(getPinnedSnapshotId()).toBe("snap-active-v3");
  });

  it("triggers ONLY 1 /api/v3/auth/mobile/refresh call on 5 concurrent 401 responses and replays all 5", async () => {
    let currentToken = "stale-token-1";
    let refreshCallCount = 0;
    const authHeadersOnDataCalls: string[] = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = new Headers(init?.headers);
      const auth = headers.get("Authorization") ?? "";

      if (url.endsWith("/api/v3/auth/mobile/refresh")) {
        refreshCallCount += 1;
        await new Promise((r) => setTimeout(r, 15));
        currentToken = "fresh-token-2";
        return makeJsonResponse(200, {
          session_token: "fresh-token-2",
          expires_at: "2027-01-01T00:00:00Z",
        });
      }

      authHeadersOnDataCalls.push(auth);
      if (auth === "Bearer stale-token-1") {
        return makeJsonResponse(401, { detail: "Expired" });
      }
      if (auth === "Bearer fresh-token-2") {
        const idx = url.split("/").pop();
        return makeJsonResponse(200, { item: idx });
      }
      return makeJsonResponse(401, { detail: "Unauthorized" });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => currentToken,
    });

    const results = await Promise.all([
      apiRequest<{ item: string }>("/api/v3/workspace/1"),
      apiRequest<{ item: string }>("/api/v3/workspace/2"),
      apiRequest<{ item: string }>("/api/v3/workspace/3"),
      apiRequest<{ item: string }>("/api/v3/workspace/4"),
      apiRequest<{ item: string }>("/api/v3/workspace/5"),
    ]);

    expect(refreshCallCount).toBe(1);
    expect(results).toEqual([
      { item: "1" },
      { item: "2" },
      { item: "3" },
      { item: "4" },
      { item: "5" },
    ]);
    expect(authHeadersOnDataCalls.filter((h) => h === "Bearer fresh-token-2")).toHaveLength(5);
  });

  it("triggers at most 1 refresh on 5 concurrent pre-expiry (< 48h) requests and calls onAuthFailure once if refresh fails", async () => {
    let refreshCount = 0;
    let shouldPreRefresh = true;
    const onAuthFailure = jest.fn();

    global.fetch = jest.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      return makeJsonResponse(200, { path: url });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => "token-live",
      shouldRefreshBeforeRequest: () => shouldPreRefresh,
      refreshAccessToken: async () => {
        refreshCount += 1;
        await new Promise((r) => setTimeout(r, 15));
        shouldPreRefresh = false;
        return "token-renewed";
      },
      onAuthFailure,
    });

    await Promise.all([
      apiRequest("/api/v1/snapshot/overview"),
      apiRequest("/api/v1/snapshot/overview"),
      apiRequest("/api/v1/snapshot/overview"),
      apiRequest("/api/v1/snapshot/overview"),
      apiRequest("/api/v1/snapshot/overview"),
    ]);

    expect(refreshCount).toBe(1);
    expect(onAuthFailure).not.toHaveBeenCalled();

    // Now simulate failed refresh on 401 -> onAuthFailure invoked once per failed flight
    global.fetch = jest.fn(async () => makeJsonResponse(401, { detail: "Invalid" })) as typeof fetch;
    configureApiAuthHandlers({
      getAccessToken: () => "bad-token",
      refreshAccessToken: async () => {
        await new Promise((r) => setTimeout(r, 10));
        return null;
      },
      onAuthFailure,
    });

    const settled = await Promise.allSettled([
      apiRequest("/api/v3/workspace/w1"),
      apiRequest("/api/v3/workspace/w2"),
      apiRequest("/api/v3/workspace/w3"),
    ]);

    expect(settled.every((s) => s.status === "rejected")).toBe(true);
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
    if (settled[0].status === "rejected") {
      expect(settled[0].reason).toBeInstanceOf(ApiError);
      expect((settled[0].reason as ApiError).status).toBe(401);
    }
  });

  it("aborts immediately on < 48h pre-refresh auth rejection (1 refresh, 1 onAuthFailure) and preserves session on transient error", async () => {
    const fetchMock = jest.fn(async () => makeJsonResponse(200, { ok: true }));
    global.fetch = fetchMock as typeof fetch;

    const onAuthFailure = jest.fn();
    let refreshAttempts = 0;

    // 1. Confirmed auth rejection during <48h pre-refresh
    configureApiAuthHandlers({
      getAccessToken: () => "expiring-soon-token",
      shouldRefreshBeforeRequest: () => true,
      refreshAccessToken: async () => {
        refreshAttempts += 1;
        return null;
      },
      onAuthFailure,
    });

    await expect(apiRequest("/api/v3/workspace/items")).rejects.toMatchObject({
      status: 401,
    });
    expect(refreshAttempts).toBe(1);
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
    expect(fetchMock).not.toHaveBeenCalled();

    // 2. Transient network error during <48h pre-refresh must NOT call onAuthFailure and proceeds with unexpired token
    onAuthFailure.mockClear();
    refreshAttempts = 0;
    configureApiAuthHandlers({
      getAccessToken: () => "still-valid-token",
      shouldRefreshBeforeRequest: () => true,
      refreshAccessToken: async () => {
        refreshAttempts += 1;
        throw new TypeError("Network request failed");
      },
      onAuthFailure,
    });

    const okRes = await apiRequest<{ ok: boolean }>("/api/v1/snapshot/overview");
    expect(okRes).toEqual({ ok: true });
    expect(refreshAttempts).toBe(1);
    expect(onAuthFailure).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const sentAuth = new Headers(
      (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].headers,
    ).get("Authorization");
    expect(sentAuth).toBe("Bearer still-valid-token");
  });

  it("overwrites explicit init.headers Authorization on 401 replay and skips refresh/onAuthFailure on Guest 401", async () => {
    const seenAuthHeaders: Array<string | null> = [];
    let refreshCount = 0;
    const onAuthFailure = jest.fn();

    global.fetch = jest.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      const auth = headers.get("Authorization");
      seenAuthHeaders.push(auth);
      if (auth === "Bearer refreshed-token") {
        return makeJsonResponse(200, { replayed: true });
      }
      return makeJsonResponse(401, { detail: "Unauthorized" });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => "stale-from-store",
      refreshAccessToken: async () => {
        refreshCount += 1;
        return "refreshed-token";
      },
      onAuthFailure,
    });

    const replayed = await apiRequest<{ replayed: boolean }>("/api/v3/workspace/me", {
      headers: { Authorization: "Bearer explicit-stale-header" },
    });
    expect(replayed).toEqual({ replayed: true });
    expect(refreshCount).toBe(1);
    expect(seenAuthHeaders).toEqual([
      "Bearer explicit-stale-header",
      "Bearer refreshed-token",
    ]);

    // Guest 401 (no Authorization header) must NOT invoke refreshAccessToken or onAuthFailure
    refreshCount = 0;
    configureApiAuthHandlers({
      getAccessToken: () => null,
      refreshAccessToken: async () => {
        refreshCount += 1;
        return "should-not-run";
      },
      onAuthFailure,
    });

    await expect(apiRequest("/api/v3/workspace/me")).rejects.toMatchObject({
      status: 401,
    });
    expect(refreshCount).toBe(0);
    expect(onAuthFailure).not.toHaveBeenCalled();
  });

  it("never replays failedToken on staggered 401s when getAccessToken lags behind rotation", async () => {
    let storeToken = "stale-1";
    let refreshCalls = 0;
    const rotatedTokens: string[] = [];
    const seenAuthHeaders: string[] = [];

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const headers = new Headers(init?.headers);
      const auth = headers.get("Authorization") ?? "";
      seenAuthHeaders.push(auth);

      if (url.endsWith("/req-slow") && auth === "Bearer stale-1") {
        // Return 401 AFTER req-fast has already finished refreshing
        await new Promise((r) => setTimeout(r, 35));
        return makeJsonResponse(401, { detail: "Expired" });
      }
      if (auth === "Bearer stale-1") {
        return makeJsonResponse(401, { detail: "Expired" });
      }
      if (auth === "Bearer fresh-2") {
        return makeJsonResponse(200, { ok: url });
      }
      return makeJsonResponse(401, { detail: "Unauthorized" });
    }) as typeof fetch;

    // Deliberately keep getAccessToken returning "stale-1" (lagging store update)
    configureApiAuthHandlers({
      getAccessToken: () => storeToken,
      refreshAccessToken: async () => {
        refreshCalls += 1;
        await new Promise((r) => setTimeout(r, 10));
        return "fresh-2";
      },
      onTokensRotated: (nextToken) => {
        rotatedTokens.push(nextToken);
      },
    });

    const [fastRes, slowRes] = await Promise.all([
      apiRequest<{ ok: string }>("/req-fast"),
      apiRequest<{ ok: string }>("/req-slow"),
    ]);

    expect(refreshCalls).toBe(1);
    expect(rotatedTokens).toEqual(["fresh-2"]);
    expect(fastRes.ok).toContain("/req-fast");
    expect(slowRes.ok).toContain("/req-slow");
    expect(seenAuthHeaders.filter((h) => h === "Bearer fresh-2")).toHaveLength(2);
    expect(seenAuthHeaders.filter((h) => h === "Bearer stale-1")).toHaveLength(2);
    void storeToken;
  });

  it("clears lastRefreshedToken on onAuthFailure so a delayed 401 never resurrects fresh-2, and isolates onTokensRotated errors", async () => {
    let storeToken: string | null = "stale-1";
    let refreshStep = 0;
    const seenAuthHeaders: string[] = [];
    const onAuthFailure = jest.fn(() => {
      storeToken = null;
    });

    global.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const auth = new Headers(init?.headers).get("Authorization") ?? "";
      seenAuthHeaders.push(auth);

      if (url.endsWith("/delayed-req") && auth === "Bearer stale-1") {
        // Delay so epoch 0->1 refresh AND subsequent auth failure both finish first
        await new Promise((r) => setTimeout(r, 45));
        return makeJsonResponse(401, { detail: "Expired" });
      }
      if (url.endsWith("/fast-req") && auth === "Bearer fresh-2") {
        return makeJsonResponse(200, { ok: true });
      }
      return makeJsonResponse(401, { detail: "Unauthorized" });
    }) as typeof fetch;

    configureApiAuthHandlers({
      getAccessToken: () => storeToken,
      refreshAccessToken: async () => {
        refreshStep += 1;
        if (refreshStep === 1) {
          storeToken = "fresh-2";
          return "fresh-2";
        }
        return null;
      },
      onTokensRotated: () => {
        // Storage callback failure must NOT leave refreshEpoch broken or crash replay
        throw new Error("Keychain write failed");
      },
      onAuthFailure,
    });

    // Launch delayed request at epoch 0 alongside fast request
    const delayedPromise = apiRequest("/delayed-req");
    await apiRequest("/fast-req");
    // Now fast-req succeeded with fresh-2 despite onTokensRotated throwing.
    // Next, fresh-2 fails 401 -> refresh returns null -> onAuthFailure clears storeToken to null.
    await expect(apiRequest("/revoke-check")).rejects.toMatchObject({ status: 401 });
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
    expect(storeToken).toBeNull();

    // Delayed 401 from epoch 0 finishes AFTER onAuthFailure -> MUST NOT replay "fresh-2"!
    seenAuthHeaders.length = 0;
    await expect(delayedPromise).rejects.toMatchObject({ status: 401 });
    expect(seenAuthHeaders).not.toContain("Bearer fresh-2");
  });
});
