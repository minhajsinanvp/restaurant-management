import { parseStoredJson } from "@/lib/apiCore";

export type KdsUser = { id: string; username?: string; email: string; role: string };

const KEYS = {
  slug: "meelmate.kds.tenant_slug",
  token: "meelmate.kds.token",
  user: "meelmate.kds.user",
} as const;

export function getSession() {
  if (typeof window === "undefined") {
    return { slug: null as string | null, token: null as string | null, user: null as KdsUser | null };
  }
  const parsed = parseStoredJson<KdsUser>(localStorage.getItem(KEYS.user));
  if (!parsed.ok) {
    // Corrupt stored user — treat as logged out.
    clearSession();
  }
  const user = parsed.ok ? parsed.value : null;
  return {
    slug: localStorage.getItem(KEYS.slug),
    token: localStorage.getItem(KEYS.token),
    user,
  };
}

export function setSession(slug: string, token: string, user: KdsUser) {
  localStorage.setItem(KEYS.slug, slug);
  localStorage.setItem(KEYS.token, token);
  localStorage.setItem(KEYS.user, JSON.stringify(user));
}

export function clearSession() {
  localStorage.removeItem(KEYS.slug);
  localStorage.removeItem(KEYS.token);
  localStorage.removeItem(KEYS.user);
}
