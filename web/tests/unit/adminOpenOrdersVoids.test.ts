import { describe, expect, it } from "vitest";

import {
  auditActionParam,
  auditFiltersFromSearch,
  VOIDS_GROUP,
  voidsAuditHref,
} from "@/lib/admin/auditFilters";
import {
  isLongOpen,
  openFor,
  openOrderItems,
  openOrderPlace,
  openOrderStatusLabel,
} from "@/lib/admin/openOrdersList";

describe("Admin → Open orders helpers (reporting.md § Open orders list)", () => {
  it("names the order like the POS: token · label, label, else the number", () => {
    expect(openOrderPlace({ table_label: "T4", token_label: "", number: "ORD-1" })).toBe("T4");
    expect(openOrderPlace({ table_label: "Counter", token_label: "Token 23", number: "ORD-1" })).toBe(
      "Token 23 · Counter",
    );
    expect(openOrderPlace({ table_label: "", token_label: "Token 23", number: "ORD-1" })).toBe("Token 23");
    expect(openOrderPlace({ table_label: " ", token_label: "", number: "ORD-1" })).toBe("ORD-1");
  });

  it("lists items with plain quantities", () => {
    expect(
      openOrderItems([
        { name: "Tea", quantity: "2.000", status: "served" },
        { name: "Ghee rice", quantity: "0.500", status: "pending" },
      ]),
    ).toBe("2× Tea, 0.5× Ghee rice");
    expect(openOrderItems([])).toBe("");
  });

  it("says how long an order has been open and flags 2 hours or more", () => {
    const now = new Date("2026-10-30T12:00:00Z");
    expect(openFor("2026-10-30T11:56:30Z", now)).toBe("3 min");
    expect(openFor("2026-10-30T10:55:00Z", now)).toBe("1 h 05 min");
    expect(openFor("2026-10-28T09:00:00Z", now)).toBe("2 d 3 h");
    expect(openFor("2026-10-30T12:05:00Z", now)).toBe("0 min"); // clock skew: never negative
    expect(isLongOpen("2026-10-30T10:00:01Z", now)).toBe(false);
    expect(isLongOpen("2026-10-30T10:00:00Z", now)).toBe(true);
  });

  it("labels statuses in shop words", () => {
    expect(openOrderStatusLabel("open")).toBe("Not sent");
    expect(openOrderStatusLabel("in_kitchen")).toBe("In kitchen");
    expect(openOrderStatusLabel("something_new")).toBe("something new");
  });
});

describe("Audit log filters in the link (audit.md § Viewer)", () => {
  it("the Voids tile link opens today's voids", () => {
    const href = voidsAuditHref("2026-10-30", "2026-10-30");
    expect(href).toBe("/admin/audit?group=voids&from=2026-10-30&to=2026-10-30");
    expect(auditFiltersFromSearch(href.split("?")[1])).toEqual({
      from: "2026-10-30",
      to: "2026-10-30",
      action: VOIDS_GROUP,
      actor: "",
    });
  });

  it("keeps a plain action and staff, drops bad dates and unknown groups", () => {
    expect(auditFiltersFromSearch("?action=order&actor=u1&from=30-10-2026&group=nope")).toEqual({
      from: "",
      to: "",
      action: "order",
      actor: "u1",
    });
    expect(auditFiltersFromSearch("")).toEqual({ from: "", to: "", action: "", actor: "" });
  });

  it("sends the menu choice as group= or action=", () => {
    expect(auditActionParam(VOIDS_GROUP)).toEqual(["group", "voids"]);
    expect(auditActionParam("order.cancel")).toEqual(["action", "order.cancel"]);
    expect(auditActionParam("")).toBeNull();
  });
});
