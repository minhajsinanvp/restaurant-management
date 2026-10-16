/**
 * Cross-tab session sync for the localStorage sessions (admin / ops / POS / KDS).
 *
 * A handoff or sign-out in another tab rewrites `meelmate.<surface>.*` keys; this tab
 * only hears about it through the `storage` event. Handoff writes several keys in a
 * row (clear, then set), so events are debounced and then the stored session is
 * compared with what this tab is showing:
 *   - same user, same shop       → refresh state (e.g. token re-issued)
 *   - signed out                 → refresh state (the surface guard sends you to login)
 *   - different user or shop     → full reload, so no screen keeps the old user's data
 */

export type SessionIdentity = {
  token: string | null;
  slug?: string | null;
  user: { id?: string | null } | null;
};

export type SessionChange = "none" | "refresh" | "signed-out" | "switched";

export function classifySessionChange(prev: SessionIdentity, next: SessionIdentity): SessionChange {
  const prevUser = prev.user?.id ?? null;
  const nextUser = next.user?.id ?? null;
  const prevSlug = prev.slug ?? null;
  const nextSlug = next.slug ?? null;
  if (prev.token === next.token && prevUser === nextUser && prevSlug === nextSlug) return "none";
  if (!next.token) return prev.token ? "signed-out" : "refresh";
  if (!prev.token) return "refresh"; // signed in from another tab
  if (prevUser !== nextUser || prevSlug !== nextSlug) return "switched";
  return "refresh";
}

/** Test seam for the hard reload. */
export const sessionSyncEnv = {
  reload: (): void => window.location.reload(),
};

export const SESSION_SYNC_DEBOUNCE_MS = 150;

/**
 * Call `onChange` (debounced) when another tab touches a key starting with `prefix`
 * (or clears all of localStorage). Returns an unsubscribe function.
 */
export function subscribeToSessionStorage(
  prefix: string,
  onChange: () => void,
  debounceMs: number = SESSION_SYNC_DEBOUNCE_MS,
): () => void {
  if (typeof window === "undefined") return () => {};
  let timer: ReturnType<typeof setTimeout> | null = null;
  const listener = (e: StorageEvent) => {
    if (e.storageArea && e.storageArea !== window.localStorage) return;
    if (e.key !== null && !e.key.startsWith(prefix)) return;
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      onChange();
    }, debounceMs);
  };
  window.addEventListener("storage", listener);
  return () => {
    window.removeEventListener("storage", listener);
    if (timer) clearTimeout(timer);
  };
}

/**
 * Wire a session hook to other tabs: re-read with `read()` after a change and either
 * hand the new value to `apply` or reload the page when the user / shop switched.
 * The reload only happens on the surface that owns the session (`surfacePath`, e.g.
 * "/admin"); elsewhere (the ops shell also reads the admin session) it just applies.
 */
export function followSessionAcrossTabs<T extends SessionIdentity>(
  prefix: string,
  initial: T,
  read: () => T,
  apply: (next: T) => void,
  surfacePath?: string,
): () => void {
  let current = initial;
  return subscribeToSessionStorage(prefix, () => {
    const next = read();
    const change = classifySessionChange(current, next);
    current = next;
    if (change === "none") return;
    if (change === "switched" && onSurface(surfacePath)) {
      sessionSyncEnv.reload();
      return;
    }
    apply(next);
  });
}

function onSurface(surfacePath: string | undefined): boolean {
  if (!surfacePath) return true;
  const path = window.location.pathname;
  return path === surfacePath || path.startsWith(`${surfacePath}/`);
}
