import { brand } from "@/brand";

const TOKEN_KEY = "access_token";
const REFRESH_KEY = "refresh_token";
const USER_KEY = "session_user";

export type SessionUser = {
  id: string;
  name: string;
  username: string;
  role?: string;
  duty?: string;
  tenant_name?: string | null;
  tenant_slug?: string | null;
};

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

export function setTokens(access: string, refresh: string) {
  localStorage.setItem(TOKEN_KEY, access);
  localStorage.setItem(REFRESH_KEY, refresh);
}

export function setSessionUser(user: SessionUser | null) {
  if (typeof window === "undefined") return;
  if (!user) localStorage.removeItem(USER_KEY);
  else localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function getSessionUser(): SessionUser | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as SessionUser;
  } catch {
    return null;
  }
}

export function clearTokens() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
}

function loginRedirectPath() {
  if (typeof window === "undefined") return "/login";
  return window.location.pathname.startsWith("/serve") ? "/serve/login" : "/login";
}

async function request<T = unknown>(url: string, options: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, options);
  } catch {
    throw new Error(
      `Cannot reach API at ${brand.apiUrl}. Start the backend: cd backend && source .venv/bin/activate && USE_SQLITE=1 python manage.py runserver 8000`,
    );
  }
  if (res.status === 401) {
    clearTokens();
    if (typeof window !== "undefined") window.location.href = loginRedirectPath();
    throw new Error("Unauthorized");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Request failed (${res.status})`);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export async function apiFetch<T = unknown>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  return request<T>(`${brand.apiUrl}${path}`, { ...options, headers });
}

export async function login(username: string, password: string) {
  const data = await request<{
    access: string;
    refresh: string;
    user?: SessionUser;
  }>(`${brand.apiUrl}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  setTokens(data.access, data.refresh);
  if (data.user) setSessionUser(data.user);
  else setSessionUser(null);
  return data;
}

export async function staffLogin(username: string, pin: string, tenantSlug?: string) {
  const body: Record<string, string> = { username, pin };
  if (tenantSlug?.trim()) body.tenant_slug = tenantSlug.trim();
  const data = await request<{
    access: string;
    refresh: string;
    user: SessionUser;
  }>(`${brand.apiUrl}/auth/staff-login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  setTokens(data.access, data.refresh);
  setSessionUser(data.user);
  return data;
}

export function logout(toLogin = "/login") {
  clearTokens();
  window.location.href = toLogin;
}

export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export function unwrapList<T>(data: Paginated<T> | T[]): T[] {
  return Array.isArray(data) ? data : data.results;
}
