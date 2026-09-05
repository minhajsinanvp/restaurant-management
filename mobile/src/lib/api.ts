import { storage } from "./storage";
import { brand } from "../brand";

const TOKEN_KEY = "access_token";
const USER_KEY = "staff_user";

export function getApiBase(): string {
  return brand.apiUrl.replace(/\/$/, "");
}

async function getToken(): Promise<string | null> {
  return storage.getItem(TOKEN_KEY);
}

export async function setSession(
  access: string,
  user: { id: string; name: string; username: string; duty?: string },
) {
  await storage.setItem(TOKEN_KEY, access);
  await storage.setItem(USER_KEY, JSON.stringify(user));
}

export async function getStaffUser(): Promise<{
  id: string;
  name: string;
  username: string;
  duty?: string;
} | null> {
  const raw = await storage.getItem(USER_KEY);
  return raw ? JSON.parse(raw) : null;
}

export async function clearSession() {
  await storage.removeMany([TOKEN_KEY, USER_KEY]);
}

export async function api<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const base = getApiBase();
  const token = await getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`${base}${path}`, { ...options, headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const detail = err.detail || `Request failed (${res.status})`;
    // Prod JWT vs local SECRET_KEY, expired, revoked, etc. — drop session so UI returns to login.
    if (res.status === 401) {
      await clearSession();
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json();
}

export function unwrapList<T>(data: { results: T[] } | T[]): T[] {
  return Array.isArray(data) ? data : data.results;
}

export async function staffLogin(username: string, pin: string) {
  const base = getApiBase();
  let res: Response;
  try {
    res = await fetch(`${base}/auth/staff-login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, pin }),
    });
  } catch {
    throw new Error(
      `Network failed — cannot reach ${base}. On USB phone run: adb reverse tcp:8000 tcp:8000`,
    );
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Login failed");
  }
  const data = await res.json();
  await setSession(data.access, data.user);
  return data;
}
