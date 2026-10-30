import type { ModuleDescribe } from "@/lib/admin/planModules";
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
  /** Preset match of `features` (plan-modules.md § Describing a set), e.g. "Restaurant + 2 extras". */
  describe?: ModuleDescribe | null;
  print_agents_summary?: OpsPrintAgentsSummary;
  /** Why the shop can't be deleted yet; null = can delete (ops-admin.md § Delete a shop). */
  delete_blocked?: OpsDeleteBlocked | null;
} & Partial<ShopHost>;

export type OpsDeleteBlocked =
  | "shop_has_platform_staff"
  | "shop_has_bills"
  | "shop_not_suspended";

export const DELETE_BLOCKED_TEXT: Record<OpsDeleteBlocked, string> = {
  shop_has_platform_staff: "A MeelMate staff login belongs to this shop, so it can't be deleted.",
  shop_has_bills:
    "This shop has closed bills. They must be kept for GST, so it can only be suspended.",
  shop_not_suspended:
    "Suspend the shop first: set Status to suspended and save. Then you can delete it.",
};

/** `print_agents_summary` on every ops shop row (print-jobs.md § Ops). */
export type OpsPrintAgentsSummary = {
  total: number;
  online: number;
  /** Running apps whose printer is offline or not checked yet. */
  printer_issues: number;
  last_seen: string | null;
};

export type OpsPrinterLine = { text: string; tone: "ok" | "warn" | "off" };

/** One line for a superadmin shop card: how the shop's print apps are doing. */
export function opsPrinterLine(
  summary: OpsPrintAgentsSummary | undefined,
  printersModuleOn: boolean,
): OpsPrinterLine {
  if (!summary || summary.total === 0) {
    return { text: "No print app connected yet", tone: "off" };
  }
  const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const parts: string[] = [];
  let tone: OpsPrinterLine["tone"] = "ok";
  if (summary.online === 0) {
    parts.push(`${plural(summary.total, "print app")}, none running`);
    tone = "warn";
  } else {
    parts.push(`${summary.online} running`);
    if (summary.printer_issues > 0) {
      parts.push(`${summary.printer_issues} can’t reach the printer`);
      tone = "warn";
    }
    const offline = summary.total - summary.online;
    if (offline > 0) parts.push(`${offline} offline`);
  }
  if (!printersModuleOn) {
    parts.push("Printers module off");
    tone = "warn";
  }
  return { text: parts.join(" · "), tone };
}

export type OpsCreatedLogin = {
  shop_code: string;
  username?: string;
  email?: string | null;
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
    suppliers: number;
    staff: number;
  };
};

/** Superadmin full demo (ops-admin.md § Full demo): what one Load demo added. */
export type OpsDemoSummary = {
  bills: number;
  orders: number;
  credit_notes: number;
  cash_days: number;
  stock_moves: number;
  purchase_orders: number;
  reservations: number;
  clock_ins: number;
  audit_rows: number;
};

export type OpsDemo = {
  id: string;
  loaded_at: string;
  loaded_by: string;
  days: number;
  summary: OpsDemoSummary;
};

/** ``GET /ops/tenants/<id>/demo/``: the loaded demo, or why activity can't load now. */
export type OpsDemoStatus = {
  demo: OpsDemo | null;
  blocked: "shop_not_trial" | "demo_loaded" | null;
};

/** ``POST /ops/tenants/<id>/demo/`` */
export type OpsDemoLoaded = {
  tenant: OpsShop;
  seed: NonNullable<OpsCreated["seed"]>;
  demo: OpsDemo | null;
  skipped: string | null;
  skipped_message: string;
};

/** ``POST /ops/tenants/<id>/demo/clear/`` */
export type OpsDemoCleared = {
  tenant: OpsShop;
  activity: { summary: OpsDemoSummary; numbers_rewound: number; tables_freed: number };
  cleared: NonNullable<OpsCreated["cleared"]>;
};

/** "2,140 bills, 90 days" — the short line under the shop's actions. */
export function demoSummaryText(summary: OpsDemoSummary, days?: number): string {
  const n = (v: number) => v.toLocaleString("en-IN");
  const parts = [
    `${n(summary.bills)} bills`,
    `${n(summary.cash_days)} cash days`,
    `${n(summary.stock_moves)} stock moves`,
    `${n(summary.purchase_orders)} purchase orders`,
    `${n(summary.reservations)} reservations`,
    `${n(summary.clock_ins)} clock-ins`,
  ];
  return days ? `${parts.join(", ")} over ${days} days` : parts.join(", ");
}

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

export const ENQUIRY_STATUS_META: Record<
  OpsEnquiry["status"],
  { label: string; tone: string }
> = {
  new: { label: "New", tone: "active" },
  contacted: { label: "Contacted", tone: "occupied" },
  converted: { label: "Converted", tone: "active" },
  closed: { label: "Closed", tone: "off" },
};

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

/** Client handoff block — easy copy/paste + WhatsApp. */
export type ShopShareCreds = {
  shopName?: string;
  shopCode: string;
  username: string;
  password?: string | null;
  email?: string | null;
} & Partial<ShopHost>;

export function shopLoginUrl(slug: string, extras?: Partial<ShopHost>): string {
  const host = shopHost(slug, extras);
  return `${host.url}/admin/login`;
}

export function formatShopShareMessage(creds: ShopShareCreds): string {
  const host = shopHost(creds.shopCode, creds);
  const loginUrl = shopLoginUrl(creds.shopCode, creds);
  const lines = [
    creds.shopName
      ? `Your MeelMate shop "${creds.shopName}" is ready.`
      : "Your MeelMate shop is ready.",
    "",
    `Link: ${loginUrl}`,
    `Shop code: ${host.subdomain}`,
    `Username: ${creds.username}`,
  ];
  if (creds.password) {
    lines.push(`Password: ${creds.password}`);
  }
  if (creds.email) {
    lines.push(`Email: ${creds.email}`);
  }
  lines.push("");
  if (creds.password) {
    lines.push(
      "Open the link and sign in with the username and password above.",
    );
  } else {
    lines.push(
      "Password not included yet — generate/reset owner password in Superadmin, then copy again.",
    );
  }
  return lines.join("\n");
}

export function whatsappShareUrl(text: string, phone?: string): string {
  const digits = (phone || "").replace(/\D/g, "");
  const base = digits ? `https://wa.me/${digits}` : "https://wa.me/";
  return `${base}?text=${encodeURIComponent(text)}`;
}

export async function copyText(value: string): Promise<boolean> {
  if (typeof navigator === "undefined" || !navigator.clipboard?.writeText) {
    return false;
  }
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    return false;
  }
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
  /** One-time cross-subdomain code (null when no `handoff_binding` was sent). */
  handoff_code: string | null;
  user: {
    id: string;
    username?: string;
    email: string;
    role: string;
  };
  as_role: string;
  as_username: string;
} & Partial<ShopHost>;
