import { describe, expect, it } from "vitest";

import { opsPrinterLine, type OpsPrintAgentsSummary } from "@/lib/admin/opsShops";

const summary = (over: Partial<OpsPrintAgentsSummary>): OpsPrintAgentsSummary => ({
  total: 1,
  online: 1,
  printer_issues: 0,
  last_seen: "2026-10-18T06:00:00Z",
  ...over,
});

describe("opsPrinterLine", () => {
  it("says when no print app ever connected", () => {
    expect(opsPrinterLine(undefined, true)).toEqual({ text: "No print app connected yet", tone: "off" });
    expect(opsPrinterLine(summary({ total: 0, online: 0 }), false).tone).toBe("off");
  });

  it("counts running and offline apps", () => {
    expect(opsPrinterLine(summary({ total: 3, online: 1 }), true)).toEqual({
      text: "1 running · 2 offline",
      tone: "ok",
    });
  });

  it("warns when a running app cannot reach its printer", () => {
    expect(opsPrinterLine(summary({ total: 2, online: 2, printer_issues: 1 }), true)).toEqual({
      text: "2 running · 1 can’t reach the printer",
      tone: "warn",
    });
  });

  it("warns when nothing is running", () => {
    expect(opsPrinterLine(summary({ total: 2, online: 0 }), true)).toEqual({
      text: "2 print apps, none running",
      tone: "warn",
    });
  });

  it("flags a shop that prints with the Printers module off", () => {
    expect(opsPrinterLine(summary({}), false)).toEqual({
      text: "1 running · Printers module off",
      tone: "warn",
    });
  });
});
