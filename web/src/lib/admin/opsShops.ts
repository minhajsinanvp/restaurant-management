import { tenantBaseDomain } from "@/lib/tenantHost";

export type ShopHost = {
  subdomain: string;
  domain: string;
  url: string;
};

export type OpsShop = {
  id: string;
  slug: string;
  name: string;
  status: string;
  owner_email: string | null;
  owner_username: string | null;
  days_left: number | null;
  trial_days?: number | null;
  trial_ends_at: string | null;
  created_at: string;
  print_agent_token?: string | null;
  print_agent_confirmed?: boolean;
  print_agent_confirmed_at?: string | null;
  features?: string[];
  preset?: string;
} & Partial<ShopHost>;

export type OpsCreatedLogin = {
  shop_code: string;
  username?: string;
  email: string;
  password: string;
} & Partial<ShopHost>;

export type OpsCreated = {
  tenant: OpsShop;
  login: OpsCreatedLogin;
  seed?: {
    tables_added: number;
    menu_items: number;
    menu_variants?: number;
    categories?: number;
    stock_added: number;
    stock_items?: number;
    recipes_linked?: number;
    recipe_components?: number;
    staff: { username?: string; email: string; password: string; role: string }[];
  };
  cleared?: {
    menu_items: number;
    menu_variants: number;
    categories: number;
    tables: number;
    stock_items: number;
    recipe_components?: number;
    suppliers: number;
    staff: number;
  };
};

export type OpsEnquiry = {
  id: string;
  requested_slug: string;
  business_name: string;
  contact_name: string;
  email: string;
  phone: string;
  message: string;
  source_path: string;
  status: "new" | "contacted" | "converted" | "closed";
  created_at: string;
};

export const ENQUIRY_STATUSES: OpsEnquiry["status"][] = [
  "new",
  "contacted",
  "converted",
  "closed",
];

const CREATED_LOGIN_KEY = "meelmate.ops.createdLogin";

export function shopHost(
  slug: string,
  extras?: Partial<ShopHost>,
): ShopHost {
  const subdomain = extras?.subdomain || slug;
  const domain = extras?.domain || tenantBaseDomain() || "meelmate.in";
  const url = extras?.url || `https://${subdomain}.${domain}`;
  return { subdomain, domain, url };
}

export function stashCreatedLogin(login: OpsCreatedLogin) {
  if (typeof window === "undefined") return;
  sessionStorage.setItem(CREATED_LOGIN_KEY, JSON.stringify(login));
}

export function consumeCreatedLogin(): OpsCreatedLogin | null {
  if (typeof window === "undefined") return null;
  const raw = sessionStorage.getItem(CREATED_LOGIN_KEY);
  if (!raw) return null;
  sessionStorage.removeItem(CREATED_LOGIN_KEY);
  try {
    return JSON.parse(raw) as OpsCreatedLogin;
  } catch {
    return null;
  }
}

export const opsApi = {
  sessionKind: "ops" as const,
  slug: null as null,
};

export type OpsPreviewSurface = "admin" | "pos" | "kds";

export type OpsPreviewSession = {
  surface: OpsPreviewSurface;
  path: string;
  slug: string;
  token: string;
  user: {
    id: string;
    username?: string;
    email: string;
    role: string;
  };
  as_role: string;
  as_username: string;
} & Partial<ShopHost>;
