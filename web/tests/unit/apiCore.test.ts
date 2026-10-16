import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  API_BASE,
  ApiError,
  FORBIDDEN_MESSAGE,
  NETWORK_ERROR_MESSAGE,
  OFFLINE_MESSAGE,
  RATE_LIMITED_MESSAGE,
  SESSION_EXPIRED_MESSAGE,
  SUBSCRIPTION_EXPIRED,
  SUBSCRIPTION_EXPIRED_MESSAGE,
  TENANT_SUSPENDED,
  TENANT_SUSPENDED_MESSAGE,
  apiErrorFromResponse,
  badResponseError,
  consumeAuthNotice,
  isAccountStateError,
  isInvalidTokenResponse,
  isReadOnlyAccount,
  networkError,
  parseStoredJson,
} from "@/lib/apiCore";
import { api as adminApi } from "@/lib/admin/api";
import { getSession as getAdminSession, setSession as setAdminSession } from "@/lib/admin/session";
import { api as kdsApi } from "@/lib/kds/api";
import { getSession as getKdsSession, setSession as setKdsSession } from "@/lib/kds/session";
import { api } from "@/lib/pos/api";
import { getSession, setSession } from "@/lib/pos/session";

describe("isInvalidTokenResponse", () => {
  it("treats every 401 as an invalid token", () => {
    expect(isInvalidTokenResponse(401, "whatever")).toBe(true);
  });
  it("treats 403 'Invalid token' / 'Token expired' as invalid token", () => {
    expect(isInvalidTokenResponse(403, "Invalid token.")).toBe(true);
    expect(isInvalidTokenResponse(403, "Token expired")).toBe(true);
  });
  it("never treats account-state codes as an invalid token", () => {
    expect(isInvalidTokenResponse(403, "Token expired", TENANT_SUSPENDED)).toBe(false);
    expect(isInvalidTokenResponse(403, "Subscription expired", SUBSCRIPTION_EXPIRED)).toBe(false);
    expect(isInvalidTokenResponse(401, "x", "not_authenticated")).toBe(true);
  });
  it("does not treat a plain 403 as an invalid token", () => {
    expect(isInvalidTokenResponse(403, "You do not have permission to perform this action.")).toBe(
      false,
    );
  });
});

describe("apiErrorFromResponse", () => {
  const env = (code: string, message: string, request_id?: string) => ({
    ok: false,
    error: { code, message },
    meta: request_id ? { request_id } : {},
  });

  it("maps 429 to the rate-limited copy", () => {
    const e = apiErrorFromResponse(429, "Too Many Requests", env("throttled", "Request was throttled."), false);
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(429);
    expect(e.message).toBe(RATE_LIMITED_MESSAGE);
  });

  it("maps 401 to session expired only when auth was sent", () => {
    expect(apiErrorFromResponse(401, "Unauthorized", env("not_authenticated", "Invalid token."), true).message).toBe(
      SESSION_EXPIRED_MESSAGE,
    );
    // Login form (no token sent): show the server's message, e.g. bad password.
    expect(
      apiErrorFromResponse(401, "Unauthorized", env("invalid_credentials", "Wrong email or password."), false)
        .message,
    ).toBe("Wrong email or password.");
  });

  it("replaces DRF's generic 403 text with friendly copy", () => {
    const e = apiErrorFromResponse(
      403,
      "Forbidden",
      env("permission_denied", "You do not have permission to perform this action."),
      true,
    );
    expect(e.message).toBe(FORBIDDEN_MESSAGE);
    expect(e.code).toBe("permission_denied");
  });

  it("keeps a specific 403 reason after the friendly prefix", () => {
    const e = apiErrorFromResponse(403, "Forbidden", env("role", "Owners or managers only."), true);
    expect(e.message).toBe(`${FORBIDDEN_MESSAGE} Owners or managers only.`);
  });

  it("appends the request id as a support reference", () => {
    const e = apiErrorFromResponse(400, "Bad Request", env("validation_error", "Qty must be > 0", "req-42"), true);
    expect(e.message).toBe("Qty must be > 0 (Ref: req-42)");
    expect(e.requestId).toBe("req-42");
  });

  it("ignores the '-' placeholder request id and falls back to statusText", () => {
    const e = apiErrorFromResponse(500, "Internal Server Error", { meta: { request_id: "-" } }, true);
    expect(e.requestId).toBeNull();
    expect(e.code).toBe("http_error");
    expect(e.message).toBe("Internal Server Error");
  });
});

describe("account-state errors (tenant_suspended / subscription_expired)", () => {
  const env = (code: string, message: string, request_id?: string) => ({
    ok: false,
    error: { code, message },
    meta: request_id ? { request_id } : {},
  });

  it("suspended shop → support copy, keeps code and request ref", () => {
    const e = apiErrorFromResponse(403, "Forbidden", env(TENANT_SUSPENDED, "Tenant is suspended.", "rq-9"), true);
    expect(e.code).toBe(TENANT_SUSPENDED);
    expect(e.status).toBe(403);
    expect(e.message).toBe(`${TENANT_SUSPENDED_MESSAGE} (Ref: rq-9)`);
    expect(e.requestId).toBe("rq-9");
    expect(isAccountStateError(e)).toBe(true);
    expect(isReadOnlyAccount(e)).toBe(false);
  });

  it("expired plan → read-only copy, not the generic forbidden prefix", () => {
    const e = apiErrorFromResponse(403, "Forbidden", env(SUBSCRIPTION_EXPIRED, "Subscription expired."), true);
    expect(e.message).toBe(SUBSCRIPTION_EXPIRED_MESSAGE);
    expect(e.message).not.toContain(FORBIDDEN_MESSAGE);
    expect(isAccountStateError(e)).toBe(true);
    expect(isReadOnlyAccount(e)).toBe(true);
  });

  it("other codes are not account-state errors (and prototype keys don't match)", () => {
    const e = apiErrorFromResponse(403, "Forbidden", env("constructor", "nope"), true);
    expect(isAccountStateError(e)).toBe(false);
    expect(e.message).toBe(`${FORBIDDEN_MESSAGE} nope`);
    expect(isAccountStateError(new Error("x"))).toBe(false);
  });
});

describe("networkError / badResponseError", () => {
  it("network error has status 0", () => {
    const e = networkError();
    expect(e.status).toBe(0);
    expect(e.code).toBe("network_error");
    expect(e.message).toBe(NETWORK_ERROR_MESSAGE);
  });
  it("says 'offline' when the device reports no network", () => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const e = networkError();
    expect(e.code).toBe("network_error");
    expect(e.message).toBe(OFFLINE_MESSAGE);
  });
  it("non-JSON 429 still reads as throttled", () => {
    expect(badResponseError(429).message).toBe(RATE_LIMITED_MESSAGE);
  });
  it("5xx vs 4xx copy", () => {
    expect(badResponseError(502).message).toMatch(/had a problem/);
    expect(badResponseError(404).message).toMatch(/Unexpected response/);
  });
});

describe("parseStoredJson", () => {
  it("handles empty, valid, corrupt and non-object values", () => {
    expect(parseStoredJson(null)).toEqual({ ok: true, value: null });
    expect(parseStoredJson('{"id":"1"}')).toEqual({ ok: true, value: { id: "1" } });
    expect(parseStoredJson("{oops")).toEqual({ ok: false });
    expect(parseStoredJson("42")).toEqual({ ok: false });
  });
});

// ---------------------------------------------------------------------------
// End-to-end through the POS client with fetch mocked.
// ---------------------------------------------------------------------------
function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("pos api() error mapping (fetch mocked)", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
    setSession("democafe", "tok-1", { id: "u1", email: "o@x.test", role: "owner" });
  });

  afterEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  it("returns data and sends tenant + auth headers", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { ok: true, data: { hello: "world" } }));
    await expect(api("/ping/")).resolves.toEqual({ hello: "world" });
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/ping\/$/);
    expect(init.headers["X-Tenant-Slug"]).toBe("democafe");
    expect(init.headers.Authorization).toBe("Token tok-1");
  });

  it("401 → session expired, session cleared, notice stored", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(401, { ok: false, error: { code: "not_authenticated", message: "Invalid token." } }),
    );
    await expect(api("/orders/")).rejects.toMatchObject({ status: 401, message: SESSION_EXPIRED_MESSAGE });
    expect(getSession().token).toBeNull();
    expect(consumeAuthNotice()).toBe(SESSION_EXPIRED_MESSAGE);
    expect(consumeAuthNotice()).toBeNull(); // read-and-clear
  });

  it("403 → friendly forbidden, session kept", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(403, {
        ok: false,
        error: { code: "permission_denied", message: "You do not have permission to perform this action." },
      }),
    );
    await expect(api("/menu/items/", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 403,
      message: FORBIDDEN_MESSAGE,
    });
    expect(getSession().token).toBe("tok-1");
  });

  it("429 → rate limited", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(429, { ok: false, error: { code: "throttled", message: "Request was throttled." } }),
    );
    await expect(api("/auth/login/", { auth: false })).rejects.toMatchObject({
      status: 429,
      message: RATE_LIMITED_MESSAGE,
    });
  });

  it("fetch rejection → network error (status 0)", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(api("/orders/")).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("non-JSON 502 (proxy error page) → bad_response", async () => {
    fetchMock.mockResolvedValueOnce(new Response("<html>Bad Gateway</html>", { status: 502 }));
    await expect(api("/orders/")).rejects.toMatchObject({ status: 502, code: "bad_response" });
  });

  it("200 with ok:false is still an error", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(200, { ok: false, error: { code: "conflict", message: "Table busy" }, meta: { request_id: "r1" } }),
    );
    await expect(api("/orders/")).rejects.toMatchObject({ code: "conflict", message: "Table busy (Ref: r1)" });
  });
});

describe("account-state 403s keep the user signed in (all clients)", () => {
  const fetchMock = vi.fn();
  const suspended = () =>
    jsonResponse(403, {
      ok: false,
      error: { code: TENANT_SUSPENDED, message: "Token expired" },
      meta: { request_id: "rq-1" },
    });

  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });

  it("POS", async () => {
    setSession("democafe", "tok-p", { id: "u1", email: "o@x.test", role: "owner" });
    fetchMock.mockResolvedValueOnce(suspended());
    await expect(api("/orders/")).rejects.toMatchObject({
      code: TENANT_SUSPENDED,
      message: `${TENANT_SUSPENDED_MESSAGE} (Ref: rq-1)`,
    });
    expect(getSession().token).toBe("tok-p");
    expect(consumeAuthNotice()).toBeNull();
  });

  it("Admin", async () => {
    setAdminSession("democafe", "tok-a", { id: "u1", email: "o@x.test", role: "owner" });
    fetchMock.mockResolvedValueOnce(
      jsonResponse(403, { ok: false, error: { code: SUBSCRIPTION_EXPIRED, message: "Token expired" } }),
    );
    await expect(adminApi("/menu/items/", { method: "POST", body: {} })).rejects.toMatchObject({
      code: SUBSCRIPTION_EXPIRED,
      message: SUBSCRIPTION_EXPIRED_MESSAGE,
    });
    expect(getAdminSession().token).toBe("tok-a");
  });

  it("KDS", async () => {
    setKdsSession("democafe", "tok-k", { id: "u1", email: "k@x.test", role: "kitchen" });
    fetchMock.mockResolvedValueOnce(suspended());
    await expect(kdsApi("/kds/tickets/")).rejects.toMatchObject({ code: TENANT_SUSPENDED });
    expect(getKdsSession().token).toBe("tok-k");
  });
});

describe("API base", () => {
  it("never points a test/prod build at a developer machine's 127.0.0.1", () => {
    expect(API_BASE).not.toContain("127.0.0.1");
  });
});
