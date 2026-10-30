import { describe, expect, it } from "vitest";

import {
  resetBlockedReason,
  resetDoneText,
  resetGroupsText,
  resetPlanLines,
  type OpsResetGroup,
  type OpsResetPreview,
} from "@/lib/admin/opsShopReset";

const GROUPS: OpsResetGroup[] = [
  { key: "bills", label: "Bills", count: 40 },
  { key: "orders", label: "Orders", count: 34 },
  { key: "credit_notes", label: "Credit notes", count: 0 },
  { key: "print_jobs", label: "Print jobs", count: 87 },
];

const PREVIEW: OpsResetPreview = { blocked: null, groups: GROUPS, staff_logins: 1, next_bill_no: 33 };
const EMPTY: OpsResetPreview = {
  blocked: null,
  groups: GROUPS.map((g) => ({ ...g, count: 0 })),
  staff_logins: 0,
  next_bill_no: null,
};

describe("resetGroupsText", () => {
  it("lists groups with rows, in server order", () => {
    expect(resetGroupsText(GROUPS)).toBe("Bills 40 · Orders 34 · Print jobs 87");
  });

  it("is empty when nothing is there", () => {
    expect(resetGroupsText(EMPTY.groups)).toBe("");
  });
});

describe("resetPlanLines", () => {
  it("adds the bill number restart", () => {
    expect(resetPlanLines(PREVIEW, false)).toEqual([
      "Bills: 40",
      "Orders: 34",
      "Print jobs: 87",
      "Bill number 33 starts again at 1",
    ]);
  });

  it("adds staff logins only when ticked", () => {
    expect(resetPlanLines(PREVIEW, true)).toContain("1 staff login (the owner stays)");
    expect(resetPlanLines({ ...PREVIEW, staff_logins: 3 }, true)).toContain(
      "3 staff logins (the owner stays)",
    );
  });

  it("skips a bill number that is already 1", () => {
    expect(resetPlanLines({ ...EMPTY, next_bill_no: 1 }, false)).toEqual([]);
  });
});

describe("resetBlockedReason", () => {
  it("waits for the preview", () => {
    expect(resetBlockedReason(null, false)).toBe("Loading…");
  });

  it("explains a shop that is not on trial", () => {
    expect(resetBlockedReason({ ...PREVIEW, blocked: "shop_not_trial" }, false)).toMatch(/Only a trial shop/);
  });

  it("blocks when there is nothing to reset", () => {
    expect(resetBlockedReason(EMPTY, false)).toMatch(/Nothing to reset/);
  });

  it("allows removing staff alone", () => {
    expect(resetBlockedReason({ ...EMPTY, staff_logins: 2 }, true)).toBeNull();
    expect(resetBlockedReason({ ...EMPTY, staff_logins: 2 }, false)).toMatch(/Nothing to reset/);
  });

  it("is null for a shop with test bills", () => {
    expect(resetBlockedReason(PREVIEW, false)).toBeNull();
  });
});

describe("resetDoneText", () => {
  it("sums up what went", () => {
    expect(
      resetDoneText({ groups: GROUPS, staff_removed: 1, stock_items_zeroed: 0, tables_freed: 0 }),
    ).toBe("Reset done. Deleted: Bills 40 · Orders 34 · Print jobs 87 · 1 staff login. Bill numbers start again at 1.");
  });

  it("says so when nothing was left", () => {
    expect(
      resetDoneText({ groups: EMPTY.groups, staff_removed: 0, stock_items_zeroed: 0, tables_freed: 0 }),
    ).toBe("Reset done. Deleted: nothing left to delete. Bill numbers start again at 1.");
  });
});
