import { describe, expect, it } from "vitest";

import {
  actionWords,
  auditFiltersFromSearch,
  auditKindParams,
  VOIDS_KIND,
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

describe("Audit log filters in the link (audit.md § Viewer, § Shop viewer additions)", () => {
  it("the Voids tile link opens today's voids", () => {
    const href = voidsAuditHref("2026-10-30", "2026-10-30");
    expect(href).toBe("/admin/audit?group=voids&from=2026-10-30&to=2026-10-30");
    expect(auditFiltersFromSearch(href.split("?")[1])).toEqual({
      from: "2026-10-30",
      to: "2026-10-30",
      kind: VOIDS_KIND,
      action: "",
      actor: "",
    });
  });

  it("keeps an old plain action and staff, drops bad dates and unknown groups", () => {
    expect(auditFiltersFromSearch("?action=order&actor=u1&from=30-10-2026&group=nope")).toEqual({
      from: "",
      to: "",
      kind: "",
      action: "order",
      actor: "u1",
    });
    expect(auditFiltersFromSearch("")).toEqual({ from: "", to: "", kind: "", action: "", actor: "" });
  });

  it("reads a kind; a kind or the Voids group wins over an old action", () => {
    expect(auditFiltersFromSearch("?kind=money_lost&action=order").kind).toBe("money_lost");
    expect(auditFiltersFromSearch("?kind=money_lost&action=order").action).toBe("");
    expect(auditFiltersFromSearch("?group=voids&action=order.cancel")).toMatchObject({
      kind: VOIDS_KIND,
      action: "",
    });
    expect(auditFiltersFromSearch("?kind=voids").kind).toBe(VOIDS_KIND);
    expect(auditFiltersFromSearch("?kind=nope").kind).toBe("");
  });

  it("sends the Kind menu choice as group=voids, kind= or an old link's action=", () => {
    expect(auditKindParams({ kind: VOIDS_KIND, action: "" })).toEqual([["group", "voids"]]);
    expect(auditKindParams({ kind: "sign_in", action: "" })).toEqual([["kind", "sign_in"]]);
    expect(auditKindParams({ kind: "", action: "order.cancel" })).toEqual([["action", "order.cancel"]]);
    expect(auditKindParams({ kind: "", action: "" })).toEqual([]);
  });

  it("names an old link's action in words", () => {
    expect(actionWords("order.line.void")).toBe("Order line void");
    expect(actionWords("cash_drawer.open")).toBe("Cash drawer open");
    expect(actionWords("")).toBe("");
  });
});
