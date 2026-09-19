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
  const raw = localStorage.getItem(KEYS.user);
  return {
    token: localStorage.getItem(KEYS.token),
    user: raw ? (JSON.parse(raw) as OpsUser) : null,
  };
}

export function setOpsSession(token: string, user: OpsUser) {
  localStorage.setItem(KEYS.token, token);
  localStorage.setItem(KEYS.user, JSON.stringify(user));
}

export function clearOpsSession() {
  localStorage.removeItem(KEYS.token);
  localStorage.removeItem(KEYS.user);
}
