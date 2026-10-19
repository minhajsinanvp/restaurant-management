export type ModuleKey =
  | "billing.pos"
  | "orders.kds"
  | "tables.floor"
  | "inventory.stock"
  | "hardware.print"
  | "tenant.branches"
  | "hr.biometric"
  // Admin page modules (plan-modules.md § Admin page modules, 2026-10-19)
  | "tables.reservations"
  | "staff.shifts"
  | "billing.bills"
  | "billing.day_close"
  | "reports.audit"
  | "settings.shop_profile"
  | "settings.tax";

export type ShopPreset = "small" | "counter" | "big" | "custom";

/** `app` = surfaces, hardware, server behaviour; `page` = one shop Admin page. */
export type ModuleGroup = "app" | "page";

export type ModuleDef = {
  key: ModuleKey;
  label: string;
  dependsOn: ModuleKey[];
  requiredInSmall: boolean;
  group: ModuleGroup;
};

export const DEFAULT_TRIAL_DAYS = 14;

// Mirrors backend/apps/core/plan_modules.py MODULES.
export const MODULE_CATALOG: ModuleDef[] = [
  { key: "billing.pos", label: "Billing / POS", dependsOn: [], requiredInSmall: true, group: "app" },
  // Kitchen screen only — KOT tickets and their print jobs are part of billing.pos.
  { key: "orders.kds", label: "Kitchen screen (KDS)", dependsOn: ["billing.pos"], requiredInSmall: false, group: "app" },
  { key: "tables.floor", label: "Tables / floor", dependsOn: ["billing.pos"], requiredInSmall: false, group: "app" },
  { key: "inventory.stock", label: "Stock / inventory", dependsOn: [], requiredInSmall: false, group: "app" },
  { key: "hardware.print", label: "Printers (KOT & bill)", dependsOn: ["billing.pos"], requiredInSmall: false, group: "app" },
  { key: "tenant.branches", label: "Multi-branch", dependsOn: [], requiredInSmall: false, group: "app" },
  { key: "hr.biometric", label: "Biometric HR", dependsOn: [], requiredInSmall: false, group: "app" },
  { key: "tables.reservations", label: "Reservations", dependsOn: ["tables.floor"], requiredInSmall: false, group: "page" },
  { key: "staff.shifts", label: "Staff shifts", dependsOn: [], requiredInSmall: false, group: "page" },
  { key: "billing.bills", label: "Bills & refunds", dependsOn: ["billing.pos"], requiredInSmall: false, group: "page" },
  { key: "billing.day_close", label: "Day close (X/Z, cash count)", dependsOn: ["billing.pos"], requiredInSmall: false, group: "page" },
  { key: "reports.audit", label: "Audit log", dependsOn: [], requiredInSmall: false, group: "page" },
  {
    key: "settings.shop_profile",
    label: "Shop profile (GSTIN, bill header, bill settings)",
    dependsOn: [],
    requiredInSmall: false,
    group: "page",
  },
  { key: "settings.tax", label: "Tax rates", dependsOn: [], requiredInSmall: false, group: "page" },
];

const ALL_MODULE_KEYS: ModuleKey[] = MODULE_CATALOG.map((m) => m.key);

export const PRESETS: Record<Exclude<ShopPreset, "custom">, ModuleKey[]> = {
  // Dashboard, menu, staff and reports are always on (plan-modules.md § Presets).
  small: ["billing.pos", "orders.kds", "tables.floor", "hardware.print"],
  // Takeaway counter: billing + printers, and the admin pages counter shops always had.
  counter: [
    "billing.pos",
    "hardware.print",
    "staff.shifts",
    "billing.bills",
    "billing.day_close",
    "reports.audit",
    "settings.shop_profile",
    "settings.tax",
  ],
  big: [...ALL_MODULE_KEYS],
};

const DEPENDENTS = Object.fromEntries(
  ALL_MODULE_KEYS.map((key) => [
    key,
    MODULE_CATALOG.filter((m) => m.dependsOn.includes(key)).map((m) => m.key),
  ]),
) as Record<ModuleKey, ModuleKey[]>;

export function resolveFeatures(enabled: Iterable<string>): Set<ModuleKey> {
  const selected = new Set<ModuleKey>();
  for (const key of enabled) {
    if (MODULE_CATALOG.some((m) => m.key === key)) selected.add(key as ModuleKey);
  }
  let changed = true;
  while (changed) {
    changed = false;
    for (const key of [...selected]) {
      const mod = MODULE_CATALOG.find((m) => m.key === key);
      for (const parent of mod?.dependsOn ?? []) {
        if (!selected.has(parent)) {
          selected.add(parent);
          changed = true;
        }
      }
    }
  }
  changed = true;
  while (changed) {
    changed = false;
    for (const parent of Object.keys(DEPENDENTS) as ModuleKey[]) {
      if (selected.has(parent)) continue;
      for (const child of DEPENDENTS[parent]) {
        if (selected.has(child)) {
          selected.delete(child);
          changed = true;
        }
      }
    }
  }
  return selected;
}

export function applyToggle(
  current: Iterable<string>,
  key: ModuleKey,
  enabled: boolean,
): Set<ModuleKey> {
  const selected = resolveFeatures(current);
  if (enabled) {
    selected.add(key);
    return resolveFeatures(selected);
  }
  selected.delete(key);
  const stack = [...DEPENDENTS[key]];
  while (stack.length) {
    const child = stack.pop()!;
    if (selected.has(child)) {
      selected.delete(child);
      stack.push(...DEPENDENTS[child]);
    }
  }
  return selected;
}

export function inferPreset(enabled: Iterable<string>): ShopPreset {
  const keys = [...resolveFeatures(enabled)].sort().join(",");
  for (const [code, modules] of Object.entries(PRESETS)) {
    if (keys === [...modules].sort().join(",")) return code as ShopPreset;
  }
  return "custom";
}

export function presetLabel(preset: string | undefined): string {
  if (preset === "small") return "Small shop";
  if (preset === "counter") return "Counter shop";
  if (preset === "big") return "Big shop";
  if (preset === "custom") return "Custom";
  return preset || "—";
}
