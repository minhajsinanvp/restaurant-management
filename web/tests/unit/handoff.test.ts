// lib/handoff.ts: a handoff must replace an existing session for another user, and a
// second redeem call while one is in flight must not fall back to the stored session.
import { afterEach, describe, expect, it, vi } from "vitest";

import { applyHandoffSession, redeemHandoffArrival, type RedeemedHandoff } from "@/lib/handoff";

afterEach(() => {
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
  document.cookie = "mm_handoff_bind=; Max-Age=0; Path=/";
});

describe("redeemHandoffArrival", () => {
  it("returns the same in-flight redemption to a second caller", async () => {
    history.replaceState(null, "", "/admin/login#mmcode=abc123&shop=democafe");
    document.cookie = "mm_handoff_bind=deadbeef; Path=/";
    let resolveFetch: (r: Response) => void = () => {};
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveFetch = resolve;
        }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const first = redeemHandoffArrival("admin");
    const second = redeemHandoffArrival("admin"); // e.g. StrictMode / gate re-run
    expect(second).toBe(first);
    expect(window.location.hash).toBe(""); // fragment stripped

    resolveFetch(
      new Response(
        JSON.stringify({
          ok: true,
          data: { token: "tok-manager", user: { id: "2", email: "m@x.test", role: "manager" }, branch_id: null },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    const result = await first;
    expect(result.status).toBe("ok");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    // Once settled, a later visit without a code sees "none" (no replay of old sessions).
    expect(await redeemHandoffArrival("admin")).toEqual({ status: "none" });
  });
});

describe("applyHandoffSession", () => {
  it("clears the previous user's session before storing the new one", () => {
    const store = new Map<string, string>([
      ["token", "tok-owner"],
      ["user", "owner"],
      ["branch", "branch-owner"],
    ]);
    const session: RedeemedHandoff = {
      slug: "democafe",
      token: "tok-manager",
      user: { id: "2", email: "m@x.test", role: "manager" },
      branchId: null,
    };
    const navigate = vi.fn();
    applyHandoffSession(
      session,
      {
        clear: () => store.clear(),
        set: (slug, token, user) => {
          store.set("slug", slug);
          store.set("token", token);
          store.set("user", user.role);
        },
        setBranchId: (id) => {
          if (id) store.set("branch", id);
          else store.delete("branch");
        },
      },
      "/admin",
      navigate,
    );
    expect(store.get("token")).toBe("tok-manager");
    expect(store.get("user")).toBe("manager");
    expect(store.has("branch")).toBe(false); // owner's branch not inherited
    expect(navigate).toHaveBeenCalledWith("/admin");
  });
});
