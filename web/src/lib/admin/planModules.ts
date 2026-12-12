/**
 * Plan modules (docs/v2/types/plan-modules.md).
 *
 * The catalog, areas and presets come from the server (`GET /ops/modules/`, loaded by
 * `useModuleCatalog`); this file keeps no copy of them. The pure helpers below run the
 * same cascade as `backend/apps/core/plan_modules.py` on the fetched catalog so the
 * superadmin switches move instantly; the server preview stays the authority for
 * blockers, notes and kept-data counts.
 */

/** Every switch key the web gates on (shop side: nav, POS tabs, app login gates). */
export type ModuleKey =
  | "catalog.menu"
  | "billing.pos"
  | "billing.bills"
  | "reports.sales"
  | "core.staff"
  | "settings.shop_profile"
  | "settings.tax"
  | "tables.floor"
  | "tables.reservations"
  | "orders.kds"
  | "hardware.print"
  | "billing.day_close"
  | "inventory.stock"
  | "inventory.purchasing"
  | "inventory.waste"
  | "inventory.transfers"
  | "staff.shifts"
  | "hr.biometric"
  | "tenant.branches"
  | "reports.audit"
  | "expenses.book"
  | "hr.payroll"
  | "inventory.production";

/** Fallback when the catalog has not loaded yet (the contract default). */
export const DEFAULT_TRIAL_DAYS = 14;

export type CatalogModule = {
  key: string;
  label: string;
  area: string;
  /** Part of the basic shop (the Basic preset); turning it off needs a red confirm. */
  core: boolean;
  depends_on: string[];
  /** Screens that disappear for the shop while this switch is off. */
  affects: string[];
  note: string;
};

export type ModuleArea = { key: string; label: string };

export type ModuleCatalog = {
  catalog: CatalogModule[];
  areas: ModuleArea[];
  /** Preset code → keys, in the server's order (Basic, Counter shop, Restaurant, Everything). */
  presets: Record<string, string[]>;
  preset_labels: Record<string, string>;
  default_preset: string;
  default_trial_days: number;
};

export type ModuleDescribe = {
  preset: string;
  base: string | null;
  extras: string[];
  /** Switches off from Everything when the label reads "Everything except X". */
  missing?: string[];
  label: string;
};

const EVERYTHING_PRESET = "everything";
/** At most this many switches off from Everything reads "Everything except X". */
const EVERYTHING_EXCEPT_MAX = 2;
/** Equal-size presets that both fit: Restaurant names the shop better than Counter. */
const TIE_PREFERENCE = ["restaurant", "counter"];

export type ModuleBlocker = { key: string; code: string; message: string; count?: number };
export type ModuleNote = { key: string; message: string };
export type ModuleCount = { key: string; label: string; count: number };
export type ModuleScreens = { key: string; label: string; affects: string[] };

/** `POST /ops/tenants/<id>/features/preview/` — nothing is saved. */
export type ModulePreview = {
  before: string[];
  after: string[];
  turn_on: string[];
  turn_off: string[];
  core_off: string[];
  describe: ModuleDescribe | null;
  screens_off: ModuleScreens[];
  screens_on: ModuleScreens[];
  blockers: ModuleBlocker[];
  notes: ModuleNote[];
  counts: ModuleCount[];
  can_save: boolean;
  needs_core_confirm: boolean;
};

export type ModuleDiff = { turnOn: string[]; turnOff: string[]; coreOff: string[] };

// ---------------------------------------------------------------------------
// Parsing (defensive: the UI must not crash on a missing field)
// ---------------------------------------------------------------------------

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function strings(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
}

function str(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : fallback;
}

export function normalizeCatalog(raw: unknown): ModuleCatalog {
  const data = isRecord(raw) ? raw : {};
  const catalog: CatalogModule[] = (Array.isArray(data.catalog) ? data.catalog : [])
    .filter(isRecord)
    .filter((m) => typeof m.key === "string" && m.key)
    .map((m) => ({
      key: m.key as string,
      label: str(m.label, m.key as string),
      area: str(m.area),
      core: m.core === true,
      depends_on: strings(m.depends_on),
      affects: strings(m.affects),
      note: str(m.note),
    }));
  const areas: ModuleArea[] = (Array.isArray(data.areas) ? data.areas : [])
    .filter(isRecord)
    .filter((a) => typeof a.key === "string")
    .map((a) => ({ key: a.key as string, label: str(a.label, a.key as string) }));
  const presets: Record<string, string[]> = {};
  if (isRecord(data.presets)) {
    for (const [code, keys] of Object.entries(data.presets)) presets[code] = strings(keys);
  }
  const presetLabels: Record<string, string> = {};
  if (isRecord(data.preset_labels)) {
    for (const [code, label] of Object.entries(data.preset_labels)) {
      if (typeof label === "string") presetLabels[code] = label;
    }
  }
  const trial = Number(data.default_trial_days);
  return {
    catalog,
    areas,
    presets,
    preset_labels: presetLabels,
    default_preset: str(data.default_preset, Object.keys(presets)[0] ?? ""),
    default_trial_days: Number.isFinite(trial) && trial > 0 ? trial : DEFAULT_TRIAL_DAYS,
  };
}

function normalizeDescribe(raw: unknown): ModuleDescribe | null {
  if (!isRecord(raw) || typeof raw.label !== "string") return null;
  return {
    preset: str(raw.preset, "custom"),
    base: typeof raw.base === "string" ? raw.base : null,
    extras: strings(raw.extras),
    label: raw.label,
  };
}

export function normalizeBlockers(raw: unknown): ModuleBlocker[] {
  return (Array.isArray(raw) ? raw : []).filter(isRecord).map((b) => ({
    key: str(b.key),
    code: str(b.code),
    message: str(b.message, "Stop this first."),
    ...(typeof b.count === "number" ? { count: b.count } : {}),
  }));
}

function normalizeScreens(raw: unknown): ModuleScreens[] {
  return (Array.isArray(raw) ? raw : []).filter(isRecord).map((s) => ({
    key: str(s.key),
    label: str(s.label, str(s.key)),
    affects: strings(s.affects),
  }));
}

export function normalizePreview(raw: unknown): ModulePreview {
  const data = isRecord(raw) ? raw : {};
  const blockers = normalizeBlockers(data.blockers);
  const coreOff = strings(data.core_off);
  return {
    before: strings(data.before),
    after: strings(data.after),
    turn_on: strings(data.turn_on),
    turn_off: strings(data.turn_off),
    core_off: coreOff,
    describe: normalizeDescribe(data.describe),
    screens_off: normalizeScreens(data.screens_off),
    screens_on: normalizeScreens(data.screens_on),
    blockers,
    notes: (Array.isArray(data.notes) ? data.notes : [])
      .filter(isRecord)
      .map((n) => ({ key: str(n.key), message: str(n.message) }))
      .filter((n) => n.message),
    counts: (Array.isArray(data.counts) ? data.counts : [])
      .filter(isRecord)
      .map((c) => ({ key: str(c.key), label: str(c.label), count: Number(c.count) || 0 }))
      .filter((c) => c.count > 0),
    can_save: typeof data.can_save === "boolean" ? data.can_save : blockers.length === 0,
    needs_core_confirm:
      typeof data.needs_core_confirm === "boolean" ? data.needs_core_confirm : coreOff.length > 0,
  };
}

/** `describe` on a shop row, if the server sent one. */
export function shopDescribe(raw: unknown): ModuleDescribe | null {
  return normalizeDescribe(raw);
}

// ---------------------------------------------------------------------------
// Cascade (mirrors resolve_features / apply_toggle in plan_modules.py)
// ---------------------------------------------------------------------------

function byKey(catalog: CatalogModule[]): Map<string, CatalogModule> {
  return new Map(catalog.map((m) => [m.key, m]));
}

/** Parent key → keys that need it (a key with two parents is listed under both). */
export function dependentsMap(catalog: CatalogModule[]): Map<string, string[]> {
  const out = new Map<string, string[]>(catalog.map((m) => [m.key, []]));
  for (const m of catalog) {
    for (const parent of m.depends_on) {
      out.set(parent, [...(out.get(parent) ?? []), m.key]);
    }
  }
  return out;
}

/** Normalise a set: unknown keys out, every needed parent in, orphans out. */
export function resolveFeatures(catalog: CatalogModule[], enabled: Iterable<string>): Set<string> {
  const index = byKey(catalog);
  const selected = new Set([...enabled].filter((k) => index.has(k)));
  let changed = true;
  while (changed) {
    changed = false;
    for (const key of [...selected]) {
      for (const parent of index.get(key)?.depends_on ?? []) {
        if (index.has(parent) && !selected.has(parent)) {
          selected.add(parent);
          changed = true;
        }
      }
    }
  }
  // A key needing a parent the catalog does not know can never be satisfied.
  changed = true;
  while (changed) {
    changed = false;
    for (const key of [...selected]) {
      const parents = index.get(key)?.depends_on ?? [];
      if (parents.some((p) => !selected.has(p))) {
        selected.delete(key);
        changed = true;
      }
    }
  }
  return selected;
}

/**
 * One click. On → the key and everything it needs (recursively). Off → the key and every
 * key that needs it (recursively; a key with two parents goes off when either goes off).
 */
export function applyToggle(
  catalog: CatalogModule[],
  current: Iterable<string>,
  key: string,
  enabled: boolean,
): Set<string> {
  const index = byKey(catalog);
  const selected = new Set([...current].filter((k) => index.has(k)));
  if (!index.has(key)) return selected;
  if (enabled) {
    const stack = [key];
    while (stack.length) {
      const next = stack.pop() as string;
      if (selected.has(next) && next !== key) continue;
      selected.add(next);
      stack.push(...(index.get(next)?.depends_on ?? []).filter((p) => index.has(p)));
    }
    return selected;
  }
  const deps = dependentsMap(catalog);
  selected.delete(key);
  const stack = [...(deps.get(key) ?? [])];
  while (stack.length) {
    const child = stack.pop() as string;
    if (selected.has(child)) {
      selected.delete(child);
      stack.push(...(deps.get(child) ?? []));
    }
  }
  return selected;
}

/** What changes from `before` to `after`, in catalog order. */
export function diffModules(
  catalog: CatalogModule[],
  before: Iterable<string>,
  after: Iterable<string>,
): ModuleDiff {
  const was = new Set(before);
  const now = new Set(after);
  const turnOn = catalog.filter((m) => now.has(m.key) && !was.has(m.key));
  const turnOff = catalog.filter((m) => was.has(m.key) && !now.has(m.key));
  return {
    turnOn: turnOn.map((m) => m.key),
    turnOff: turnOff.map((m) => m.key),
    coreOff: turnOff.filter((m) => m.core).map((m) => m.key),
  };
}

export function sameModules(a: Iterable<string>, b: Iterable<string>): boolean {
  const left = new Set(a);
  const right = new Set(b);
  return left.size === right.size && [...left].every((k) => right.has(k));
}

// ---------------------------------------------------------------------------
// Presets and labels
// ---------------------------------------------------------------------------

/** Used only when neither the catalog nor a row's `describe` is at hand. */
const FALLBACK_PRESET_LABELS: Record<string, string> = {
  basic: "Basic",
  counter: "Counter shop",
  restaurant: "Restaurant",
  everything: "Everything",
  custom: "Custom",
  // Old codes (still accepted on input): small → restaurant, big → everything.
  small: "Restaurant",
  big: "Everything",
};

export function presetLabel(code: string | null | undefined, cat?: ModuleCatalog | null): string {
  if (!code) return "—";
  return cat?.preset_labels[code] ?? FALLBACK_PRESET_LABELS[code] ?? code;
}

/**
 * `describe_preset(enabled)`: exact preset, else the largest preset fully inside the set
 * (ties: the earlier preset) plus extras, else Custom.
 */
export function describePreset(cat: ModuleCatalog, enabled: Iterable<string>): ModuleDescribe {
  const index = byKey(cat.catalog);
  const set = new Set([...enabled].filter((k) => index.has(k)));
  const codes = Object.keys(cat.presets);
  for (const code of codes) {
    if (sameModules(cat.presets[code], set)) {
      return { preset: code, base: code, extras: [], label: presetLabel(code, cat) };
    }
  }
  const everything = cat.presets[EVERYTHING_PRESET];
  if (everything) {
    const missing = cat.catalog
      .filter((m) => everything.includes(m.key) && !set.has(m.key))
      .map((m) => m.key);
    if (missing.length <= EVERYTHING_EXCEPT_MAX) {
      return {
        preset: "custom",
        base: EVERYTHING_PRESET,
        extras: [],
        missing,
        label: `${presetLabel(EVERYTHING_PRESET, cat)} except ${joinNames(moduleNames(cat.catalog, missing))}`,
      };
    }
  }
  const tieRank = (code: string) => {
    const i = TIE_PREFERENCE.indexOf(code);
    return i === -1 ? 0 : TIE_PREFERENCE.length - i;
  };
  let base: string | null = null;
  for (const code of codes) {
    const keys = cat.presets[code];
    if (!keys.every((k) => set.has(k))) continue;
    if (
      base === null ||
      keys.length > cat.presets[base].length ||
      (keys.length === cat.presets[base].length && tieRank(code) > tieRank(base))
    ) {
      base = code;
    }
  }
  if (base === null) {
    return { preset: "custom", base: null, extras: [], missing: [], label: presetLabel("custom", cat) };
  }
  const inBase = new Set(cat.presets[base]);
  const extras = cat.catalog.filter((m) => set.has(m.key) && !inBase.has(m.key)).map((m) => m.key);
  const n = extras.length;
  return {
    preset: "custom",
    base,
    extras,
    missing: [],
    label: `${presetLabel(base, cat)} + ${n} extra${n === 1 ? "" : "s"}`,
  };
}

/** The label a shop card shows: the server's `describe`, else the preset name. */
export function shopModulesLabel(shop: { describe?: unknown; preset?: string }): string {
  return shopDescribe(shop.describe)?.label ?? presetLabel(shop.preset);
}

export function moduleNames(catalog: CatalogModule[], keys: Iterable<string>): string[] {
  const index = byKey(catalog);
  return [...keys].map((k) => index.get(k)?.label ?? k);
}

/** "Menu", "Menu and Staff", "Menu, Staff and Tax (GST)". */
export function joinNames(names: string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** Row hint: "needs POS billing", "needs Stock + Branches"; empty for a top-level switch. */
export function needsText(catalog: CatalogModule[], mod: CatalogModule): string {
  if (!mod.depends_on.length) return "";
  return `needs ${moduleNames(catalog, mod.depends_on).join(" + ")}`;
}

/** Red banner text when core switches would go off; null when none do. */
export function coreWarning(catalog: CatalogModule[], coreOff: string[]): string | null {
  if (!coreOff.length) return null;
  const names = moduleNames(catalog, coreOff);
  return `Not recommended. ${joinNames(names)} ${names.length === 1 ? "is" : "are"} part of the basic shop. The shop's daily billing will be affected.`;
}

/** "14 tables, 230 stock items are kept, only hidden." */
export function keptText(counts: ModuleCount[]): string | null {
  const rows = counts.filter((c) => c.count > 0);
  if (!rows.length) return null;
  const one = rows.length === 1 && rows[0].count === 1;
  return `${rows.map((c) => `${c.count} ${c.label}`).join(", ")} ${one ? "is" : "are"} kept, only hidden.`;
}

/** Catalog areas in order, plus an "Other" card for any key whose area is unknown. */
export function areaGroups(cat: ModuleCatalog): { area: ModuleArea; modules: CatalogModule[] }[] {
  const known = new Set(cat.areas.map((a) => a.key));
  const groups = cat.areas.map((area) => ({
    area,
    modules: cat.catalog.filter((m) => m.area === area.key),
  }));
  const rest = cat.catalog.filter((m) => !known.has(m.area));
  if (rest.length) groups.push({ area: { key: "_other", label: "Other" }, modules: rest });
  return groups.filter((g) => g.modules.length > 0);
}

// ---------------------------------------------------------------------------
// Impact (popup and save summary)
// ---------------------------------------------------------------------------

export type ModuleImpact = ModuleDiff & {
  screensOff: ModuleScreens[];
  screensOn: ModuleScreens[];
  blockers: ModuleBlocker[];
  notes: ModuleNote[];
  counts: ModuleCount[];
};

/** Off-notes that only make sense while another switch stays on (same rule as the server). */
const NOTE_NEEDS: Record<string, string> = { "orders.kds": "hardware.print" };

/**
 * What a change does. The diff and screens come from the catalog (instant); blockers,
 * notes and counts from the server preview when there is one, kept to the keys this
 * change touches (the preview compares with the saved set, which may differ from the
 * draft). With `serverDiff` the preview's own lists win (save summary).
 * Without a preview (new shop), notes are the catalog notes of keys turning off.
 */
export function buildImpact(
  cat: ModuleCatalog,
  before: Iterable<string>,
  after: Iterable<string>,
  preview: ModulePreview | null = null,
  opts: { serverDiff?: boolean } = {},
): ModuleImpact {
  const afterKeys = [...after];
  const local = diffModules(cat.catalog, before, afterKeys);
  const diff: ModuleDiff =
    opts.serverDiff && preview
      ? {
          turnOn: preview.turn_on,
          turnOff: preview.turn_off,
          coreOff: [...new Set([...preview.core_off, ...local.coreOff.filter((k) => preview.turn_off.includes(k))])],
        }
      : local;
  const index = byKey(cat.catalog);
  const screens = (keys: string[]) =>
    keys
      .map((k) => index.get(k))
      .filter((m): m is CatalogModule => !!m && m.affects.length > 0)
      .map((m) => ({ key: m.key, label: m.label, affects: m.affects }));
  const touched = new Set([...diff.turnOn, ...diff.turnOff]);
  const offKeys = new Set(diff.turnOff);
  const finalSet = new Set(afterKeys);
  return {
    ...diff,
    screensOff: screens(diff.turnOff),
    screensOn: screens(diff.turnOn),
    blockers: preview ? preview.blockers.filter((b) => !b.key || touched.has(b.key)) : [],
    notes: preview
      ? preview.notes.filter((n) => !n.key || touched.has(n.key))
      : diff.turnOff
          .map((k) => index.get(k))
          .filter((m): m is CatalogModule => !!m && !!m.note)
          .filter((m) => !NOTE_NEEDS[m.key] || finalSet.has(NOTE_NEEDS[m.key]))
          .map((m) => ({ key: m.key, message: m.note })),
    counts: preview ? preview.counts.filter((c) => offKeys.has(c.key)) : [],
  };
}

/** `details.blockers` of a 409 `module_blocked`; empty for any other error. */
export function blockersFromError(err: unknown): ModuleBlocker[] {
  if (!isRecord(err) || err.code !== "module_blocked") return [];
  const details = isRecord(err.details) ? err.details : {};
  return normalizeBlockers(details.blockers);
}

/** `details.core_off` of a 400 `core_confirm_required`; empty for any other error. */
export function coreOffFromError(err: unknown): string[] {
  if (!isRecord(err) || err.code !== "core_confirm_required") return [];
  const details = isRecord(err.details) ? err.details : {};
  return strings(details.core_off);
}
