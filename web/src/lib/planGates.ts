import type { ModuleKey } from "@/lib/admin/planModules";

/** App entry modules — whole POS / KDS surfaces. */
export const APP_MODULE = {
  pos: "billing.pos",
  kds: "orders.kds",
} as const satisfies Record<string, ModuleKey>;

/** Admin routes that require a PlanFeature. Ungated routes stay visible. */
export const ADMIN_ROUTE_FEATURES: Record<string, ModuleKey> = {
  "/admin/tables": "tables.floor",
  "/admin/reservations": "tables.reservations",
  "/admin/inventory": "inventory.stock",
  "/admin/receive": "inventory.stock",
  "/admin/suppliers": "inventory.stock",
  "/admin/purchase-orders": "inventory.stock",
  "/admin/waste": "inventory.stock",
  "/admin/transfer": "inventory.stock",
  "/admin/branches": "tenant.branches",
  "/admin/printer": "hardware.print",
  // Admin page modules (plan-modules.md § Admin page modules)
  "/admin/shifts": "staff.shifts",
  "/admin/attendance": "hr.biometric",
  "/admin/bills": "billing.bills",
  "/admin/day-close": "billing.day_close",
  "/admin/audit": "reports.audit",
  "/admin/shop-profile": "settings.shop_profile",
  "/admin/tax": "settings.tax",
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
};

export function moduleLabel(key: ModuleKey): string {
  return MODULE_LABELS[key] ?? key;
}

export function featureForAdminPath(pathname: string): ModuleKey | null {
  const entries = Object.entries(ADMIN_ROUTE_FEATURES).sort(
    (a, b) => b[0].length - a[0].length,
  );
  for (const [prefix, key] of entries) {
    if (pathname === prefix || pathname.startsWith(`${prefix}/`)) {
      return key;
    }
  }
  return null;
}

export function filterAdminNavGroups<
  T extends { links: { href: string }[] },
>(groups: T[], features: Iterable<string>): T[] {
  return groups
    .map((group) => ({
      ...group,
      links: group.links.filter((link) => {
        const required = featureForAdminPath(link.href);
        return !required || hasPlanFeature(features, required);
      }),
    }))
    .filter((group) => group.links.length > 0);
}
