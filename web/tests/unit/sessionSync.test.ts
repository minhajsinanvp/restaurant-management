import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clearSession as clearAdminSession, setSession as setAdminSession } from "@/lib/admin/session";
import { useAdminSession, type AdminSession } from "@/lib/admin/useAdminSession";
import { setSession as setPosSession } from "@/lib/pos/session";
import { usePosSession, type PosSession } from "@/lib/pos/usePosSession";
import {
  SESSION_SYNC_DEBOUNCE_MS,
  classifySessionChange,
  followSessionAcrossTabs,
  sessionSyncEnv,
  subscribeToSessionStorage,
} from "@/lib/sessionSync";

/** What the browser does in OTHER tabs after localStorage.setItem/removeItem. */
function fireStorage(key: string | null) {
  window.dispatchEvent(new StorageEvent("storage", { key, storageArea: window.localStorage }));
}

const owner = { id: "u-owner", email: "owner@x.test", role: "owner" };
const cashier = { id: "u-cash", email: "cash@x.test", role: "cashier" };

describe("classifySessionChange", () => {
  const s = (token: string | null, userId: string | null, slug: string | null = "cafe") => ({
    token,
    slug,
    user: userId ? { id: userId } : null,
  });

  it("identical → none", () => {
    expect(classifySessionChange(s("t1", "u1"), s("t1", "u1"))).toBe("none");
    expect(classifySessionChange(s(null, null), s(null, null))).toBe("none");
  });
  it("cleared → signed-out", () => {
    expect(classifySessionChange(s("t1", "u1"), s(null, null))).toBe("signed-out");
  });
  it("signed in from another tab → refresh", () => {
    expect(classifySessionChange(s(null, null), s("t2", "u2"))).toBe("refresh");
  });
  it("different user or shop → switched", () => {
    expect(classifySessionChange(s("t1", "u1"), s("t2", "u2"))).toBe("switched");
    expect(classifySessionChange(s("t1", "u1", "a"), s("t2", "u1", "b"))).toBe("switched");
  });
  it("same user, new token → refresh", () => {
    expect(classifySessionChange(s("t1", "u1"), s("t9", "u1"))).toBe("refresh");
  });
});

describe("subscribeToSessionStorage", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("debounces a burst of key writes into one callback and ignores other prefixes", () => {
    const cb = vi.fn();
    const off = subscribeToSessionStorage("meelmate.admin.", cb);
    fireStorage("meelmate.pos.token");
    fireStorage("something.else");
    vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS * 2);
    expect(cb).not.toHaveBeenCalled();

    // Handoff in another tab: clear() then set() = several events in a row.
    fireStorage("meelmate.admin.tenant_slug");
    fireStorage("meelmate.admin.token");
    fireStorage("meelmate.admin.user");
    vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS - 1);
    expect(cb).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(cb).toHaveBeenCalledTimes(1);

    // localStorage.clear() elsewhere → key null.
    fireStorage(null);
    vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS);
    expect(cb).toHaveBeenCalledTimes(2);

    off();
    fireStorage("meelmate.admin.token");
    vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS);
    expect(cb).toHaveBeenCalledTimes(2);
  });
});

describe("followSessionAcrossTabs", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    window.history.replaceState(null, "", "/admin/dashboard");
  });
  afterEach(() => {
    vi.useRealTimers();
    window.history.replaceState(null, "", "/");
  });

  it("reloads on a user switch only on the owning surface", () => {
    const reload = vi.spyOn(sessionSyncEnv, "reload").mockImplementation(() => {});
    const apply = vi.fn();
    let stored = { token: "t1", slug: "cafe", user: { id: "u1" } };
    const off = followSessionAcrossTabs("meelmate.admin.", stored, () => stored, apply, "/admin");

    stored = { token: "t2", slug: "cafe", user: { id: "u2" } };
    fireStorage("meelmate.admin.token");
    vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS);
    expect(reload).toHaveBeenCalledTimes(1);
    expect(apply).not.toHaveBeenCalled();

    // On /superadmin the admin session is only displayed: apply, don't reload.
    window.history.replaceState(null, "", "/superadmin/shops");
    stored = { token: "t3", slug: "other", user: { id: "u3" } };
    fireStorage("meelmate.admin.token");
    vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS);
    expect(reload).toHaveBeenCalledTimes(1);
    expect(apply).toHaveBeenCalledWith(stored);
    off();
  });
});

// ---------------------------------------------------------------------------
// Hooks, rendered for real (React 19 act + jsdom).
// ---------------------------------------------------------------------------
type Probe<T> = { current: T | null };

function mountHook<T>(useHook: () => T): { probe: Probe<T>; root: Root; host: HTMLElement } {
  const probe: Probe<T> = { current: null };
  function Harness() {
    probe.current = useHook();
    return null;
  }
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  act(() => root.render(createElement(Harness)));
  return { probe, root, host };
}

describe("session hooks follow other tabs", () => {
  let mounted: { root: Root; host: HTMLElement } | null = null;

  beforeEach(() => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    vi.useFakeTimers();
    localStorage.clear();
  });
  afterEach(() => {
    if (mounted) {
      act(() => mounted!.root.unmount());
      mounted.host.remove();
      mounted = null;
    }
    vi.useRealTimers();
    localStorage.clear();
    window.history.replaceState(null, "", "/");
  });

  it("useAdminSession: sign-out in another tab clears the token (shell then redirects to login)", () => {
    window.history.replaceState(null, "", "/admin/menu");
    setAdminSession("democafe", "tok-owner", owner);
    const { probe, root, host } = mountHook<AdminSession>(useAdminSession);
    mounted = { root, host };
    expect(probe.current).toMatchObject({ ready: true, token: "tok-owner", user: { id: owner.id } });

    clearAdminSession();
    act(() => {
      fireStorage("meelmate.admin.token");
      vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS);
    });
    expect(probe.current).toMatchObject({ ready: true, token: null, user: null });
  });

  it("useAdminSession: handoff to another user in another tab reloads this tab", () => {
    window.history.replaceState(null, "", "/admin/menu");
    const reload = vi.spyOn(sessionSyncEnv, "reload").mockImplementation(() => {});
    setAdminSession("democafe", "tok-owner", owner);
    const { root, host } = mountHook<AdminSession>(useAdminSession);
    mounted = { root, host };

    // applyHandoffSession(): clear, then set the new user.
    clearAdminSession();
    setAdminSession("democafe", "tok-cash", cashier);
    act(() => {
      fireStorage("meelmate.admin.tenant_slug");
      fireStorage("meelmate.admin.token");
      fireStorage("meelmate.admin.user");
      vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS);
    });
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("usePosSession: picks up a sign-in made in another tab", () => {
    window.history.replaceState(null, "", "/pos/floor");
    const { probe, root, host } = mountHook<PosSession>(usePosSession);
    mounted = { root, host };
    expect(probe.current).toMatchObject({ ready: true, token: null });

    setPosSession("democafe", "tok-pos", cashier);
    act(() => {
      fireStorage("meelmate.pos.user");
      vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS);
    });
    expect(probe.current).toMatchObject({ token: "tok-pos", user: { id: cashier.id } });
  });

  it("unmount stops listening", () => {
    window.history.replaceState(null, "", "/admin/menu");
    const reload = vi.spyOn(sessionSyncEnv, "reload").mockImplementation(() => {});
    setAdminSession("democafe", "tok-owner", owner);
    const { root, host } = mountHook<AdminSession>(useAdminSession);
    act(() => root.unmount());
    host.remove();

    setAdminSession("democafe", "tok-cash", cashier);
    fireStorage("meelmate.admin.token");
    vi.advanceTimersByTime(SESSION_SYNC_DEBOUNCE_MS * 2);
    expect(reload).not.toHaveBeenCalled();
  });
});
