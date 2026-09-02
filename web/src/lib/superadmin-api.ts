import { brand } from "@/brand";

const TOKEN_KEY = "superadmin_access_token";
const REFRESH_KEY = "superadmin_refresh_token";

export function getSuperadminToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

export function setSuperadminTokens(access: string, refresh: string) {
  localStorage.setItem(TOKEN_KEY, access);
  localStorage.setItem(REFRESH_KEY, refresh);
}

export function clearSuperadminTokens() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

export async function superadminFetch<T = unknown>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const token = getSuperadminToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`${brand.apiUrl}${path}`, { ...options, headers });
  if (res.status === 401) {
    clearSuperadminTokens();
    if (typeof window !== "undefined") window.location.href = "/superadmin/login";
    throw new Error("Unauthorized");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Request failed (${res.status})`);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export async function superadminLogin(username: string, password: string) {
  const res = await fetch(`${brand.apiUrl}/auth/superadmin-login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Login failed");
  }
  const data = await res.json();
  setSuperadminTokens(data.access, data.refresh);
  return data;
}

export function superadminLogout() {
  clearSuperadminTokens();
  window.location.href = "/superadmin/login";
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

export type Restaurant = {
  id: string;
  name: string;
  slug: string;
  is_active: boolean;
  created_at: string;
  admin_count: number;
  staff_count: number;
  order_count: number;
  phone: string;
  address: string;
  admin_username: string;
};

export type RestaurantOverview = {
  counts: {
    categories: number;
    menu_items: number;
    menu_items_available: number;
    staff: number;
    staff_active: number;
    tables: number;
    orders_total: number;
    orders_open: number;
    orders_today: number;
  };
  revenue: {
    today: number;
    yesterday: number;
    last_7_days: number;
    last_30_days: number;
  };
  orders_paid: {
    today: number;
    yesterday: number;
    last_7_days: number;
    last_30_days: number;
  };
  avg_order_minutes: number | null;
  orders_by_day: { date: string; orders: number; paid_orders: number; revenue: number }[];
  recent_orders: {
    id: string;
    table: string;
    status: string;
    staff: string | null;
    item_count: number;
    total: number;
    placed_at: string;
    closed_at: string | null;
  }[];
  menu_items: {
    id: string;
    name: string;
    price: number;
    available: boolean;
    is_veg: boolean;
    category_name: string;
    created_at: string;
  }[];
  staff: {
    id: string;
    name: string;
    username: string;
    is_active: boolean;
    last_login_at: string | null;
  }[];
};

export type AuditLogEntry = {
  id: string;
  action: string;
  message: string;
  resource_type: string;
  resource_id: string;
  user_name: string | null;
  user_username: string | null;
  tenant_name: string | null;
  tenant_slug: string | null;
  ip_address: string | null;
  created_at: string;
  metadata: Record<string, unknown>;
};
