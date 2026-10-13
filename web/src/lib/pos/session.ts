import { parseStoredJson } from "@/lib/apiCore";

export type PosUser = {
  id: string;
  username?: string;
  email: string;
  role: string;
};

const KEYS = {
  slug: "meelmate.pos.tenant_slug",
  token: "meelmate.pos.token",
  user: "meelmate.pos.user",
  branchId: "meelmate.pos.branch_id",
} as const;

export function getSession(): {
  slug: string | null;
  token: string | null;
  user: PosUser | null;
  branchId: string | null;
} {
  if (typeof window === "undefined") {
    return { slug: null, token: null, user: null, branchId: null };
  }
  const parsed = parseStoredJson<PosUser>(localStorage.getItem(KEYS.user));
  if (!parsed.ok) {
    // Corrupt stored user — treat as logged out.
    clearSession();
  }
  const user = parsed.ok ? parsed.value : null;
  return {
    slug: localStorage.getItem(KEYS.slug),
    token: localStorage.getItem(KEYS.token),
    user,
    branchId: localStorage.getItem(KEYS.branchId),
  };
}

export function setSession(slug: string, token: string, user: PosUser) {
  localStorage.setItem(KEYS.slug, slug);
  localStorage.setItem(KEYS.token, token);
  localStorage.setItem(KEYS.user, JSON.stringify(user));
}

export function setBranchId(branchId: string | null) {
  if (typeof window === "undefined") return;
  if (branchId) localStorage.setItem(KEYS.branchId, branchId);
  else localStorage.removeItem(KEYS.branchId);
}

export function clearSession() {
  localStorage.removeItem(KEYS.slug);
  localStorage.removeItem(KEYS.token);
  localStorage.removeItem(KEYS.user);
  localStorage.removeItem(KEYS.branchId);
}
