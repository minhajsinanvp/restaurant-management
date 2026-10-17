import { describe, expect, it } from "vitest";

import {
  PRESETS,
  applyToggle,
  inferPreset,
  presetLabel,
  resolveFeatures,
} from "@/lib/admin/planModules";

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

  it("turning billing off drops everything that needs it", () => {
    const next = applyToggle(PRESETS.big, "billing.pos", false);
    expect([...next].sort()).toEqual(["hr.biometric", "inventory.stock", "tenant.branches"]);
  });
});

describe("presets", () => {
  it("counter is billing + printers", () => {
    expect([...PRESETS.counter].sort()).toEqual(["billing.pos", "hardware.print"]);
    expect(presetLabel("counter")).toBe("Counter shop");
  });

  it.each(Object.keys(PRESETS) as (keyof typeof PRESETS)[])("%s infers back", (code) => {
    expect(inferPreset(PRESETS[code])).toBe(code);
  });

  it("anything else is custom", () => {
    expect(inferPreset(["billing.pos"])).toBe("custom");
  });
});
