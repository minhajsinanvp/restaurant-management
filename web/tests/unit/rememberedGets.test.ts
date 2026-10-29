import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "@/lib/admin/api";
import {
  REMEMBER_FRESH_MS,
  REMEMBER_MAX_AGE_MS,
  forgetRememberedGets,
  onRememberedChange,
  rememberedRead,
} from "@/lib/admin/rememberedGets";
import { clearSession, setBranchId, setSession } from "@/lib/admin/session";

/** Let the quiet refresh (and its change notice) finish. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("rememberedRead", () => {
  beforeEach(() => forgetRememberedGets());

  it("waits for the server the first time, then answers from memory while fresh", async () => {
    const fetcher = vi.fn().mockResolvedValue(["T1"]);
    await expect(rememberedRead("k", fetcher)).resolves.toEqual(["T1"]);
    await expect(rememberedRead("k", fetcher)).resolves.toEqual(["T1"]);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("shows the remembered list at once, refreshes quietly and tells pages when it changed", async () => {
    const t0 = Date.now();
    const fetcher = vi.fn().mockResolvedValueOnce(["T1"]).mockResolvedValueOnce(["T1", "T2"]);
    const onChange = vi.fn();
    const stop = onRememberedChange(onChange);
    await rememberedRead("k", fetcher, t0);

    const later = Date.now() + REMEMBER_FRESH_MS + 100;
    await expect(rememberedRead("k", fetcher, later)).resolves.toEqual(["T1"]);
    expect(fetcher).toHaveBeenCalledTimes(2);
    await settle();
    expect(onChange).toHaveBeenCalledTimes(1);
    // The page's reload right after gets the new answer from memory, without another request.
    await expect(rememberedRead("k", fetcher)).resolves.toEqual(["T1", "T2"]);
    expect(fetcher).toHaveBeenCalledTimes(2);
    stop();
  });

  it("does not reload pages when the refresh brought the same answer", async () => {
    const t0 = Date.now();
    const fetcher = vi.fn().mockResolvedValue(["T1"]);
    const onChange = vi.fn();
    const stop = onRememberedChange(onChange);
    await rememberedRead("k", fetcher, t0);
    await rememberedRead("k", fetcher, Date.now() + REMEMBER_FRESH_MS + 100);
    await settle();
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(onChange).not.toHaveBeenCalled();
    stop();
  });

  it("drops a copy older than the max age and waits for the server", async () => {
    const t0 = Date.now();
    const fetcher = vi.fn().mockResolvedValueOnce(["old"]).mockResolvedValueOnce(["new"]);
    await rememberedRead("k", fetcher, t0);
    await expect(
      rememberedRead("k", fetcher, Date.now() + REMEMBER_MAX_AGE_MS + 100),
    ).resolves.toEqual(["new"]);
  });

  it("gives each caller its own copy", async () => {
    const fetcher = vi.fn().mockResolvedValue([{ code: "T1" }]);
    await rememberedRead("k", fetcher);
    const first = await rememberedRead<{ code: string }[]>("k", fetcher);
    first[0].code = "changed";
    first.push({ code: "T9" });
    await expect(rememberedRead("k", fetcher)).resolves.toEqual([{ code: "T1" }]);
  });

  it("does not store a refresh that started before a forget (a write)", async () => {
    const t0 = Date.now();
    let release: (v: string[]) => void = () => {};
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(["before"])
      .mockImplementationOnce(() => new Promise<string[]>((r) => (release = r)))
      .mockResolvedValueOnce(["after save"]);
    await rememberedRead("k", fetcher, t0);
    await rememberedRead("k", fetcher, Date.now() + REMEMBER_FRESH_MS + 100); // quiet refresh in flight
    forgetRememberedGets();
    release(["stale"]);
    await settle();
    await expect(rememberedRead("k", fetcher)).resolves.toEqual(["after save"]);
  });
});

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify({ ok: true, data: body }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

describe("admin api() with remember", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    localStorage.clear();
    forgetRememberedGets();
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
    fetchMock.mockImplementation(() => Promise.resolve(jsonResponse([{ id: "t1" }])));
    setSession("democafe", "tok-1", { id: "u1", email: "o@x.test", role: "owner" });
  });

  afterEach(() => {
    localStorage.clear();
    vi.unstubAllGlobals();
  });

  it("remembers only reads that ask for it", async () => {
    await api("/tables/", { remember: true });
    await api("/tables/", { remember: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await api("/tables/");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("forgets every list after a write", async () => {
    await api("/tables/", { remember: true });
    await api("/tables/", { method: "POST", body: { code: "T2" } });
    await api("/tables/", { remember: true });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("keeps lists apart per branch and forgets them at sign-out", async () => {
    await api("/tables/", { remember: true });
    setBranchId("b2");
    await api("/tables/", { remember: true });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    clearSession();
    setSession("democafe", "tok-1", { id: "u1", email: "o@x.test", role: "owner" });
    setBranchId("b2");
    await api("/tables/", { remember: true });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });
});
