import { parseStoredJson } from "@/lib/apiCore";

import { forgetRememberedGets } from "./rememberedGets";

export type AdminUser = {
  id: string;
  username?: string;
  email: string;
  role: string;
};

const KEYS = {
  slug: "meelmate.admin.tenant_slug",
  token: "meelmate.admin.token",
  user: "meelmate.admin.user",
  branchId: "meelmate.admin.branch_id",
} as const;

export function getSession(): {
  slug: string | null;
  token: string | null;
  user: AdminUser | null;
  branchId: string | null;
} {
  if (typeof window === "undefined") {
    return { slug: null, token: null, user: null, branchId: null };
  }
  const parsed = parseStoredJson<AdminUser>(localStorage.getItem(KEYS.user));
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

export function setSession(slug: string, token: string, user: AdminUser) {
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
  forgetRememberedGets();
  localStorage.removeItem(KEYS.slug);
  localStorage.removeItem(KEYS.token);
  localStorage.removeItem(KEYS.user);
  localStorage.removeItem(KEYS.branchId);
}
