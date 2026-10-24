import { describe, expect, it } from "vitest";

import {
  customRangeText,
  dayLabel,
  matchPreset,
  monthWeeks,
  orderedRange,
  parseIsoDate,
  RANGE_PRESETS,
  rangeLabel,
  startOfWeek,
} from "@/lib/dateRange";

// Saturday 24 Oct 2026, mid-afternoon (presets ignore the time).
const today = new Date(2026, 9, 24, 15, 30);
const preset = (key: string) => RANGE_PRESETS.find((p) => p.key === key)!.range(today);

describe("date range presets", () => {
  it("today, yesterday, weeks start on Monday", () => {
    expect(preset("today")).toEqual({ from: "2026-10-24", to: "2026-10-24" });
    expect(preset("yesterday")).toEqual({ from: "2026-10-23", to: "2026-10-23" });
    expect(preset("this_week")).toEqual({ from: "2026-10-19", to: "2026-10-24" });
    expect(preset("last_week")).toEqual({ from: "2026-10-12", to: "2026-10-18" });
    expect(preset("last_7")).toEqual({ from: "2026-10-18", to: "2026-10-24" });
    expect(preset("last_30")).toEqual({ from: "2026-09-25", to: "2026-10-24" });
    expect(preset("all")).toEqual({ from: "", to: "" });
  });

  it("months, including across a year end", () => {
    expect(preset("this_month")).toEqual({ from: "2026-10-01", to: "2026-10-24" });
    expect(preset("last_month")).toEqual({ from: "2026-09-01", to: "2026-09-30" });
    const jan = new Date(2027, 0, 5);
    expect(RANGE_PRESETS.find((p) => p.key === "last_month")!.range(jan)).toEqual({
      from: "2026-12-01",
      to: "2026-12-31",
    });
  });

  it("Sunday belongs to the week that started the Monday before", () => {
    expect(startOfWeek(new Date(2026, 9, 25)).getDate()).toBe(19);
    expect(startOfWeek(new Date(2026, 9, 19)).getDate()).toBe(19);
  });
});

describe("labels", () => {
  it("names a preset, else prints the dates", () => {
    expect(rangeLabel({ from: "2026-10-24", to: "2026-10-24" }, today)).toBe("Today");
    expect(rangeLabel({ from: "", to: "" }, today)).toBe("All dates");
    expect(matchPreset({ from: "2026-10-01", to: "2026-10-24" }, today)).toBe("this_month");
    expect(rangeLabel({ from: "2026-10-12", to: "2026-10-16" }, today)).toBe("12–16 Oct 2026");
    expect(customRangeText({ from: "2026-09-28", to: "2026-10-04" })).toBe("28 Sep – 4 Oct 2026");
    expect(customRangeText({ from: "2025-12-30", to: "2026-01-02" })).toBe("30 Dec 2025 – 2 Jan 2026");
    expect(customRangeText({ from: "2026-10-05", to: "2026-10-05" })).toBe("5 Oct 2026");
    expect(customRangeText({ from: "2026-10-05", to: "" })).toBe("From 5 Oct 2026");
  });

  it("orders two picked days and rejects bad dates", () => {
    expect(orderedRange("2026-10-20", "2026-10-02")).toEqual({ from: "2026-10-02", to: "2026-10-20" });
    expect(parseIsoDate("2026-02-30")).toBeNull();
    expect(parseIsoDate("2026-02-28")?.getDate()).toBe(28);
  });
});

describe("month grid", () => {
  it("Monday-first weeks with padding", () => {
    const weeks = monthWeeks(2026, 9); // October 2026 starts on a Thursday
    expect(weeks[0].slice(0, 3)).toEqual([null, null, null]);
    expect(weeks[0][3]?.getDate()).toBe(1);
    expect(weeks.every((w) => w.length === 7)).toBe(true);
    expect(weeks.flat().filter(Boolean)).toHaveLength(31);
  });
});

describe("single day", () => {
  it("names today / yesterday / tomorrow, else prints the date", () => {
    expect(dayLabel("2026-10-24", today)).toBe("Today");
    expect(dayLabel("2026-10-23", today)).toBe("Yesterday");
    expect(dayLabel("2026-10-25", today)).toBe("Tomorrow");
    expect(dayLabel("2026-11-02", today)).toBe("2 Nov 2026");
    expect(dayLabel("", today)).toBe("Pick a date");
  });
});

