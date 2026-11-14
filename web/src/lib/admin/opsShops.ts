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
  /** Trial shops only (null once active, ops-admin.md § Yearly plan). */
  days_left: number | null;
  trial_days?: number | null;
  trial_ends_at: string | null;
  /** Yearly plan: shop-local day it was first made active ("YYYY-MM-DD"). */
  active_since?: string | null;
  /** Day the next yearly payment is due ("YYYY-MM-DD"); a reminder, the shop is not locked. */
  paid_until?: string | null;
  /** Days from the shop's today to `paid_until`; negative = overdue. */
  payment_due_in_days?: number | null;
  timezone?: string;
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
  /** Printing is going wrong (print-jobs.md § Print app log + printer trouble); null = fine. */
  trouble?: OpsPrinterTrouble | null;
  /**
   * Setup steps still to do over all the shop's printers (§ Printer setup checklist). NOT in the
   * contract yet: shown only if the server adds it; else the chip is on the Printers tab only.
   */
  setup_todo?: number | null;
};

export type OpsPrinterTrouble = {
  /** app_silent: print app offline · printer_failing: app up, printer errors · app_restarted: froze / crashed in 24 h. */
  kind: "app_silent" | "printer_failing" | "app_restarted";
  /** Shop's failed print jobs in the last 30 min (drawer kicks left out). */
  failed_30m: number;
  /** Newest failure's error message (≤ 200 chars). */
  last_error: string;
  /** Oldest of those failures. */
  since: string | null;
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

/** Payments due within this many days show on Overview and turn the card line amber. */
export const PAYMENT_SOON_DAYS = 30;

/** "30 Oct 2027" from "2027-10-30" (no weekday, never shifts with the device timezone). */
export function formatPlanDate(ymd: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(ymd || "");
  if (!m) return ymd || "";
  return new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))).toLocaleDateString(
    "en-IN",
    { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" },
  );
}

/** Same day next year, 29 Feb → 28 Feb (the server's `add_one_year`). */
export function addOneYearYmd(ymd: string): string {
  const [y, m, d] = ymd.slice(0, 10).split("-").map(Number);
  const day = m === 2 && d === 29 ? 28 : d;
  return `${y + 1}-${String(m).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

export type OpsTermLine = { text: string; tone: "ok" | "warn" | "off" };

/**
 * One line for a superadmin shop card: trial days left on a trial shop, the next yearly
 * payment on a paid one (ops-admin.md § Yearly plan).
 */
export function opsTermLine(shop: OpsShop): OpsTermLine {
  if (shop.status === "trial") {
    if (shop.days_left == null) return { text: "No trial end", tone: "ok" };
    return {
      text: shop.days_left === 0 ? "Trial ended" : `${shop.days_left}d trial left`,
      tone: shop.days_left <= 3 ? "warn" : "ok",
    };
  }
  const due = shop.payment_due_in_days;
  if (shop.paid_until && due != null) {
    const day = formatPlanDate(shop.paid_until);
    if (due < 0) return { text: `Payment overdue ${-due}d · was due ${day}`, tone: "off" };
    if (due === 0) return { text: `Payment due today · ${day}`, tone: "warn" };
    if (due <= PAYMENT_SOON_DAYS) return { text: `Payment due in ${due}d · ${day}`, tone: "warn" };
    return { text: `Next payment ${day}`, tone: "ok" };
  }
  if (shop.status === "active") return { text: "Set next payment date", tone: "warn" };
  if (shop.status === "expired") {
    // A shop set to expired by hand can still hold a trial date in the future.
    const ended = shop.trial_ends_at && Date.parse(shop.trial_ends_at) <= Date.now();
    return {
      text: ended ? `Trial ended ${formatPlanDate(shop.trial_ends_at)}` : "Trial ended",
      tone: "off",
    };
  }
  return { text: "No paid year", tone: "off" };
}

/** Shops whose yearly payment is due within PAYMENT_SOON_DAYS, or overdue. */
export function paymentDueSoon(shop: OpsShop): boolean {
  return (
    !!shop.paid_until &&
    shop.payment_due_in_days != null &&
    shop.payment_due_in_days <= PAYMENT_SOON_DAYS &&
    shop.status !== "trial"
  );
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
