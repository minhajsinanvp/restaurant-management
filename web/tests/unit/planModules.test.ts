import { describe, expect, it } from "vitest";

import {
  MODULE_CATALOG,
  PRESETS,
  applyToggle,
  inferPreset,
  presetLabel,
  resolveFeatures,
} from "@/lib/admin/planModules";
import { featureForAdminPath, filterAdminNavGroups } from "@/lib/planGates";

// Mirrors backend/apps/core/plan_modules.py (plan-modules.md).
describe("plan module cascade", () => {
  it("tables only pull in billing, not the kitchen screen", () => {
    expect([...resolveFeatures(["tables.floor"])].sort()).toEqual([
      "billing.pos",
      "tables.floor",
    ]);
  });

  it("turning the kitchen screen off keeps tables and printers", () => {
    const next = applyToggle(PRESETS.big, "orders.kds", false);
    expect(next.has("orders.kds")).toBe(false);
    expect(next.has("tables.floor")).toBe(true);
    expect(next.has("hardware.print")).toBe(true);
  });

  it("turning billing off drops everything that needs it, recursively", () => {
    const next = applyToggle(PRESETS.big, "billing.pos", false);
    expect([...next].sort()).toEqual([
      "hr.biometric",
      "inventory.stock",
      "reports.audit",
      "settings.shop_profile",
      "settings.tax",
      "staff.shifts",
      "tenant.branches",
    ]);
  });

  it("reservations need tables (and so billing)", () => {
    expect([...resolveFeatures(["tables.reservations"])].sort()).toEqual([
      "billing.pos",
      "tables.floor",
      "tables.reservations",
    ]);
    expect(applyToggle(PRESETS.big, "tables.floor", false).has("tables.reservations")).toBe(false);
  });
});

describe("presets", () => {
  it("small is tables + kitchen screen + printers, with no extra admin pages", () => {
    expect([...PRESETS.small].sort()).toEqual([
      "billing.pos",
      "hardware.print",
      "orders.kds",
      "tables.floor",
    ]);
  });

  it("counter is billing + printers + the pages counter shops always had", () => {
    expect(PRESETS.counter).toContain("hardware.print");
    expect(PRESETS.counter).toContain("settings.shop_profile");
    expect(PRESETS.counter).not.toContain("tables.floor");
    expect(PRESETS.counter).not.toContain("orders.kds");
    expect(presetLabel("counter")).toBe("Counter shop");
  });

  it("big is every module", () => {
    expect([...PRESETS.big].sort()).toEqual(MODULE_CATALOG.map((m) => m.key).sort());
  });

  it.each(Object.keys(PRESETS) as (keyof typeof PRESETS)[])("%s infers back", (code) => {
    expect(inferPreset(PRESETS[code])).toBe(code);
  });

  it("anything else is custom", () => {
    expect(inferPreset(["billing.pos"])).toBe("custom");
  });
});

describe("admin page gating (plan-modules.md § Admin page modules)", () => {
  it("each switchable page maps to its module", () => {
    expect(featureForAdminPath("/admin/shop-profile")).toBe("settings.shop_profile");
    expect(featureForAdminPath("/admin/bills/credit-note/abc")).toBe("billing.bills");
    expect(featureForAdminPath("/admin/day-close")).toBe("billing.day_close");
    expect(featureForAdminPath("/admin/reservations")).toBe("tables.reservations");
    expect(featureForAdminPath("/admin/menu")).toBeNull();
    expect(featureForAdminPath("/admin/account")).toBeNull();
  });

  it("a small shop's sidebar is dashboard, tables, menu, staff, reports, printer", () => {
    const groups = [
      {
        links: [
          "/admin/dashboard",
          "/admin/tables",
          "/admin/reservations",
          "/admin/branches",
          "/admin/menu",
          "/admin/inventory",
          "/admin/staff",
          "/admin/shifts",
          "/admin/reports",
          "/admin/bills",
          "/admin/day-close",
          "/admin/audit",
          "/admin/shop-profile",
          "/admin/tax",
          "/admin/printer",
        ].map((href) => ({ href })),
      },
    ];
    const nav = filterAdminNavGroups(groups, PRESETS.small);
    expect(nav[0].links.map((l) => l.href)).toEqual([
      "/admin/dashboard",
      "/admin/tables",
      "/admin/menu",
      "/admin/staff",
      "/admin/reports",
      "/admin/printer",
    ]);
  });
});
