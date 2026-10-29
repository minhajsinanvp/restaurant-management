// Reports → Service speed helpers (docs/v2/types/service-speed.md § 5).
import { describe, expect, it } from "vitest";

import { busyHours, hourRange, minutesText, rushHour, slowestHour, speedDelta } from "@/lib/admin/serviceSpeed";

const hours = [
  { hour: 12, tables: 18, usual_minutes: 44 },
  { hour: 13, tables: 32, usual_minutes: 41 },
  { hour: 14, tables: 14, usual_minutes: 47 },
  { hour: 16, tables: 0, usual_minutes: null },
  { hour: 19, tables: 21, usual_minutes: 55 },
  { hour: 20, tables: 36, usual_minutes: 58 },
  { hour: 21, tables: 19, usual_minutes: 52 },
];

describe("service speed helpers", () => {
  it("minutesText rounds and shows hours past 60", () => {
    expect(minutesText(51.6)).toBe("52 min");
    expect(minutesText(108)).toBe("1 h 48 min");
    expect(minutesText(null)).toBe("—");
  });

  it("hourRange reads like a clock", () => {
    expect(hourRange(13)).toBe("1–2 pm");
    expect(hourRange(12)).toBe("12–1 pm");
    expect(hourRange(11)).toBe("11 am–12 pm");
    expect(hourRange(23)).toBe("11 pm–12 am");
  });

  it("fewer minutes than before is good", () => {
    expect(speedDelta(52, 58)).toEqual({ text: "↓ 6 min vs the previous period", good: true });
    expect(speedDelta(61, 57)).toEqual({ text: "↑ 4 min vs the previous period", good: false });
    expect(speedDelta(52, null)).toBeNull();
  });

  it("rush = the busiest hour in the window; slowest = the most minutes", () => {
    expect(rushHour(hours, 11, 16)?.hour).toBe(13);
    expect(rushHour(hours, 18, 24)?.hour).toBe(20);
    expect(rushHour(hours, 6, 10)).toBeNull();
    expect(slowestHour(hours)?.hour).toBe(20);
    expect(busyHours(hours).map((h) => h.hour)).toEqual([12, 13, 14, 19, 20, 21]);
  });
});
