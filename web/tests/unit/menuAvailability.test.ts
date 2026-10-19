import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/apiCore";
import {
  ITEM_UNAVAILABLE,
  applyAvailability,
  availabilityCounts,
  isUnavailable,
  matchesAvailability,
  unavailableItemId,
} from "@/lib/menuAvailability";

const menu = [
  { id: "a", name: "Biryani", is_available: true },
  { id: "b", name: "Porotta", is_available: false },
  { id: "c", name: "Tea" }, // older API / cached menu: no flag
];

describe("menu availability (item-availability.md)", () => {
  it("treats a missing flag as available", () => {
    expect(isUnavailable(menu[0])).toBe(false);
    expect(isUnavailable(menu[1])).toBe(true);
    expect(isUnavailable(menu[2])).toBe(false);
  });

  it("flips only the given ids and keeps untouched objects", () => {
    const next = applyAvailability(menu, ["a", "c"], false);
    expect(next.map(isUnavailable)).toEqual([true, true, true]);
    expect(next[1]).toBe(menu[1]);
    expect(menu[0].is_available).toBe(true); // no mutation
    const same = applyAvailability(menu, ["b"], false);
    expect(same[1]).toBe(menu[1]);
  });

  it("filters and counts", () => {
    expect(menu.filter((i) => matchesAvailability(i, "unavailable")).map((i) => i.id)).toEqual(["b"]);
    expect(menu.filter((i) => matchesAvailability(i, "available")).map((i) => i.id)).toEqual(["a", "c"]);
    expect(menu.filter((i) => matchesAvailability(i, "all"))).toHaveLength(3);
    expect(availabilityCounts(menu)).toEqual({ available: 2, unavailable: 1 });
    expect(availabilityCounts([])).toEqual({ available: 0, unavailable: 0 });
  });

  it("reads the item id from an item_unavailable error only", () => {
    const off = new ApiError(400, ITEM_UNAVAILABLE, "Biryani is not available right now.", null, { menu_item_id: "a" });
    expect(unavailableItemId(off)).toBe("a");
    expect(unavailableItemId(new ApiError(400, "order_error", "x", null, { menu_item_id: "a" }))).toBeNull();
    expect(unavailableItemId(new ApiError(400, ITEM_UNAVAILABLE, "x", null, null))).toBeNull();
    expect(unavailableItemId(new Error("x"))).toBeNull();
  });
});
