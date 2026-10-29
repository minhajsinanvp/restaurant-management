// Menu cooking time (docs/v2/types/service-speed.md § 2).
import { describe, expect, it } from "vitest";

import { cookMinutesError, cookMinutesValue, cookTimeLabel, sheetErrors } from "@/lib/admin/cookTimes";

describe("cook minutes field", () => {
  it("blank learns from sales; whole minutes 1–180 only", () => {
    expect(cookMinutesError("")).toBeNull();
    expect(cookMinutesValue(" ")).toBeNull();
    expect(cookMinutesError("12")).toBeNull();
    expect(cookMinutesValue("12")).toBe(12);
    expect(cookMinutesError("0")).toBe("Between 1 and 180 minutes");
    expect(cookMinutesError("181")).toBe("Between 1 and 180 minutes");
    expect(cookMinutesError("7.5")).toBe("Whole minutes, e.g. 12");
  });
});

describe("cookTimeLabel", () => {
  it("off, learned, set, unknown", () => {
    expect(cookTimeLabel({ cooking_time: false, normal_minutes: 12, normal_source: "set" })).toBe("No cooking time");
    expect(cookTimeLabel({ cooking_time: true, normal_minutes: 14.4, normal_source: "learned" })).toBe("~14.4 min (learned)");
    expect(cookTimeLabel({ cooking_time: true, normal_minutes: 12, normal_source: "set" })).toBe("12 min (set)");
    expect(cookTimeLabel({ normal_minutes: null, normal_source: null })).toBe("Learns from sales");
  });
});

describe("sheetErrors", () => {
  it("reads row errors from the details, list or {errors}", () => {
    expect(sheetErrors([{ row: 5, message: "Minutes must be 1–180" }])).toEqual([{ row: 5, message: "Minutes must be 1–180" }]);
    expect(sheetErrors({ errors: [{ row: "7", message: "No item with this name" }, { row: 8 }] })).toEqual([
      { row: 7, message: "No item with this name" },
    ]);
    expect(sheetErrors(null)).toEqual([]);
  });
});
