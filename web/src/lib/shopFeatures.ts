"use client";

/**
 * Which modules are switched on for the signed-in shop (plan-modules.md § UI gating), one cached
 * answer shared by Admin, POS and KDS. Same pattern as the POS frame (posFrame.ts): `GET
 * /tenant/me/` is asked once per sign-in and re-checked after `FEATURES_TTL_MS` (Admin asks the
 * same cache on every page change, with a shorter age), and the last answer is kept on the
 * device per shop, so a reload or an offline POS draws the same menus at once.
 *
 * - **Loading, nothing on the device:** `has()` is false — no flash of switched-off menus.
 * - **A check fails:** the last known set stays (this page load, else the device copy).
 * - **Nothing known at all:** only always-on items show (`has()` false). A whole-page gate
 *   (`page()`) lets the page through then: the server is the real gate and its
 *   403 `feature_disabled` shows `PlanModuleUnavailable`.
 * - **A 403 `feature_disabled`** from any API client (apiCore.ts) drops that module at once and
 *   asks the server again, so an old open tab hides the screen without a reload.
 */
import { useEffect, useMemo, useSyncExternalStore } from "react";

import type { ModuleKey } from "@/lib/admin/planModules";
import { onFeatureDisabled } from "@/lib/apiCore";
import { hasPlanFeature } from "@/lib/planGates";
import { rememberTenantLocale } from "@/lib/tenantLocale";

/** How long an answer is trusted before the next mount asks again (POS / KDS). */
export const FEATURES_TTL_MS = 5 * 60_000;
/** Admin re-checks on every page change, through the cache, once the answer is this old. */
export const ADMIN_FEATURES_TTL_MS = 60_000;
/** A refusal asks the server again at most this often per sign-in. */
const REFUSAL_RECHECK_MS = 10_000;
const STORE_KEY = "meelmate.shop.features";
const MAX_STORED_SHOPS = 5;

/** The part of `GET /tenant/me/` the store reads. */
export type TenantMeFeatures = {
  features?: string[];
  slug?: string;
  timezone?: string;
  currency_code?: string;
  day_end_hour?: number;
};

export type FetchTenantMe = () => Promise<TenantMeFeatures>;

export type FeatureSnapshot = {
  /** Known set (server or device copy); null = nothing known yet. */
  features: readonly string[] | null;
  /** The server answered during this page load (not only the device copy). */
  fresh: boolean;
  /** The last check failed and none has succeeded since. */
  failed: boolean;
  /** When the server last answered (ms since epoch); 0 = not this page load. */
  at: number;
};

/** loading: first check, nothing stored · ready: server answer · stored: device copy · unknown: failed, nothing known. */
export type FeatureStatus = "loading" | "ready" | "stored" | "unknown";

export type PageGate =
  | { state: "checking" }
  | { state: "on" }
  | { state: "off"; feature: ModuleKey };

export type ShopFeatures = {
  status: FeatureStatus;
  features: readonly string[] | null;
  /** Item gate (menu link, tab, button, tile): on only when the known set has it. */
  has: (key: ModuleKey) => boolean;
  /** Whole-page gate for every switch in `keys`. */
  page: (keys: readonly ModuleKey[]) => PageGate;
};

// ---- pure rules ------------------------------------------------------------------------

export function featureStatus(snap: FeatureSnapshot | null): FeatureStatus {
  if (!snap || (snap.features == null && !snap.failed)) return "loading";
  if (snap.features == null) return "unknown";
  return snap.fresh ? "ready" : "stored";
}

/**
 * - Nothing known: "checking" while the first check runs; "on" once it failed (the server
 *   decides; a refusal shows the unavailable screen).
 * - A switch missing: "off" when the server said so (or the check failed and the last known
 *   set lacks it); "checking" while only the device copy lacks it (it may have just been turned on).
 */
export function pageGate(snap: FeatureSnapshot | null, keys: readonly ModuleKey[]): PageGate {
  if (keys.length === 0) return { state: "on" };
  if (!snap || snap.features == null) return snap?.failed ? { state: "on" } : { state: "checking" };
  const missing = keys.find((k) => !hasPlanFeature(snap.features, k));
  if (!missing) return { state: "on" };
  return snap.fresh || snap.failed ? { state: "off", feature: missing } : { state: "checking" };
}

export function shopFeaturesFrom(snap: FeatureSnapshot | null): ShopFeatures {
  const features = snap?.features ?? null;
  return {
    status: featureStatus(snap),
    features,
    has: (key) => hasPlanFeature(features, key),
    page: (keys) => pageGate(snap, keys),
  };
}

// ---- device copy (per shop) --------------------------------------------------------------

type StoredShops = Record<string, { features: string[]; at: number }>;

function readStoredShops(): StoredShops {
  try {
    const raw = window.localStorage.getItem(STORE_KEY);
    if (!raw) return {};
    const v = JSON.parse(raw) as unknown;
    return v && typeof v === "object" ? (v as StoredShops) : {};
  } catch {
    return {};
  }
}

export function readStoredFeatures(slug: string): string[] | null {
  const row = readStoredShops()[slug];
  return row && Array.isArray(row.features) ? row.features.filter((f) => typeof f === "string") : null;
}

function writeStoredFeatures(slug: string, features: readonly string[]) {
  if (!slug) return;
  try {
    const shops = readStoredShops();
    shops[slug] = { features: [...features], at: Date.now() };
    const keep = Object.entries(shops)
      .sort((a, b) => (b[1]?.at ?? 0) - (a[1]?.at ?? 0))
      .slice(0, MAX_STORED_SHOPS);
    window.localStorage.setItem(STORE_KEY, JSON.stringify(Object.fromEntries(keep)));
  } catch {
    /* convenience only */
  }
}

// ---- the shared store ----------------------------------------------------------------

type Entry = {
  slug: string;
  snap: FeatureSnapshot;
  fetchMe: FetchTenantMe | null;
  inflight: Promise<void> | null;
};

const entries = new Map<string, Entry>();
const listeners = new Set<() => void>();
let unbindRefusals: (() => void) | null = null;
let unbindOnline: (() => void) | null = null;

/** One sign-in on one surface: `admin:democafe:<token>`; null while signed out. */
export function featuresScope(
  surface: "admin" | "pos" | "kds",
  slug: string | null | undefined,
  token: string | null | undefined,
): string | null {
  return slug && token ? `${surface}:${slug}:${token}` : null;
}

function emit() {
  for (const fn of listeners) fn();
}

function setSnap(entry: Entry, snap: FeatureSnapshot) {
  entry.snap = snap;
  emit();
}

function ensureEntry(scope: string, slug: string, fetchMe: FetchTenantMe | null): Entry {
  let entry = entries.get(scope);
  if (!entry) {
    entry = {
      slug,
      snap: { features: readStoredFeatures(slug), fresh: false, failed: false, at: 0 },
      fetchMe,
      inflight: null,
    };
    entries.set(scope, entry);
    emit();
  } else if (fetchMe) {
    entry.fetchMe = fetchMe;
  }
  return entry;
}

/**
 * Ask the server unless the answer is younger than `maxAgeMs` (`force` skips that). A failure
 * keeps the known set and marks the snapshot failed.
 */
export function refreshShopFeatures(
  scope: string,
  opts: { maxAgeMs?: number; force?: boolean } = {},
): Promise<void> {
  const entry = entries.get(scope);
  if (!entry || !entry.fetchMe) return Promise.resolve();
  if (entry.inflight) return entry.inflight;
  const maxAge = opts.maxAgeMs ?? FEATURES_TTL_MS;
  if (!opts.force && entry.snap.fresh && Date.now() - entry.snap.at < maxAge) return Promise.resolve();
  const fetchMe = entry.fetchMe;
  const run = fetchMe()
    .then((me) => {
      rememberTenantLocale(me);
      const features = Array.isArray(me.features) ? me.features : [];
      writeStoredFeatures(entry.slug, features);
      setSnap(entry, { features, fresh: true, failed: false, at: Date.now() });
    })
    .catch(() => {
      setSnap(entry, { ...entry.snap, failed: true });
    })
    .finally(() => {
      entry.inflight = null;
    });
  entry.inflight = run;
  return run;
}

/**
 * A login page already holds the `/tenant/me/` answer: keep it, so the first screen after
 * sign-in draws its menus without asking again.
 */
export function primeShopFeatures(scope: string | null, slug: string, me: TenantMeFeatures): void {
  if (!slug || !Array.isArray(me.features)) return;
  writeStoredFeatures(slug, me.features);
  if (!scope) return;
  const entry = ensureEntry(scope, slug, null);
  setSnap(entry, { features: me.features, fresh: true, failed: false, at: Date.now() });
}

/** The server refused `module`: drop it everywhere now, then ask again (at most every 10 s). */
export function forgetShopFeature(module: ModuleKey): void {
  for (const [scope, entry] of entries) {
    const known = entry.snap.features;
    if (known && known.includes(module)) {
      const features = known.filter((f) => f !== module);
      writeStoredFeatures(entry.slug, features);
      // The refusal is the server's own answer, so screens follow it at once.
      setSnap(entry, { ...entry.snap, features, fresh: true });
    }
    if (Date.now() - entry.snap.at > REFUSAL_RECHECK_MS) void refreshShopFeatures(scope, { force: true });
  }
}

function bindGlobalListeners() {
  if (typeof window === "undefined") return;
  if (!unbindRefusals) unbindRefusals = onFeatureDisabled(forgetShopFeature);
  if (!unbindOnline) {
    // Back online: re-ask every sign-in whose last check failed.
    const onOnline = () => {
      for (const [scope, entry] of entries) {
        if (entry.snap.failed) void refreshShopFeatures(scope, { force: true });
      }
    };
    window.addEventListener("online", onOnline);
    unbindOnline = () => window.removeEventListener("online", onOnline);
  }
}

function subscribe(fn: () => void) {
  listeners.add(fn);
  bindGlobalListeners();
  return () => {
    listeners.delete(fn);
  };
}

/** The snapshot for `scope` right now (no fetch). */
export function shopFeaturesSnapshot(scope: string | null): FeatureSnapshot | null {
  return scope ? (entries.get(scope)?.snap ?? null) : null;
}

/**
 * Load (or reuse) the set for `scope` and resolve with what is known afterwards: the server's
 * answer, else the last known set, else null. For code outside React (the POS print gate).
 */
export async function ensureShopFeatures(
  scope: string,
  slug: string,
  fetchMe: FetchTenantMe,
  maxAgeMs: number = FEATURES_TTL_MS,
): Promise<readonly string[] | null> {
  ensureEntry(scope, slug, fetchMe);
  await refreshShopFeatures(scope, { maxAgeMs });
  return entries.get(scope)?.snap.features ?? null;
}

/**
 * The shop's switches for one sign-in. `fetchMe` must be a stable function (the surface's
 * `GET /tenant/me/`). A new `refreshKey` (Admin passes the pathname) asks the cache again.
 */
export function useShopFeatures(opts: {
  scope: string | null;
  slug: string | null;
  fetchMe: FetchTenantMe;
  refreshKey?: string;
  maxAgeMs?: number;
}): ShopFeatures {
  const { scope, slug, fetchMe, refreshKey, maxAgeMs } = opts;
  const snap = useSyncExternalStore(
    subscribe,
    () => shopFeaturesSnapshot(scope),
    () => null,
  );

  useEffect(() => {
    if (!scope || !slug) return;
    ensureEntry(scope, slug, fetchMe);
    void refreshShopFeatures(scope, { maxAgeMs });
  }, [scope, slug, fetchMe, refreshKey, maxAgeMs]);

  return useMemo(() => shopFeaturesFrom(snap), [snap]);
}

/** Test hook: forget every sign-in's answer and the device copies. */
export function resetShopFeatures(): void {
  entries.clear();
  try {
    window.localStorage.removeItem(STORE_KEY);
  } catch {
    /* ignore */
  }
}
