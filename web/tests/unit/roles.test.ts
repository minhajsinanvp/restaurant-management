import { describe, expect, it } from "vitest";

import { isKitchenRole, isManagerRole } from "@/lib/roles";

describe("isManagerRole", () => {
  it.each(["owner", "manager", " Owner ", "MANAGER"])("%j is a manager role", (r) => {
    expect(isManagerRole(r)).toBe(true);
  });

  it.each(["cashier", "waiter", "kitchen", "staff", "", null, undefined, "owners"])(
    "%j is not a manager role",
    (r) => {
      expect(isManagerRole(r)).toBe(false);
    },
  );
});

describe("isKitchenRole", () => {
  it("matches kitchen case-insensitively", () => {
    expect(isKitchenRole("kitchen")).toBe(true);
    expect(isKitchenRole(" Kitchen ")).toBe(true);
  });

  it("rejects other roles and empty values", () => {
    for (const r of ["owner", "manager", "cashier", "waiter", "staff", "", null, undefined]) {
      expect(isKitchenRole(r)).toBe(false);
    }
  });
});
