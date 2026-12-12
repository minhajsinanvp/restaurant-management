import type { ModuleKey } from "@/lib/admin/planModules";

/** App entry modules — whole POS / KDS surfaces. */
export const APP_MODULE = {
  pos: "billing.pos",
  kds: "orders.kds",
} as const satisfies Record<string, ModuleKey>;

/**
 * Admin routes and the switch each one follows (plan-modules.md § What each switch covers).
 * A route's sub-pages follow it (`/admin/bills/credit-note/*` → Bills and refunds). Routes not
 * listed are always on: Dashboard (`/admin/dashboard`), Setup (`/admin`), Account.
 */
export const ADMIN_ROUTE_FEATURES: Record<string, ModuleKey> = {
  // Core
  "/admin/menu": "catalog.menu",
  "/admin/bills": "billing.bills",
  "/admin/reports": "reports.sales",
  "/admin/staff": "core.staff",
  "/admin/shop-profile": "settings.shop_profile",
  "/admin/tax": "settings.tax",
  // Restaurant
  "/admin/orders": "billing.pos",
  "/admin/open-orders": "billing.pos",
  "/admin/tables": "tables.floor",
  "/admin/reservations": "tables.reservations",
  "/admin/printer": "hardware.print",
  "/admin/day-close": "billing.day_close",
  // Stock
  "/admin/inventory": "inventory.stock",
  "/admin/suppliers": "inventory.purchasing",
  "/admin/purchase-orders": "inventory.purchasing",
  "/admin/receive": "inventory.purchasing",
  "/admin/waste": "inventory.waste",
  "/admin/transfer": "inventory.transfers",
  "/admin/production": "inventory.production",
  // Team
  "/admin/shifts": "staff.shifts",
  "/admin/attendance": "hr.biometric",
  "/admin/payroll": "hr.payroll",
  // Business
  "/admin/branches": "tenant.branches",
  "/admin/audit": "reports.audit",
  "/admin/expenses": "expenses.book",
};

/**
 * Switches a route needs besides its own. The server keeps a shop's set whole (a switch is
 * never on without what it needs), so this only guards pages whose screen also uses another
 * module's data: Transfers moves stock between branches.
 */
const ADMIN_ROUTE_ALSO_NEEDS: Record<string, readonly ModuleKey[]> = {
  "/admin/transfer": ["inventory.stock", "tenant.branches"],
};

export function hasPlanFeature(
  features: Iterable<string> | null | undefined,
  key: ModuleKey,
): boolean {
  if (!features) return false;
  for (const f of features) {
    if (f === key) return true;
  }
  return false;
}

/**
 * Switch names for the shop-side "Not available" screen. Shop logins can't read the ops
 * catalog (`GET /ops/modules/`), so the names live here; keep them equal to the Label
 * column of plan-modules.md § Catalog.
 */
export const MODULE_LABELS: Record<ModuleKey, string> = {
  "catalog.menu": "Menu",
  "billing.pos": "POS billing",
  "billing.bills": "Bills and refunds",
  "reports.sales": "Reports",
  "core.staff": "Staff",
  "settings.shop_profile": "Shop profile",
  "settings.tax": "Tax (GST)",
  "tables.floor": "Tables",
  "tables.reservations": "Reservations",
  "orders.kds": "Kitchen screen",
  "hardware.print": "Printers",
  "billing.day_close": "Day close",
  "inventory.stock": "Stock",
  "inventory.purchasing": "Purchasing",
  "inventory.waste": "Waste",
  "inventory.transfers": "Transfers",
  "staff.shifts": "Shifts",
  "hr.biometric": "Attendance machine",
  "tenant.branches": "Branches",
  "reports.audit": "Audit log",
  "expenses.book": "Expenses",
  "hr.payroll": "Payroll",
  "inventory.production": "Production vs Sales",
};

export function moduleLabel(key: ModuleKey): string {
  return MODULE_LABELS[key] ?? key;
}

/** The longest listed route `pathname` falls under, or null (an always-on page). */
function adminRouteFor(pathname: string): string | null {
  const path = pathname.split(/[?#]/)[0].replace(/\/+$/, "") || "/";
  let best: string | null = null;
  for (const prefix of Object.keys(ADMIN_ROUTE_FEATURES)) {
    if ((path === prefix || path.startsWith(`${prefix}/`)) && (!best || prefix.length > best.length)) {
      best = prefix;
    }
  }
  return best;
}

/** The switch an admin page follows, or null when the page is always on. */
export function featureForAdminPath(pathname: string): ModuleKey | null {
  const route = adminRouteFor(pathname);
  return route ? ADMIN_ROUTE_FEATURES[route] : null;
}

/** Every switch an admin page needs (its own first); empty for an always-on page. */
export function featuresForAdminPath(pathname: string): ModuleKey[] {
  const route = adminRouteFor(pathname);
  if (!route) return [];
  const own = ADMIN_ROUTE_FEATURES[route];
  const also = (ADMIN_ROUTE_ALSO_NEEDS[route] ?? []).filter((k) => k !== own);
  return [own, ...also];
}

/** Every switch in `keys` is on. */
export function hasAllPlanFeatures(
  features: Iterable<string> | null | undefined,
  keys: readonly ModuleKey[],
): boolean {
  if (!features) return keys.length === 0;
  const set = new Set(features);
  return keys.every((k) => set.has(k));
}

export function filterAdminNavGroups<
  T extends { links: { href: string }[] },
>(groups: T[], features: Iterable<string>): T[] {
  const set = new Set(features);
  return groups
    .map((group) => ({
      ...group,
      links: group.links.filter((link) => hasAllPlanFeatures(set, featuresForAdminPath(link.href))),
    }))
    .filter((group) => group.links.length > 0);
}

// ---- POS ----------------------------------------------------------------------------

/** POS top-bar tabs (quick-bill.md § Top bar). Account is always on. */
export type PosTab = "billing" | "floor" | "open" | "bills" | "day";

/** The switch each POS tab follows. Billing and Open orders are the POS app itself. */
export const POS_TAB_FEATURES: Record<PosTab, ModuleKey> = {
  billing: "billing.pos",
  open: "billing.pos",
  floor: "tables.floor",
  bills: "billing.bills",
  day: "billing.day_close",
};

/**
 * Every switch a POS page needs: the POS app (`billing.pos`) for every page but the login,
 * plus the tab's own switch (Floor, Bills and its credit notes, Day).
 */
export function featuresForPosPath(pathname: string): ModuleKey[] {
  const path = pathname.split(/[?#]/)[0].replace(/\/+$/, "") || "/";
  if (path !== "/pos" && !path.startsWith("/pos/")) return [];
  if (path === "/pos/login" || path.startsWith("/pos/login/")) return [];
  const under = (prefix: string) => path === prefix || path.startsWith(`${prefix}/`);
  if (under("/pos/floor")) return [APP_MODULE.pos, POS_TAB_FEATURES.floor];
  if (under("/pos/bills") || under("/pos/credit-note")) return [APP_MODULE.pos, POS_TAB_FEATURES.bills];
  if (under("/pos/day")) return [APP_MODULE.pos, POS_TAB_FEATURES.day];
  // Expenses book (expenses.md): its own page, reached from the name menu and POS › Day.
  if (under("/pos/expenses")) return [APP_MODULE.pos, "expenses.book"];
  return [APP_MODULE.pos];
}
