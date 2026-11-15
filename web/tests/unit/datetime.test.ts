import { afterEach, describe, expect, it } from "vitest";

import {
  addDaysYmd,
  businessTodayDate,
  businessTodayYmd,
  formatBusinessDate,
  formatDateTime,
  formatTime,
  todayYmd,
} from "@/lib/datetime";
import { rememberTenantLocale, resetTenantLocaleCache } from "@/lib/tenantLocale";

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

describe("tenant timezone", () => {
  afterEach(() => {
    localStorage.clear();
    resetTenantLocaleCache();
  });

  it("formats in the shop's timezone once /tenant/me/ is known", () => {
    rememberTenantLocale({ timezone: "Asia/Kolkata", currency_code: "INR" });
    // 19:00 UTC = 00:30 IST next day.
    expect(formatTime("2026-03-05T19:00:00Z")).toMatch(/12:30/);
    expect(formatDateTime("2026-03-05T19:00:00Z")).toMatch(/\b6\b/);
  });

  it("lets the caller override the timezone", () => {
    rememberTenantLocale({ timezone: "Asia/Kolkata", currency_code: "INR" });
    expect(formatTime("2026-03-05T19:00:00Z", "—", { timeZone: "UTC" })).toMatch(/7:00/);
  });
});

describe("todayYmd", () => {
  // 00:30 IST on 6 Mar is still 5 Mar in UTC: the old toISOString() bug.
  const AFTER_MIDNIGHT_IST = new Date("2026-03-05T19:00:00Z");

  it("returns the shop-local calendar date, not the UTC one", () => {
    expect(todayYmd("Asia/Kolkata", AFTER_MIDNIGHT_IST)).toBe("2026-03-06");
    expect(todayYmd("UTC", AFTER_MIDNIGHT_IST)).toBe("2026-03-05");
    expect(todayYmd("America/New_York", AFTER_MIDNIGHT_IST)).toBe("2026-03-05");
  });

  it("defaults to the remembered shop timezone", () => {
    rememberTenantLocale({ timezone: "Asia/Kolkata", currency_code: "INR" });
    expect(todayYmd(undefined, AFTER_MIDNIGHT_IST)).toBe("2026-03-06");
    localStorage.clear();
    resetTenantLocaleCache();
  });

  it("falls back to the UTC date for an invalid timezone", () => {
    expect(todayYmd("Mars/Olympus", AFTER_MIDNIGHT_IST)).toBe("2026-03-05");
  });
});

describe("addDaysYmd", () => {
  it("does calendar arithmetic across month, year and leap-day boundaries", () => {
    expect(addDaysYmd("2026-10-13", -6)).toBe("2026-10-07");
    expect(addDaysYmd("2026-03-01", -1)).toBe("2026-02-28");
    expect(addDaysYmd("2028-03-01", -1)).toBe("2028-02-29");
    expect(addDaysYmd("2026-12-31", 1)).toBe("2027-01-01");
  });
});


describe("businessTodayYmd (business-day.md)", () => {
  afterEach(() => resetTenantLocaleCache());
  const at = (iso: string) => new Date(iso);

  it("00:30 IST is still last night with a 5 am day end", () => {
    // 2026-11-14 00:30 IST = 2026-11-13 19:00 UTC
    expect(businessTodayYmd("Asia/Kolkata", at("2026-11-13T19:00:00Z"), 5)).toBe("2026-11-13");
    expect(businessTodayYmd("Asia/Kolkata", at("2026-11-13T23:29:00Z"), 5)).toBe("2026-11-13"); // 04:59
    expect(businessTodayYmd("Asia/Kolkata", at("2026-11-13T23:30:00Z"), 5)).toBe("2026-11-14"); // 05:00
  });

  it("a midnight shop uses the calendar date", () => {
    expect(businessTodayYmd("Asia/Kolkata", at("2026-11-13T19:00:00Z"), 0)).toBe("2026-11-14");
  });

  it("reads the shop's hour from the cached tenant", () => {
    rememberTenantLocale({ timezone: "Asia/Kolkata", currency_code: "INR", day_end_hour: 2 });
    expect(businessTodayYmd(undefined, at("2026-11-13T20:00:00Z"))).toBe("2026-11-13"); // 01:30
    expect(businessTodayYmd(undefined, at("2026-11-13T21:00:00Z"))).toBe("2026-11-14"); // 02:30
    const d = businessTodayDate(at("2026-11-13T20:00:00Z"));
    expect([d.getFullYear(), d.getMonth() + 1, d.getDate()]).toEqual([2026, 11, 13]);
  });
});
