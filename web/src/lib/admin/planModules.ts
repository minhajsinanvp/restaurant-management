export type ModuleKey =
  | "billing.pos"
  | "orders.kds"
  | "tables.floor"
  | "inventory.stock"
  | "hardware.print"
  | "tenant.branches"
  | "hr.biometric";

export type ShopPreset = "small" | "counter" | "big" | "custom";

export type ModuleDef = {
  key: ModuleKey;
  label: string;
  dependsOn: ModuleKey[];
  requiredInSmall: boolean;
};

export const DEFAULT_TRIAL_DAYS = 14;

export const MODULE_CATALOG: ModuleDef[] = [
  { key: "billing.pos", label: "Billing / POS", dependsOn: [], requiredInSmall: true },
  // Kitchen screen only — KOT tickets and their print jobs are part of billing.pos.
  { key: "orders.kds", label: "Kitchen screen (KDS)", dependsOn: ["billing.pos"], requiredInSmall: false },
  { key: "tables.floor", label: "Tables / floor", dependsOn: ["billing.pos"], requiredInSmall: false },
  { key: "inventory.stock", label: "Stock / inventory", dependsOn: [], requiredInSmall: false },
  { key: "hardware.print", label: "Printers (KOT & bill)", dependsOn: ["billing.pos"], requiredInSmall: false },
  { key: "tenant.branches", label: "Multi-branch", dependsOn: [], requiredInSmall: false },
  { key: "hr.biometric", label: "Biometric HR", dependsOn: [], requiredInSmall: false },
];

export const PRESETS: Record<Exclude<ShopPreset, "custom">, ModuleKey[]> = {
  small: ["billing.pos", "orders.kds"],
  counter: ["billing.pos", "hardware.print"],
  big: [
    "billing.pos",
    "orders.kds",
    "tables.floor",
    "inventory.stock",
    "tenant.branches",
    "hardware.print",
    "hr.biometric",
  ],
};

const DEPENDENTS: Record<ModuleKey, ModuleKey[]> = {
  "billing.pos": ["orders.kds", "tables.floor", "hardware.print"],
  "orders.kds": [],
  "tables.floor": [],
  "inventory.stock": [],
  "hardware.print": [],
  "tenant.branches": [],
  "hr.biometric": [],
};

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
