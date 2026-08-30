import AsyncStorage from "@react-native-async-storage/async-storage";

const TOKEN_KEY = "access_token";
const API_BASE_KEY = "api_base";
const USER_KEY = "staff_user";

export async function getApiBase(): Promise<string> {
  return (await AsyncStorage.getItem(API_BASE_KEY)) || "http://10.0.2.2:8000/api";
}

export async function setApiBase(url: string) {
  await AsyncStorage.setItem(API_BASE_KEY, url.replace(/\/$/, ""));
}

async function getToken(): Promise<string | null> {
  return AsyncStorage.getItem(TOKEN_KEY);
}

export async function setSession(access: string, user: { id: string; name: string; username: string }) {
  await AsyncStorage.setItem(TOKEN_KEY, access);
  await AsyncStorage.setItem(USER_KEY, JSON.stringify(user));
}

export async function getStaffUser() {
  const raw = await AsyncStorage.getItem(USER_KEY);
  return raw ? JSON.parse(raw) : null;
}

export async function clearSession() {
  await AsyncStorage.multiRemove([TOKEN_KEY, USER_KEY]);
}

export async function api<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const base = await getApiBase();
  const token = await getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`${base}${path}`, { ...options, headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export function unwrapList<T>(data: { results: T[] } | T[]): T[] {
  return Array.isArray(data) ? data : data.results;
}

export async function staffLogin(username: string, pin: string, tenantSlug?: string) {
  const base = await getApiBase();
  const body: Record<string, string> = { username, pin };
  if (tenantSlug) body.tenant_slug = tenantSlug;
  const res = await fetch(`${base}/auth/staff-login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Login failed");
  }
  const data = await res.json();
  await setSession(data.access, data.user);
  return data;
}
