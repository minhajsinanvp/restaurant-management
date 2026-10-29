import { describe, expect, it } from "vitest";

import {
  clearBlockedReason,
  clearCountsText,
  clearPlanLines,
  type OpsClearModule,
} from "@/lib/admin/opsClearData";

const MODULES: OpsClearModule[] = [
  { key: "menu", label: "Menu", hint: "", count: 48, summary: "6 categories · 42 menu items" },
  { key: "tables", label: "Tables", hint: "", count: 8, summary: "8 tables" },
  { key: "branches", label: "Branches", hint: "", count: 0, summary: "0 branches" },
];

describe("clearCountsText", () => {
  it("labels counts in module order", () => {
    expect(clearCountsText({ tables: 8, menu: 48 }, MODULES)).toBe("Menu 48 · Tables 8");
  });

  it("keeps a module the overview no longer lists", () => {
    expect(clearCountsText({ menu: 1, old: 2 }, MODULES)).toBe("Menu 1 · old 2");
  });
});

describe("clearBlockedReason", () => {
  const overview = { modules: MODULES, open_table_tickets: 0 };

  it("needs a tick and something to hide", () => {
    expect(clearBlockedReason(new Set(), overview)).toBe("Tick at least one module.");
    expect(clearBlockedReason(new Set(["branches"]), overview)).toBe(
      "Nothing to hide in the ticked modules.",
    );
    expect(clearBlockedReason(new Set(["menu", "branches"]), overview)).toBeNull();
  });

  it("blocks tables while a table ticket is open", () => {
    const busy = { ...overview, open_table_tickets: 2 };
    expect(clearBlockedReason(new Set(["menu"]), busy)).toBeNull();
    expect(clearBlockedReason(new Set(["tables"]), busy)).toBe(
      "2 table tickets are still open. Bill or cancel them first, or untick Tables.",
    );
    expect(clearBlockedReason(new Set(["tables"]), { ...overview, open_table_tickets: 1 })).toMatch(
      /^1 table ticket is still open\./,
    );
  });

  it("waits for the overview", () => {
    expect(clearBlockedReason(new Set(["menu"]), null)).toBe("Loading…");
  });
});

describe("clearPlanLines", () => {
  it("lists the ticked modules with what they hold", () => {
    expect(clearPlanLines(new Set(["tables", "menu"]), MODULES)).toEqual([
      "Menu (6 categories · 42 menu items)",
      "Tables (8 tables)",
    ]);
  });
});
