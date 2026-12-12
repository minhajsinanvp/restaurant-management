import { describe, expect, it } from "vitest";

import {
  applyToggle,
  areaGroups,
  blockersFromError,
  buildImpact,
  coreOffFromError,
  coreWarning,
  describePreset,
  diffModules,
  joinNames,
  keptText,
  needsText,
  normalizeCatalog,
  normalizePreview,
  presetLabel,
  resolveFeatures,
  shopModulesLabel,
} from "@/lib/admin/planModules";
import { ApiError } from "@/lib/apiCore";
import { featureForAdminPath, filterAdminNavGroups, moduleLabel } from "@/lib/planGates";

import { ALL, CAT, CORE } from "./moduleCatalogFixture";

const sorted = (s: Iterable<string>) => [...s].sort();

describe("normalizeCatalog", () => {
  it("reads the contract shape", () => {
    expect(CAT.catalog).toHaveLength(23);
    expect(CAT.default_preset).toBe("basic");
    expect(CAT.catalog.find((m) => m.key === "inventory.transfers")?.depends_on).toEqual([
      "inventory.stock",
      "tenant.branches",
    ]);
  });

  it("fills missing fields instead of crashing", () => {
    const cat = normalizeCatalog({ catalog: [{ key: "x.y" }, { label: "no key" }], presets: null });
    expect(cat.catalog).toEqual([
      { key: "x.y", label: "x.y", area: "", core: false, depends_on: [], affects: [], note: "" },
    ]);
    expect(cat.presets).toEqual({});
    expect(cat.default_trial_days).toBe(14);
    expect(normalizeCatalog(null).catalog).toEqual([]);
  });
});

describe("cascade (resolve_features / apply_toggle)", () => {
  it("turning a switch on brings what it needs, recursively", () => {
    expect(sorted(applyToggle(CAT.catalog, [], "tables.reservations", true))).toEqual([
      "billing.pos",
      "catalog.menu",
      "tables.floor",
      "tables.reservations",
    ]);
  });

  it("turning Menu off takes POS and everything under it, keeps the rest", () => {
    const next = applyToggle(CAT.catalog, ALL, "catalog.menu", false);
    expect(sorted(next)).toEqual([
      "core.staff",
      "hr.biometric",
      "hr.payroll",
      "reports.audit",
      "settings.shop_profile",
      "settings.tax",
      "staff.shifts",
      "tenant.branches",
    ]);
  });

  it("Transfers needs both Stock and Branches (multi-parent)", () => {
    expect(sorted(applyToggle(CAT.catalog, [], "inventory.transfers", true))).toEqual([
      "catalog.menu",
      "inventory.stock",
      "inventory.transfers",
      "tenant.branches",
    ]);
    const noBranches = applyToggle(CAT.catalog, ALL, "tenant.branches", false);
    expect(noBranches.has("inventory.transfers")).toBe(false);
    expect(noBranches.has("inventory.stock")).toBe(true);
    const noStock = applyToggle(CAT.catalog, ALL, "inventory.stock", false);
    expect(noStock.has("inventory.transfers")).toBe(false);
    expect(noStock.has("tenant.branches")).toBe(true);
    expect(noStock.has("inventory.purchasing")).toBe(false);
  });

  it("turning a leaf off touches nothing else", () => {
    const next = applyToggle(CAT.catalog, ALL, "orders.kds", false);
    expect(next.size).toBe(22);
    expect(next.has("tables.floor")).toBe(true);
  });

  it("resolveFeatures adds parents and drops unknown keys", () => {
    expect(sorted(resolveFeatures(CAT.catalog, ["inventory.transfers", "nope"]))).toEqual([
      "catalog.menu",
      "inventory.stock",
      "inventory.transfers",
      "tenant.branches",
    ]);
  });

  it("drops a key whose parent the catalog does not know", () => {
    const cat = normalizeCatalog({ catalog: [{ key: "a", depends_on: ["gone"] }, { key: "b" }] });
    expect(sorted(resolveFeatures(cat.catalog, ["a", "b"]))).toEqual(["b"]);
  });
});

describe("diffModules", () => {
  it("lists on / off / core off in catalog order", () => {
    const after = applyToggle(CAT.catalog, CAT.presets.restaurant, "billing.pos", false);
    const diff = diffModules(CAT.catalog, CAT.presets.restaurant, [...after, "reports.audit"]);
    expect(diff.turnOn).toEqual(["reports.audit"]);
    expect(diff.turnOff).toEqual([
      "billing.pos",
      "billing.bills",
      "reports.sales",
      "tables.floor",
      "orders.kds",
      "hardware.print",
      "billing.day_close",
    ]);
    expect(diff.coreOff).toEqual(["billing.pos", "billing.bills", "reports.sales"]);
  });
});

describe("describePreset", () => {
  it.each(["basic", "counter", "restaurant", "everything"])("%s matches itself", (code) => {
    const d = describePreset(CAT, CAT.presets[code]);
    expect(d.preset).toBe(code);
    expect(d.extras).toEqual([]);
    expect(d.label).toBe(presetLabel(code, CAT));
  });

  it("names the largest preset inside the set plus extras", () => {
    const d = describePreset(CAT, [...CAT.presets.restaurant, "staff.shifts", "reports.audit"]);
    // Counter and Restaurant are both 11 keys and both inside: Restaurant wins the tie.
    expect(d).toEqual({
      preset: "custom",
      base: "restaurant",
      extras: ["staff.shifts", "reports.audit"],
      missing: [],
      label: "Restaurant + 2 extras",
    });
    expect(describePreset(CAT, [...CAT.presets.restaurant, "staff.shifts"])).toEqual({
      preset: "custom",
      base: "restaurant",
      extras: ["staff.shifts"],
      missing: [],
      label: "Restaurant + 1 extra",
    });
    expect(describePreset(CAT, [...CORE, "tables.floor"]).label).toBe("Basic + 1 extra");
  });

  it("says Everything except X when 1-2 switches are off", () => {
    expect(describePreset(CAT, ALL.filter((k) => k !== "hr.biometric"))).toEqual({
      preset: "custom",
      base: "everything",
      extras: [],
      missing: ["hr.biometric"],
      label: "Everything except Attendance machine",
    });
    expect(
      describePreset(CAT, ALL.filter((k) => k !== "hr.biometric" && k !== "settings.tax")).label,
    ).toBe("Everything except Tax (GST) and Attendance machine");
    const three = describePreset(
      CAT,
      ALL.filter((k) => !["hr.biometric", "inventory.waste", "reports.audit"].includes(k)),
    );
    expect(three.base).toBe("restaurant");
  });

  it("is Custom when a core switch is off and many others too", () => {
    expect(
      describePreset(
        CAT,
        ALL.filter((k) => !["core.staff", "staff.shifts", "hr.biometric"].includes(k)),
      ),
    ).toEqual({
      preset: "custom",
      base: null,
      extras: [],
      missing: [],
      label: "Custom",
    });
  });

  it("labels old preset codes and rows without a catalog", () => {
    expect(presetLabel("small")).toBe("Restaurant");
    expect(presetLabel("big")).toBe("Everything");
    expect(presetLabel(undefined)).toBe("—");
    expect(shopModulesLabel({ preset: "counter" })).toBe("Counter shop");
    expect(
      shopModulesLabel({
        preset: "custom",
        describe: { preset: "custom", base: "restaurant", extras: ["a", "b"], label: "Restaurant + 2 extras" },
      }),
    ).toBe("Restaurant + 2 extras");
  });
});

describe("popup text", () => {
  it("joins names in plain English", () => {
    expect(joinNames([])).toBe("");
    expect(joinNames(["Menu"])).toBe("Menu");
    expect(joinNames(["Menu", "Staff", "Tax (GST)"])).toBe("Menu, Staff and Tax (GST)");
  });

  it("row hint lists every parent", () => {
    const transfers = CAT.catalog.find((m) => m.key === "inventory.transfers")!;
    expect(needsText(CAT.catalog, transfers)).toBe("needs Stock + Branches");
    expect(needsText(CAT.catalog, CAT.catalog[0])).toBe("");
  });

  it("core banner says is / are", () => {
    expect(coreWarning(CAT.catalog, [])).toBeNull();
    expect(coreWarning(CAT.catalog, ["settings.tax"])).toBe(
      "Not recommended. Tax (GST) is part of the basic shop. The shop's daily billing will be affected.",
    );
    expect(coreWarning(CAT.catalog, ["catalog.menu", "billing.pos"])).toMatch(
      /^Not recommended\. Menu and POS billing are part of the basic shop\./,
    );
  });

  it("kept-data line", () => {
    expect(keptText([])).toBeNull();
    expect(
      keptText([
        { key: "tables.floor", label: "tables", count: 14 },
        { key: "inventory.stock", label: "stock items", count: 230 },
      ]),
    ).toBe("14 tables, 230 stock items are kept, only hidden.");
    expect(keptText([{ key: "tenant.branches", label: "branch", count: 1 }])).toBe(
      "1 branch is kept, only hidden.",
    );
  });

  it("area cards follow the catalog areas, unknown areas go to Other", () => {
    expect(areaGroups(CAT).map((g) => [g.area.label, g.modules.length])).toEqual([
      ["Core: basic shop", 7],
      ["Restaurant", 5],
      ["Stock", 5],
      ["Team", 3],
      ["Business", 3],
    ]);
    const odd = normalizeCatalog({ ...CAT, catalog: [...CAT.catalog, { key: "new.thing", area: "later" }] });
    expect(areaGroups(odd).at(-1)?.area.label).toBe("Other");
  });
});

describe("buildImpact", () => {
  it("drops the KOT note when Printers goes off too (no preview)", () => {
    const before = CAT.presets.everything;
    const kdsOnly = buildImpact(CAT, before, before.filter((k) => k !== "orders.kds"));
    expect(kdsOnly.notes.map((n) => n.key)).toContain("orders.kds");
    const both = buildImpact(
      CAT,
      before,
      before.filter((k) => k !== "orders.kds" && k !== "hardware.print"),
    );
    expect(both.notes.map((n) => n.key)).not.toContain("orders.kds");
    expect(both.notes.map((n) => n.key)).toContain("hardware.print");
  });

  const before = CAT.presets.restaurant;
  const after = applyToggle(CAT.catalog, before, "billing.pos", false);

  it("without a preview: catalog screens and off-notes only", () => {
    const impact = buildImpact(CAT, before, after);
    expect(impact.coreOff).toEqual(["billing.pos", "billing.bills", "reports.sales"]);
    expect(impact.screensOff.map((s) => s.key)).toContain("tables.floor");
    expect(impact.notes).toEqual([
      { key: "hardware.print", message: "Bills still print from the browser." },
    ]);
    expect(impact.blockers).toEqual([]);
    expect(impact.counts).toEqual([]);
  });

  it("keeps the server details to the keys this click touches", () => {
    const preview = normalizePreview({
      turn_on: [],
      turn_off: ["billing.pos", "tables.floor", "reports.audit"],
      core_off: ["billing.pos"],
      blockers: [
        { key: "tables.floor", code: "open_table_tickets", message: "Close 2 open table tickets first.", count: 2 },
        { key: "tenant.branches", code: "extra_branches", message: "Turn off extra branches first (keep one)." },
      ],
      notes: [
        { key: "hardware.print", message: "Bills still print from the browser." },
        { key: "reports.audit", message: "The log is still written, only hidden." },
      ],
      counts: [
        { key: "tables.floor", label: "tables", count: 14 },
        { key: "reports.audit", label: "log rows", count: 9 },
        { key: "tables.floor", label: "empty", count: 0 },
      ],
    });
    const impact = buildImpact(CAT, before, after, preview);
    expect(impact.blockers.map((b) => b.code)).toEqual(["open_table_tickets"]);
    expect(impact.notes.map((n) => n.key)).toEqual(["hardware.print"]);
    expect(impact.counts).toEqual([{ key: "tables.floor", label: "tables", count: 14 }]);
  });

  it("save summary uses the server's own lists", () => {
    const preview = normalizePreview({
      turn_on: ["reports.audit"],
      turn_off: ["orders.kds"],
      core_off: [],
      blockers: [],
    });
    const impact = buildImpact(CAT, before, after, preview, { serverDiff: true });
    expect(impact.turnOn).toEqual(["reports.audit"]);
    expect(impact.turnOff).toEqual(["orders.kds"]);
    expect(impact.coreOff).toEqual([]);
  });
});

describe("normalizePreview and save errors", () => {
  it("derives can_save / needs_core_confirm when missing", () => {
    const p = normalizePreview({ core_off: ["settings.tax"], blockers: [{ key: "settings.tax", code: "gst_registered", message: "GST" }] });
    expect(p.can_save).toBe(false);
    expect(p.needs_core_confirm).toBe(true);
    expect(normalizePreview(undefined).can_save).toBe(true);
  });

  it("reads 409 module_blocked and 400 core_confirm_required details", () => {
    const blocked = new ApiError(409, "module_blocked", "Stop first", "rid-1", {
      blockers: [{ key: "billing.day_close", code: "till_open", message: "Close today's till first." }],
    });
    expect(blockersFromError(blocked)).toEqual([
      { key: "billing.day_close", code: "till_open", message: "Close today's till first." },
    ]);
    expect(coreOffFromError(blocked)).toEqual([]);
    const core = new ApiError(400, "core_confirm_required", "Confirm", null, { core_off: ["billing.pos"] });
    expect(coreOffFromError(core)).toEqual(["billing.pos"]);
    expect(blockersFromError(new Error("x"))).toEqual([]);
  });
});

describe("shop-side labels and admin page gating", () => {
  it("every switch has a shop-side name", () => {
    for (const key of ALL) {
      expect(moduleLabel(key as Parameters<typeof moduleLabel>[0])).toBe(
        CAT.catalog.find((m) => m.key === key)?.label,
      );
    }
  });

  it("each switchable page maps to its module", () => {
    expect(featureForAdminPath("/admin/shop-profile")).toBe("settings.shop_profile");
    expect(featureForAdminPath("/admin/bills/credit-note/abc")).toBe("billing.bills");
    expect(featureForAdminPath("/admin/day-close")).toBe("billing.day_close");
    expect(featureForAdminPath("/admin/reservations")).toBe("tables.reservations");
    expect(featureForAdminPath("/admin/account")).toBeNull();
  });

  it("the sidebar keeps only switched-on pages", () => {
    const groups = [
      {
        links: [
          "/admin/dashboard",
          "/admin/tables",
          "/admin/reservations",
          "/admin/branches",
          "/admin/inventory",
          "/admin/bills",
          "/admin/day-close",
          "/admin/audit",
          "/admin/printer",
        ].map((href) => ({ href })),
      },
    ];
    const nav = filterAdminNavGroups(groups, ["billing.pos", "tables.floor", "hardware.print"]);
    expect(nav[0].links.map((l) => l.href)).toEqual([
      "/admin/dashboard",
      "/admin/tables",
      "/admin/printer",
    ]);
  });
});
