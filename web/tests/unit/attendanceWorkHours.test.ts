// Work hours (docs/v2/types/biometric.md § Work hours): validation, conversions, effective
// shift, settings read, page tab parsing and the API calls in web/src/lib/attendance.ts.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clearSession, setSession } from "@/lib/admin/session";
import {
  attendanceTabFromSearch,
  effectiveShift,
  endsNextDay,
  getRules,
  halfDayHoursText,
  halfDayMinutesFromHours,
  normalizeHHMM,
  readSettings,
  saveRules,
  setStaffHours,
  workHoursError,
  workTimesError,
} from "@/lib/attendance";

describe("time pairs", () => {
  it("normalises HH:MM", () => {
    expect(normalizeHHMM("9:00")).toBe("09:00");
    expect(normalizeHHMM(" 18:30 ")).toBe("18:30");
    expect(normalizeHHMM("18:30:00")).toBe("18:30");
    expect(normalizeHHMM("")).toBe("");
    expect(normalizeHHMM("noon")).toBe("noon");
  });

  it("accepts both empty or two different valid times", () => {
    expect(workTimesError("", "")).toBeNull();
    expect(workTimesError("09:00", "18:00")).toBeNull();
    expect(workTimesError("16:00", "01:00")).toBeNull();
    expect(workTimesError("9:00", "18:00")).toBeNull();
  });

  it("refuses half pairs, bad times and equal times", () => {
    expect(workTimesError("09:00", "")).toMatch(/both a start and an end/);
    expect(workTimesError("", "18:00")).toMatch(/both a start and an end/);
    expect(workTimesError("25:00", "18:00")).toMatch(/times like 09:00/);
    expect(workTimesError("09:60", "18:00")).toMatch(/times like 09:00/);
    expect(workTimesError("09:00", "09:00")).toMatch(/can't be the same/);
  });

  it("knows a night shift ends the next day", () => {
    expect(endsNextDay("16:00", "01:00")).toBe(true);
    expect(endsNextDay("09:00", "18:00")).toBe(false);
    expect(endsNextDay("", "01:00")).toBe(false);
  });
});

describe("work hours form", () => {
  const ok = { work_start: "09:00", work_end: "18:00", late_grace_minutes: 10, half_day_minutes: 240 };

  it("converts half-day hours to minutes and back", () => {
    expect(halfDayMinutesFromHours("4")).toBe(240);
    expect(halfDayMinutesFromHours("4.5")).toBe(270);
    expect(halfDayMinutesFromHours("")).toBeNull();
    expect(halfDayMinutesFromHours("abc")).toBeNaN();
    expect(halfDayHoursText(240)).toBe("4");
    expect(halfDayHoursText(270)).toBe("4.5");
    expect(halfDayHoursText(null)).toBe("");
  });

  it("checks the ranges the API enforces", () => {
    expect(workHoursError(ok)).toBeNull();
    expect(workHoursError({ ...ok, work_start: null, work_end: null, half_day_minutes: null })).toBeNull();
    expect(workHoursError({ ...ok, work_end: null })).toMatch(/both a start and an end/);
    expect(workHoursError({ ...ok, late_grace_minutes: 121 })).toMatch(/Late grace must be 0–120/);
    expect(workHoursError({ ...ok, late_grace_minutes: Number.NaN })).toMatch(/Late grace/);
    expect(workHoursError({ ...ok, half_day_minutes: 59 })).toMatch(/between 1 and 12 hours/);
    expect(workHoursError({ ...ok, half_day_minutes: 721 })).toMatch(/between 1 and 12 hours/);
    expect(workHoursError({ ...ok, half_day_minutes: Number.NaN })).toMatch(/Half day/);
  });

  it("uses own times, else the shop's", () => {
    const shop = { work_start: "09:00", work_end: "18:00" };
    expect(effectiveShift({ work_start: "10:00", work_end: "19:00" }, shop)).toEqual({ start: "10:00", end: "19:00", own: true });
    expect(effectiveShift({ work_start: null, work_end: null }, shop)).toEqual({ start: "09:00", end: "18:00", own: false });
    expect(effectiveShift({ work_start: null, work_end: null }, { work_start: null, work_end: null })).toBeNull();
    expect(effectiveShift({ work_start: null, work_end: null }, null)).toBeNull();
  });

  it("fills work hours an older API leaves out", () => {
    expect(readSettings({ double_tap_seconds: 120, max_shift_hours: 16 })).toEqual({
      double_tap_seconds: 120,
      max_shift_hours: 16,
      work_start: null,
      work_end: null,
      late_grace_minutes: 0,
      half_day_minutes: null,
    });
  });
});

describe("page tabs", () => {
  it("reads ?tab= and falls back to Day", () => {
    expect(attendanceTabFromSearch("")).toBe("day");
    expect(attendanceTabFromSearch("?tab=summary")).toBe("summary");
    expect(attendanceTabFromSearch("?tab=setup")).toBe("setup");
    expect(attendanceTabFromSearch("?tab=report")).toBe("day");
  });
});

describe("API calls", () => {
  beforeEach(() => setSession("democafe", "tok-a", { id: "o1", email: "o@x.test", role: "owner" }));
  afterEach(() => clearSession());

  function ok(data: unknown) {
    return new Response(JSON.stringify({ ok: true, data, meta: { request_id: "r" } }), { status: 200 });
  }

  it("PATCHes only the work-hours fields and reads the full settings back", async () => {
    const saved = { double_tap_seconds: 120, max_shift_hours: 16, work_start: "09:00", work_end: "18:00", late_grace_minutes: 10, half_day_minutes: 240 };
    const fetchMock = vi.fn().mockResolvedValueOnce(ok(saved)).mockResolvedValueOnce(ok(saved));
    vi.stubGlobal("fetch", fetchMock);
    const patch = { work_start: "09:00", work_end: "18:00", late_grace_minutes: 10, half_day_minutes: 240 };
    await expect(saveRules(patch)).resolves.toEqual(saved);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/biometric\/settings\/$/);
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(String(init.body))).toEqual(patch);
    await expect(getRules()).resolves.toEqual(saved);
  });

  it("PUTs a person's shift times (nulls = shop default)", async () => {
    const staff = { id: "u1", username: "anu", role: "waiter", is_active: true, device_user_id: "", consent_at: null, work_start: null, work_end: null };
    const fetchMock = vi.fn().mockResolvedValue(ok({ staff }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(setStaffHours("u1", { work_start: null, work_end: null })).resolves.toEqual(staff);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/biometric\/staff\/u1\/hours\/$/);
    expect(init.method).toBe("PUT");
    expect(JSON.parse(String(init.body))).toEqual({ work_start: null, work_end: null });
  });
});
