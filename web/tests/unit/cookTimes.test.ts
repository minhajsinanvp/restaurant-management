// Menu cooking time (docs/v2/types/service-speed.md § 2 + § Superadmin cook times).
import { describe, expect, it } from "vitest";

import {
  cookMinutesError,
  cookMinutesInput,
  cookMinutesValue,
  cookTimeLabel,
  learnedLabel,
  sheetErrors,
} from "@/lib/admin/cookTimes";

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

describe("learnedLabel", () => {
  it("only when the shop's own time is known", () => {
    expect(learnedLabel({ learned_minutes: 14, learned_lines: 32 })).toBe("Learned 14 min (32 orders)");
    expect(learnedLabel({ learned_minutes: 7.5, learned_lines: 5 })).toBe("Learned 7.5 min (5 orders)");
    expect(learnedLabel({ learned_minutes: 9, learned_lines: 1 })).toBe("Learned 9 min (1 order)");
    expect(learnedLabel({ learned_minutes: null, learned_lines: 3 })).toBeNull();
  });
});

describe("cookMinutesInput", () => {
  it("blank for learn, the number otherwise", () => {
    expect(cookMinutesInput(null)).toBe("");
    expect(cookMinutesInput(undefined)).toBe("");
    expect(cookMinutesInput(12)).toBe("12");
  });
});
