// Module switches on the shop side (docs/v2/types/plan-modules.md § UI gating).
import { act, createElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ModuleKey } from "@/lib/admin/planModules";
import {
  ApiError,
  apiErrorFromResponse,
  FEATURE_DISABLED_EVENT,
  featureDisabledModule,
  isFeatureDisabled,
  onFeatureDisabled,
} from "@/lib/apiCore";
import {
  ADMIN_ROUTE_FEATURES,
  APP_MODULE,
  featureForAdminPath,
  featuresForAdminPath,
  featuresForPosPath,
  filterAdminNavGroups,
  MODULE_LABELS,
  POS_TAB_FEATURES,
} from "@/lib/planGates";
import { kitchenInUse, printGateAnswer } from "@/lib/pos/printGate";
import { estimateQuickTotal, type QuickCartLine } from "@/lib/pos/quickBill";
import {
  featureStatus,
  pageGate,
  primeShopFeatures,
  readStoredFeatures,
  resetShopFeatures,
  shopFeaturesSnapshot,
  useShopFeatures,
  type FeatureSnapshot,
  type FetchTenantMe,
  type ShopFeatures,
} from "@/lib/shopFeatures";

import { ALL, ROWS } from "./moduleCatalogFixture";
import { flush, mount, type Mounted } from "./renderHelpers";

const snap = (over: Partial<FeatureSnapshot> = {}): FeatureSnapshot => ({
  features: null,
  fresh: false,
  failed: false,
  at: 0,
  ...over,
});

describe("admin route map", () => {
  // Every admin page of the 20 switches (plan-modules.md § What each switch covers).
  const ROUTES: [string, ModuleKey][] = [
    ["/admin/menu", "catalog.menu"],
    ["/admin/bills", "billing.bills"],
    ["/admin/bills/credit-note/cn-1", "billing.bills"],
    ["/admin/reports", "reports.sales"],
    ["/admin/staff", "core.staff"],
    ["/admin/shop-profile", "settings.shop_profile"],
    ["/admin/tax", "settings.tax"],
    ["/admin/orders", "billing.pos"],
    ["/admin/open-orders", "billing.pos"],
    ["/admin/tables", "tables.floor"],
    ["/admin/reservations", "tables.reservations"],
    ["/admin/printer", "hardware.print"],
    ["/admin/day-close", "billing.day_close"],
    ["/admin/inventory", "inventory.stock"],
    ["/admin/suppliers", "inventory.purchasing"],
    ["/admin/purchase-orders", "inventory.purchasing"],
    ["/admin/receive", "inventory.purchasing"],
    ["/admin/waste", "inventory.waste"],
    ["/admin/transfer", "inventory.transfers"],
    ["/admin/production", "inventory.production"],
    ["/admin/shifts", "staff.shifts"],
    ["/admin/attendance", "hr.biometric"],
    ["/admin/payroll", "hr.payroll"],
    ["/admin/branches", "tenant.branches"],
    ["/admin/audit", "reports.audit"],
    ["/admin/expenses", "expenses.book"],
  ];

  it("maps every switched admin page (and its sub-pages) to its switch", () => {
    for (const [path, key] of ROUTES) {
      expect(featureForAdminPath(path), path).toBe(key);
      expect(featureForAdminPath(`${path}/`), path).toBe(key);
      expect(featureForAdminPath(`${path}?tab=x`), path).toBe(key);
    }
  });

  it("every switch is an admin page or a whole app (POS, KDS)", () => {
    const covered = new Set<string>([...Object.values(ADMIN_ROUTE_FEATURES), ...Object.values(APP_MODULE)]);
    expect([...covered].sort()).toEqual([...ALL].sort());
  });

  it("Dashboard, Setup and Account are always on", () => {
    for (const path of ["/admin", "/admin/", "/admin/dashboard", "/admin/account"]) {
      expect(featureForAdminPath(path), path).toBeNull();
      expect(featuresForAdminPath(path), path).toEqual([]);
    }
  });

  it("Transfers also needs Stock and Branches", () => {
    expect(featuresForAdminPath("/admin/transfer")).toEqual([
      "inventory.transfers",
      "inventory.stock",
      "tenant.branches",
    ]);
    expect(featuresForAdminPath("/admin/waste")).toEqual(["inventory.waste"]);
  });

  it("labels equal the catalog's", () => {
    expect(Object.keys(MODULE_LABELS).sort()).toEqual([...ALL].sort());
    for (const [, key, label] of ROWS) expect(MODULE_LABELS[key as ModuleKey]).toBe(label);
  });

  it("the sidebar drops switched-off pages; nothing known keeps only the always-on ones", () => {
    const groups = [
      { links: ["/admin/dashboard", "/admin"].map((href) => ({ href })) },
      { links: ["/admin/menu", "/admin/staff", "/admin/reports"].map((href) => ({ href })) },
      { links: ["/admin/inventory", "/admin/suppliers", "/admin/waste", "/admin/transfer"].map((href) => ({ href })) },
      { links: ["/admin/account"].map((href) => ({ href })) },
    ];
    const hrefs = (features: string[]) =>
      filterAdminNavGroups(groups, features).flatMap((g) => g.links.map((l) => l.href));
    expect(hrefs([])).toEqual(["/admin/dashboard", "/admin", "/admin/account"]);
    expect(hrefs(["catalog.menu", "inventory.stock", "inventory.waste", "inventory.transfers"])).toEqual([
      "/admin/dashboard",
      "/admin",
      "/admin/menu",
      "/admin/inventory",
      "/admin/waste",
      "/admin/account",
    ]);
    expect(hrefs([...ALL])).toEqual(groups.flatMap((g) => g.links.map((l) => l.href)));
  });
});

describe("POS tab map", () => {
  it("each tab follows its switch", () => {
    expect(POS_TAB_FEATURES).toEqual({
      billing: "billing.pos",
      open: "billing.pos",
      floor: "tables.floor",
      bills: "billing.bills",
      day: "billing.day_close",
    });
  });

  it("every POS page needs POS billing, plus its tab's switch; the login needs none", () => {
    expect(featuresForPosPath("/pos/login")).toEqual([]);
    expect(featuresForPosPath("/admin/menu")).toEqual([]);
    for (const path of ["/pos", "/pos/counter", "/pos/open?from=floor", "/pos/ticket/o1", "/pos/account", "/pos/receipt/i1", "/pos/table/t1"]) {
      expect(featuresForPosPath(path), path).toEqual(["billing.pos"]);
    }
    expect(featuresForPosPath("/pos/floor")).toEqual(["billing.pos", "tables.floor"]);
    expect(featuresForPosPath("/pos/bills")).toEqual(["billing.pos", "billing.bills"]);
    expect(featuresForPosPath("/pos/credit-note/cn-1")).toEqual(["billing.pos", "billing.bills"]);
    expect(featuresForPosPath("/pos/day")).toEqual(["billing.pos", "billing.day_close"]);
  });
});

describe("kitchen rule", () => {
  it("a kitchen is the kitchen screen, or KOTs printed on send with Printers on", () => {
    // kds × printers × kot-on-send
    const matrix: [boolean, boolean, boolean, boolean][] = [
      [false, false, false, false],
      [false, false, true, false], // KOT-on-send kept, but Printers is off: nothing prints
      [false, true, false, false],
      [false, true, true, true],
      [true, false, false, true],
      [true, false, true, true],
      [true, true, false, true],
      [true, true, true, true],
    ];
    for (const [kds, printers, kotOnSend, kitchen] of matrix) {
      expect(kitchenInUse({ kds, printers, kotOnSend }), `${kds}/${printers}/${kotOnSend}`).toBe(kitchen);
    }
  });

  it("Printers off: no pill, no KOT strip, no kitchen from KOT-on-send", () => {
    const toggles = { print_kot_on_send: true, print_bill_on_close: true };
    expect(printGateAnswer(["billing.pos"], toggles)).toEqual({
      printer: false,
      kot: false,
      shape: { tables: false, kitchen: false },
    });
    expect(printGateAnswer(["billing.pos", "hardware.print", "tables.floor"], toggles)).toEqual({
      printer: true,
      kot: true,
      shape: { tables: true, kitchen: true },
    });
    expect(printGateAnswer(["billing.pos", "hardware.print"], { print_kot_on_send: false, print_bill_on_close: true })).toEqual({
      printer: true,
      kot: false,
      shape: { tables: false, kitchen: false },
    });
    expect(printGateAnswer(["billing.pos", "orders.kds"], null).shape.kitchen).toBe(true);
  });
});

describe("feature_disabled", () => {
  const refusal = (module: unknown) =>
    apiErrorFromResponse(
      403,
      "Forbidden",
      {
        ok: false,
        error: { code: "feature_disabled", message: "Tables is turned off for this shop.", details: { module } },
        meta: { request_id: "rid-7" },
      },
      true,
    );

  it("names the switched-off module and keeps the server's words (with the Ref)", () => {
    const err = refusal("tables.floor");
    expect(isFeatureDisabled(err)).toBe(true);
    expect(featureDisabledModule(err)).toBe("tables.floor");
    expect(err.message).toBe("Tables is turned off for this shop. (Ref: rid-7)");
    expect(err.requestId).toBe("rid-7");
  });

  it("anything else is not a switch refusal", () => {
    expect(featureDisabledModule(refusal("no.such.module"))).toBeNull();
    expect(featureDisabledModule(new ApiError(403, "permission_denied", "x"))).toBeNull();
    expect(featureDisabledModule(new ApiError(404, "feature_disabled", "x", null, { module: "tables.floor" }))).toBeNull();
    expect(featureDisabledModule(new Error("x"))).toBeNull();
    expect(isFeatureDisabled(new ApiError(403, "manager_approval_required", "x"))).toBe(false);
  });

  it("raises one window event per refusal for open screens", () => {
    const heard: string[] = [];
    const stop = onFeatureDisabled((m) => heard.push(m));
    refusal("billing.day_close");
    refusal("not.a.key");
    window.dispatchEvent(new CustomEvent(FEATURE_DISABLED_EVENT, { detail: 42 }));
    stop();
    refusal("tables.floor");
    expect(heard).toEqual(["billing.day_close"]);
  });
});

describe("Tax switch in the counter estimate", () => {
  const tea: QuickCartLine = {
    key: "tea",
    menu_item_id: "tea",
    variant_id: null,
    name: "Tea",
    unit_price: "100.00",
    qty: 1,
    tax_rate: "5.00",
    packing_unit: "0.00",
    modifier_option_ids: [],
    modifier_names: [],
    kitchen_note: "",
  };

  it("Tax off charges no GST; not known keeps the regime's answer", () => {
    expect(estimateQuickTotal([tea], { currency_code: "INR", tax_regime: "regular" }).tax).toBe("5.00");
    expect(estimateQuickTotal([tea], { currency_code: "INR", tax_regime: "regular", tax_enabled: true }).tax).toBe("5.00");
    const off = estimateQuickTotal([tea], { currency_code: "INR", tax_regime: "regular", tax_enabled: false });
    expect(off.tax).toBe("0.00");
    expect(off.total).toBe("100.00");
  });
});

describe("shared features: rules", () => {
  it("status: loading → stored copy → server answer; unknown when the first check failed", () => {
    expect(featureStatus(null)).toBe("loading");
    expect(featureStatus(snap())).toBe("loading");
    expect(featureStatus(snap({ failed: true }))).toBe("unknown");
    expect(featureStatus(snap({ features: ["billing.pos"] }))).toBe("stored");
    expect(featureStatus(snap({ features: ["billing.pos"], fresh: true }))).toBe("ready");
  });

  it("page gate: waits while loading, lets the page through when nothing could be read", () => {
    expect(pageGate(null, ["tables.floor"])).toEqual({ state: "checking" });
    expect(pageGate(snap({ failed: true }), ["tables.floor"])).toEqual({ state: "on" });
    expect(pageGate(snap(), [])).toEqual({ state: "on" });
  });

  it("page gate: a device copy without the switch waits for the server; the server's no is off", () => {
    const stored = snap({ features: ["billing.pos"] });
    expect(pageGate(stored, ["billing.pos"])).toEqual({ state: "on" });
    expect(pageGate(stored, ["billing.pos", "tables.floor"])).toEqual({ state: "checking" });
    expect(pageGate({ ...stored, fresh: true }, ["billing.pos", "tables.floor"])).toEqual({
      state: "off",
      feature: "tables.floor",
    });
    // Offline with the last known set: it is what we have.
    expect(pageGate({ ...stored, failed: true }, ["tables.floor"])).toEqual({ state: "off", feature: "tables.floor" });
  });
});

describe("shared features: hook", () => {
  let mounted: Mounted | null = null;
  let seen: ShopFeatures | null = null;
  let fetchMe: ReturnType<typeof vi.fn<FetchTenantMe>>;

  function Probe(props: { scope: string | null; refreshKey?: string; maxAgeMs?: number }) {
    seen = useShopFeatures({ scope: props.scope, slug: "democafe", fetchMe, refreshKey: props.refreshKey, maxAgeMs: props.maxAgeMs });
    return createElement("span", null, seen.status);
  }

  beforeEach(() => {
    resetShopFeatures();
    seen = null;
    fetchMe = vi.fn<FetchTenantMe>(async () => ({ features: ["billing.pos", "tables.floor"], slug: "democafe" }));
  });

  afterEach(() => {
    mounted?.unmount();
    mounted = null;
    resetShopFeatures();
    vi.useRealTimers();
  });

  it("hides gated items while loading, then follows the server and keeps a device copy", async () => {
    let release: (v: { features: string[] }) => void = () => {};
    fetchMe.mockImplementationOnce(() => new Promise((r) => (release = r)));
    mounted = mount(Probe, { scope: "pos:democafe:t1" });
    expect(seen!.status).toBe("loading");
    expect(seen!.has("tables.floor")).toBe(false);
    expect(seen!.page(["billing.pos"])).toEqual({ state: "checking" });
    await act(async () => release({ features: ["billing.pos", "tables.floor"] }));
    expect(seen!.status).toBe("ready");
    expect(seen!.has("tables.floor")).toBe(true);
    expect(seen!.has("billing.day_close")).toBe(false);
    expect(readStoredFeatures("democafe")).toEqual(["billing.pos", "tables.floor"]);
  });

  it("a failed check keeps the device copy; nothing stored shows only always-on items", async () => {
    fetchMe.mockRejectedValue(new ApiError(0, "network_error", "offline"));
    localStorage.setItem("meelmate.shop.features", JSON.stringify({ democafe: { features: ["billing.pos"], at: 1 } }));
    mounted = mount(Probe, { scope: "pos:democafe:t1" });
    await flush();
    expect(seen!.status).toBe("stored");
    expect(seen!.has("billing.pos")).toBe(true);
    expect(seen!.page(["tables.floor"])).toEqual({ state: "off", feature: "tables.floor" });
    mounted.unmount();

    resetShopFeatures();
    mounted = mount(Probe, { scope: "pos:democafe:t2" });
    await flush();
    expect(seen!.status).toBe("unknown");
    expect(seen!.has("billing.pos")).toBe(false);
    expect(seen!.page(["billing.pos"])).toEqual({ state: "on" });
  });

  it("one request per sign-in: other screens and page changes reuse the answer until it is old", async () => {
    vi.useFakeTimers();
    mounted = mount(Probe, { scope: "admin:democafe:t1", refreshKey: "/admin/menu", maxAgeMs: 60_000 });
    await flush();
    const second = mount(Probe, { scope: "admin:democafe:t1", refreshKey: "/admin/menu", maxAgeMs: 60_000 });
    await flush();
    act(() => mounted!.root.render(createElement(Probe, { scope: "admin:democafe:t1", refreshKey: "/admin/staff", maxAgeMs: 60_000 })));
    await flush();
    expect(fetchMe).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(61_000);
    act(() => mounted!.root.render(createElement(Probe, { scope: "admin:democafe:t1", refreshKey: "/admin/tax", maxAgeMs: 60_000 })));
    await flush();
    expect(fetchMe).toHaveBeenCalledTimes(2);
    second.unmount();
  });

  it("the login's answer is used as is (no second request)", async () => {
    primeShopFeatures("kds:democafe:t9", "democafe", { features: ["billing.pos", "orders.kds"] });
    mounted = mount(Probe, { scope: "kds:democafe:t9" });
    await flush();
    expect(seen!.status).toBe("ready");
    expect(seen!.has("orders.kds")).toBe(true);
    expect(fetchMe).not.toHaveBeenCalled();
  });

  it("a 403 feature_disabled drops the module at once and asks the server again", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(Date.parse("2026-10-29T10:00:00Z"));
    mounted = mount(Probe, { scope: "pos:democafe:t1" });
    await flush();
    expect(seen!.has("tables.floor")).toBe(true);
    fetchMe.mockResolvedValue({ features: ["billing.pos"] });
    vi.setSystemTime(Date.parse("2026-10-29T10:00:30Z"));
    await act(async () => {
      apiErrorFromResponse(
        403,
        "Forbidden",
        { ok: false, error: { code: "feature_disabled", message: "Tables is turned off for this shop.", details: { module: "tables.floor" } } },
        true,
      );
    });
    expect(seen!.has("tables.floor")).toBe(false);
    expect(seen!.page(["tables.floor"])).toEqual({ state: "off", feature: "tables.floor" });
    await flush();
    expect(fetchMe).toHaveBeenCalledTimes(2);
    expect(shopFeaturesSnapshot("pos:democafe:t1")?.features).toEqual(["billing.pos"]);
    expect(readStoredFeatures("democafe")).toEqual(["billing.pos"]);
  });

  it("signed out: nothing is asked", async () => {
    mounted = mount(Probe, { scope: null });
    await flush();
    expect(seen!.status).toBe("loading");
    expect(fetchMe).not.toHaveBeenCalled();
  });
});
