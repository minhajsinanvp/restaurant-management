import { parseStoredJson } from "@/lib/apiCore";

import { forgetRememberedGets } from "./rememberedGets";

export type OpsUser = {
  id: string;
  username?: string;
  email: string;
  role: string;
};

const KEYS = {
  token: "meelmate.ops.token",
  user: "meelmate.ops.user",
} as const;

export function getOpsSession(): { token: string | null; user: OpsUser | null } {
  if (typeof window === "undefined") {
    return { token: null, user: null };
  }
  const parsed = parseStoredJson<OpsUser>(localStorage.getItem(KEYS.user));
  if (!parsed.ok) {
    // Corrupt stored user — treat as logged out.
    clearOpsSession();
  }
  const user = parsed.ok ? parsed.value : null;
  return {
    token: localStorage.getItem(KEYS.token),
    user,
  };
}

export function setOpsSession(token: string, user: OpsUser) {
  localStorage.setItem(KEYS.token, token);
  localStorage.setItem(KEYS.user, JSON.stringify(user));
}

export function clearOpsSession() {
  forgetRememberedGets();
  localStorage.removeItem(KEYS.token);
  localStorage.removeItem(KEYS.user);
}
