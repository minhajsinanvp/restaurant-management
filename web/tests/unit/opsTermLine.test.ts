import { describe, expect, it } from "vitest";

import {
  addOneYearYmd,
  formatPlanDate,
  opsTermLine,
  paymentDueSoon,
  type OpsShop,
} from "@/lib/admin/opsShops";

const shop = (over: Partial<OpsShop>): OpsShop => ({
  id: "s1",
  slug: "mazak",
  name: "Mazak",
  status: "active",
  owner_email: null,
  owner_username: "mazak",
  days_left: null,
  trial_ends_at: null,
  created_at: "2026-10-24T06:00:00Z",
  active_since: "2026-10-30",
  paid_until: "2027-10-30",
  payment_due_in_days: 364,
  ...over,
});

describe("opsTermLine (ops-admin.md § Yearly plan)", () => {
  it("shows trial days only on a trial shop", () => {
    expect(opsTermLine(shop({ status: "trial", days_left: 10, paid_until: null }))).toEqual({
      text: "10d trial left",
      tone: "ok",
    });
    expect(opsTermLine(shop({ status: "trial", days_left: 2, paid_until: null })).tone).toBe("warn");
  });

  it("shows the next payment on an active shop, never trial days", () => {
    expect(opsTermLine(shop({ days_left: 10 }))).toEqual({ text: "Next payment 30 Oct 2027", tone: "ok" });
  });

  it("warns 30 days before and when overdue", () => {
    expect(opsTermLine(shop({ payment_due_in_days: 12 }))).toEqual({
      text: "Payment due in 12d · 30 Oct 2027",
      tone: "warn",
    });
    expect(opsTermLine(shop({ payment_due_in_days: 0 })).text).toBe("Payment due today · 30 Oct 2027");
    expect(opsTermLine(shop({ payment_due_in_days: -3 }))).toEqual({
      text: "Payment overdue 3d · was due 30 Oct 2027",
      tone: "off",
    });
  });

  it("asks for a date on an active shop without one", () => {
    expect(opsTermLine(shop({ paid_until: null, payment_due_in_days: null })).text).toBe(
      "Set next payment date",
    );
  });

  it("says when an expired trial ended", () => {
    expect(
      opsTermLine(
        shop({ status: "expired", paid_until: null, payment_due_in_days: null, trial_ends_at: "2026-10-27T10:00:00Z" }),
      ),
    ).toEqual({ text: "Trial ended 27 Oct 2026", tone: "off" });
    expect(
      opsTermLine(shop({ status: "suspended", paid_until: null, payment_due_in_days: null, trial_ends_at: "2099-01-01T00:00:00Z" })),
    ).toEqual({ text: "No paid year", tone: "off" });
  });
});

describe("yearly plan helpers", () => {
  it("adds a year, 29 Feb → 28 Feb", () => {
    expect(addOneYearYmd("2026-10-30")).toBe("2027-10-30");
    expect(addOneYearYmd("2028-02-29")).toBe("2029-02-28");
  });

  it("formats a plan date without shifting the day", () => {
    expect(formatPlanDate("2027-10-30")).toBe("30 Oct 2027");
  });

  it("counts payments due within 30 days or overdue", () => {
    expect(paymentDueSoon(shop({ payment_due_in_days: 30 }))).toBe(true);
    expect(paymentDueSoon(shop({ payment_due_in_days: -5 }))).toBe(true);
    expect(paymentDueSoon(shop({ payment_due_in_days: 31 }))).toBe(false);
    expect(paymentDueSoon(shop({ status: "trial", payment_due_in_days: 5 }))).toBe(false);
  });
});
