import { describe, expect, it } from "vitest";

import { formatBusinessDate, formatDateTime, formatTime } from "@/lib/datetime";

const ISO = "2026-03-05T15:07:00Z"; // 3:07 PM UTC
const UTC = { timeZone: "UTC" } as const;

describe("formatDateTime", () => {
  it("returns the fallback for empty input", () => {
    expect(formatDateTime(null)).toBe("—");
    expect(formatDateTime(undefined)).toBe("—");
    expect(formatDateTime("", "n/a")).toBe("n/a");
  });

  it("formats with a 12-hour clock and the date", () => {
    const out = formatDateTime(ISO, "—", UTC);
    expect(out).toMatch(/3:07/);
    expect(out).toMatch(/PM/i);
    expect(out).toMatch(/2026/);
    expect(out).not.toMatch(/15:07/);
  });

  it("forces hour12 even when the caller asks for 24h", () => {
    const out = formatDateTime(ISO, "—", { ...UTC, hour12: false });
    expect(out).toMatch(/PM/i);
    expect(out).not.toMatch(/15:07/);
  });

  it("drops options explicitly set to undefined", () => {
    const out = formatDateTime(ISO, "—", { ...UTC, year: undefined });
    expect(out).not.toMatch(/2026/);
    expect(out).toMatch(/3:07/);
  });

  it("does not throw on garbage input", () => {
    expect(() => formatDateTime("not-a-date")).not.toThrow();
  });
});

describe("formatTime", () => {
  it("returns the fallback for empty input", () => {
    expect(formatTime(null)).toBe("—");
    expect(formatTime("", "-")).toBe("-");
  });

  it("formats time only, 12-hour", () => {
    const out = formatTime(ISO, "—", UTC);
    expect(out).toMatch(/3:07/);
    expect(out).toMatch(/PM/i);
    expect(out).not.toMatch(/2026/);
  });

  it("formats midnight as 12 AM, not 0", () => {
    const out = formatTime("2026-03-05T00:30:00Z", "—", UTC);
    expect(out).toMatch(/12:30/);
    expect(out).toMatch(/AM/i);
  });
});

describe("formatBusinessDate", () => {
  it("formats a plain date without shifting the day", () => {
    const out = formatBusinessDate("2026-10-13");
    expect(out).toMatch(/13/);
    expect(out).toMatch(/Oct/);
    expect(out).toMatch(/2026/);
  });

  it("falls back for empty or unexpected input", () => {
    expect(formatBusinessDate("")).toBe("—");
    expect(formatBusinessDate("13/10/2026")).toBe("13/10/2026");
  });
});
