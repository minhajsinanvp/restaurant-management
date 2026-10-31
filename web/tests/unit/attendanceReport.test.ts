// Attendance table (docs/v2/types/staff-shifts.md § Attendance report + § Attendance day view):
// pure helpers and API calls in web/src/lib/attendanceReport.ts.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/admin/api";
import { clearSession, setSession } from "@/lib/admin/session";
import {
  compactTime,
  datesBetween,
  dayChips,
  dayCounts,
  dayCountsText,
  dayGrid,
  dayRowLabel,
  dayTableRows,
  defaultReportRange,
  downloadAttendanceCsv,
  durationCell,
  fallbackCsvName,
  fetchAttendanceReport,
  formatWorked,
  hhmmTo12h,
  hhmmToMinutes,
  inclusiveDays,
  isQuietStatus,
  isReportForbidden,
  mergeStaffOptions,
  minutesText,
  normalizeDay,
  normalizeReport,
  periodText,
  punchLine,
  rangeProblem,
  rangeTotalsText,
  REPORT_MAX_DAYS,
  reportQuery,
  runningWorkedSeconds,
  shiftText,
  shopNowHHMM,
  statusLabel,
  statusTone,
  type AttendanceDay,
  type AttendanceReportRow,
  type RawReport,
} from "@/lib/attendanceReport";

function day(over: Partial<AttendanceDay> = {}): AttendanceDay {
  return {
    date: "2026-10-27",
    status: "present",
    first_in: "09:02",
    last_out: "21:10",
    worked_seconds: 38_280,
    break_seconds: 5_400,
    total_seconds: 43_680,
    shifts: 2,
    open: false,
    missed_out: false,
    sources: ["biometric"],
    punches: [
      { time: "09:02", kind: "in", source: "biometric", next_day: false },
      { time: "13:30", kind: "out", source: "biometric", next_day: false },
      { time: "15:00", kind: "in", source: "manual", next_day: false },
      { time: "21:10", kind: "out", source: "biometric", next_day: false },
    ],
    entries: [],
    late_minutes: null,
    early_minutes: null,
    ...over,
  };
}

function row(days: Record<string, AttendanceDay>, over: Partial<AttendanceReportRow> = {}): AttendanceReportRow {
  return {
    user_id: "u1",
    username: "nadish",
    role: "waiter",
    is_active: true,
    device_user_id: "7",
    work_start: "09:00",
    work_end: "18:00",
    days_present: 1,
    half_days: 0,
    absent_days: 0,
    late_days: 0,
    early_days: 0,
    worked_seconds: 38_280,
    break_seconds: 5_400,
    open_shifts: 0,
    missed_punches: 0,
    days,
    ...over,
  };
}

describe("hours and times", () => {
  it("formats durations like the Today tab, and blanks empty cells", () => {
    expect(formatWorked(38_280)).toBe("10h 38m");
    expect(formatWorked(2_700)).toBe("45m");
    expect(formatWorked(89)).toBe("1m");
    expect(formatWorked(-5)).toBe("0m");
    expect(formatWorked(null)).toBe("0m");
    expect(durationCell(5_400)).toBe("1h 30m");
    expect(durationCell(0)).toBe("—");
    expect(durationCell(0, false)).toBe("0m");
    expect(durationCell(null)).toBe("—");
  });

  it("writes late / early minutes", () => {
    expect(minutesText(12)).toBe("12m");
    expect(minutesText(60)).toBe("1h 0m");
    expect(minutesText(80)).toBe("1h 20m");
  });

  it("turns shop-local HH:MM into 12-hour text", () => {
    expect(hhmmTo12h("09:05")).toBe("9:05 AM");
    expect(hhmmTo12h("00:30")).toBe("12:30 AM");
    expect(hhmmTo12h("12:00")).toBe("12:00 PM");
    expect(hhmmTo12h(null)).toBe("—");
    expect(hhmmTo12h("25:00")).toBe("25:00");
    expect(compactTime("09:00")).toBe("9 AM");
    expect(compactTime("09:30")).toBe("9:30 AM");
  });

  it("shows shift times short, with the night-shift hint when asked", () => {
    expect(shiftText("09:00", "18:00")).toBe("9 AM – 6 PM");
    expect(shiftText("16:00", "01:00", true)).toBe("4 PM – 1 AM (next day)");
    expect(shiftText("16:00", "01:00")).toBe("4 PM – 1 AM");
    expect(shiftText(null, "18:00")).toBe("");
  });

  it("reads HH:MM as minutes and the shop clock", () => {
    expect(hhmmToMinutes("09:15")).toBe(555);
    expect(hhmmToMinutes("24:00")).toBeNull();
    expect(shopNowHHMM("Asia/Kolkata", new Date("2026-10-27T03:45:00Z"))).toBe("09:15");
    expect(shopNowHHMM("UTC", new Date("2026-10-27T23:05:00Z"))).toBe("23:05");
  });
});

describe("status and chips", () => {
  it("names every status in plain words with its colour", () => {
    expect(statusLabel("present")).toBe("Present");
    expect(statusLabel("half_day")).toBe("Half day");
    expect(statusLabel("still_in")).toBe("Still in");
    expect(statusLabel("absent")).toBe("Absent");
    expect(statusLabel("not_in")).toBe("Not in yet");
    expect(statusLabel("upcoming")).toBe("Upcoming");
    expect(statusLabel("not_joined")).toBe("Not joined");
    expect(statusTone("present")).toBe("ok");
    expect(statusTone("half_day")).toBe("warn");
    expect(statusTone("still_in")).toBe("info");
    expect(statusTone("absent")).toBe("bad");
    expect(statusTone("not_in")).toBe("muted");
    expect(statusTone("not_joined")).toBe("faint");
    expect(isQuietStatus("upcoming")).toBe(true);
    expect(isQuietStatus("absent")).toBe(false);
  });

  it("adds late, early and missed clock-out chips", () => {
    expect(dayChips(day({ late_minutes: 12, early_minutes: 20 })).map((c) => c.label)).toEqual([
      "Present",
      "Late 12m",
      "Early 20m",
    ]);
    expect(dayChips(day({ late_minutes: 0, early_minutes: null, missed_out: true })).map((c) => c.label)).toEqual([
      "Present",
      "Missed clock-out",
    ]);
    expect(dayChips(day({ status: "absent" }))[0]).toEqual({ label: "Absent", tone: "bad" });
  });

  it("writes each punch with its source and the next-day mark", () => {
    expect(punchLine({ time: "09:02", kind: "in", source: "biometric", next_day: false })).toBe(
      "9:02 AM in · Fingerprint",
    );
    expect(punchLine({ time: "13:30", kind: "out", source: "manual", next_day: false })).toBe("1:30 PM out · POS");
    expect(punchLine({ time: "01:10", kind: "out", source: "biometric", next_day: true })).toBe(
      "1:10 AM out · Fingerprint (next day)",
    );
  });
});

describe("running time for someone still in", () => {
  const stillIn = day({
    status: "still_in",
    open: true,
    last_out: null,
    total_seconds: null,
    worked_seconds: 0,
    punches: [{ time: "09:15", kind: "in", source: "biometric", next_day: false }],
  });

  it("adds now − last clock-in to the closed time, today only", () => {
    expect(runningWorkedSeconds(stillIn, "2026-10-27", "13:30")).toBe(15_300);
    expect(runningWorkedSeconds({ ...stillIn, worked_seconds: 3_600 }, "2026-10-27", "13:30")).toBe(18_900);
    expect(runningWorkedSeconds(stillIn, "2026-10-28", "13:30")).toBeNull();
    expect(runningWorkedSeconds(stillIn, "2026-10-27", "09:00")).toBeNull();
    expect(runningWorkedSeconds(day(), "2026-10-27", "22:00")).toBeNull();
  });
});

describe("counts", () => {
  const rows = [
    row({ "2026-10-27": day({ late_minutes: 12 }) }),
    row({ "2026-10-27": day({ status: "still_in", open: true, missed_out: false }) }, { user_id: "u2" }),
    row({ "2026-10-27": day({ status: "absent", punches: [], first_in: null }) }, { user_id: "u3" }),
    row({ "2026-10-27": day({ status: "half_day", late_minutes: 5, missed_out: true }) }, { user_id: "u4" }),
    row({ "2026-10-27": day({ status: "not_joined", punches: [] }) }, { user_id: "u5" }),
  ];

  it("counts one date across staff", () => {
    const c = dayCounts(rows, "2026-10-27");
    expect(c).toEqual({ present: 1, halfDay: 1, absent: 1, stillIn: 1, notIn: 0, late: 2, missedOut: 1 });
    expect(dayCountsText(c)).toBe("Present 1 · Half day 1 · Absent 1 · Still in 1 · Late 2 · Missed clock-out 1");
    expect(dayCountsText({ ...c, missedOut: 0, notIn: 3 })).toBe(
      "Present 1 · Half day 1 · Absent 1 · Still in 1 · Late 2 · Not in yet 3",
    );
  });

  it("leaves people not expected that day out of the day table", () => {
    const { shown, hidden } = dayTableRows(rows, "2026-10-27");
    expect(shown.map((r) => r.user_id)).toEqual(["u1", "u2", "u3", "u4"]);
    expect(hidden).toBe(1);
  });

  it("writes the range totals line", () => {
    expect(
      rangeTotalsText({
        staff_count: 3,
        days_present: 24,
        worked_seconds: 903_600,
        half_days: 1,
        absent_days: 2,
        late_days: 3,
        early_days: 0,
        missed_punches: 1,
        break_seconds: 0,
      }),
    ).toBe("Present 24 · Half day 1 · Absent 2 · Late 3 · Hours 251h 0m · Missed outs 1");
  });
});

describe("normalising", () => {
  it("fills a v1 day (no status) from its shifts and the date", () => {
    expect(normalizeDay({ first_in: "09:00", shifts: 1, open: true }, "2026-10-27", "2026-10-27").status).toBe("still_in");
    expect(normalizeDay({ first_in: "09:00", shifts: 1 }, "2026-10-26", "2026-10-27").status).toBe("present");
    expect(normalizeDay(undefined, "2026-10-26", "2026-10-27").status).toBe("absent");
    expect(normalizeDay(undefined, "2026-10-27", "2026-10-27").status).toBe("not_in");
    expect(normalizeDay(undefined, "2026-10-28", "2026-10-27").status).toBe("upcoming");
    const d = normalizeDay(undefined, "2026-10-26", "2026-10-27");
    expect(d).toMatchObject({ first_in: null, punches: [], total_seconds: null, late_minutes: null, break_seconds: 0 });
  });

  it("keeps a v2 day as sent", () => {
    const v2 = day({ status: "half_day", late_minutes: 7 });
    expect(normalizeDay(v2, v2.date, "2026-10-28")).toEqual(v2);
  });

  it("gives every staff member every date, and totals when the server sent none", () => {
    const raw: RawReport = {
      from: "2026-10-26",
      to: "2026-10-27",
      today: "2026-10-27",
      staff: [{ user_id: "u1", username: "anu", days: { "2026-10-26": { first_in: "09:00", shifts: 1, worked_seconds: 3_600 } } }],
    };
    const rep = normalizeReport(raw);
    expect(rep.days).toEqual(["2026-10-26", "2026-10-27"]);
    expect(Object.keys(rep.staff[0].days)).toEqual(["2026-10-26", "2026-10-27"]);
    expect(rep.staff[0].days["2026-10-27"].status).toBe("not_in");
    expect(rep.staff[0].days_present).toBe(1);
    expect(rep.staff[0].work_start).toBeNull();
    expect(rep.rules).toEqual({ work_start: null, work_end: null, late_grace_minutes: 0, half_day_minutes: null });
    expect(rep.totals).toMatchObject({ staff_count: 1, days_present: 1, absent_days: 0 });
  });

  it("keeps the server's rules, totals and today", () => {
    const rep = normalizeReport({
      from: "2026-10-27",
      to: "2026-10-27",
      today: "2026-10-27",
      days: ["2026-10-27"],
      rules: { work_start: "09:00", work_end: "18:00", late_grace_minutes: 10, half_day_minutes: 240 },
      staff: [],
      totals: { staff_count: 0, days_present: 0, worked_seconds: 0, absent_days: 4 },
    });
    expect(rep.rules.late_grace_minutes).toBe(10);
    expect(rep.totals.absent_days).toBe(4);
    expect(rep.today).toBe("2026-10-27");
  });
});

describe("ranges and dates", () => {
  it("counts both ends and refuses more than 31 days with an explanation", () => {
    expect(inclusiveDays("2026-10-01", "2026-10-31")).toBe(31);
    expect(inclusiveDays("2026-02-31", "2026-03-01")).toBeNull();
    expect(rangeProblem({ from: "2026-10-01", to: "2026-10-31" })).toBeNull();
    expect(rangeProblem({ from: "2026-10-01", to: "2026-11-01" })).toMatch(new RegExp(`32 days.*up to ${REPORT_MAX_DAYS}`));
    expect(rangeProblem({ from: "", to: "2026-10-01" })).toMatch(/start and an end/);
    expect(rangeProblem({ from: "2026-10-05", to: "2026-10-01" })).toMatch(/before the start/);
  });

  it("defaults to the 1st of this month through today", () => {
    expect(defaultReportRange("2026-10-27")).toEqual({ from: "2026-10-01", to: "2026-10-27" });
  });

  it("lists dates and labels them", () => {
    expect(datesBetween("2026-10-30", "2026-11-01")).toEqual(["2026-10-30", "2026-10-31", "2026-11-01"]);
    expect(datesBetween("2026-10-03", "2026-10-01")).toEqual([]);
    expect(periodText("2026-10-01", "2026-10-27")).toBe("1 Oct – 27 Oct 2026");
    expect(periodText("2026-12-30", "2027-01-02")).toBe("30 Dec 2026 – 2 Jan 2027");
    expect(periodText("2026-10-27", "2026-10-27")).toBe("27 Oct 2026");
    expect(dayRowLabel("2026-10-27")).toBe("Tue, 27 Oct");
  });

  it("builds a person's day grid in date order", () => {
    const r = row({ "2026-10-27": day(), "2026-10-26": day({ date: "2026-10-26", status: "absent" }) });
    expect(dayGrid({ days: ["2026-10-26", "2026-10-27"] }, r).map((g) => [g.date, g.day.status])).toEqual([
      ["2026-10-26", "absent"],
      ["2026-10-27", "present"],
    ]);
  });

  it("merges staff options by id, sorted by name", () => {
    const opts = mergeStaffOptions([{ id: "u2", username: "rafi" }], [row({}), row({}, { user_id: "u2", username: "rafi k" })]);
    expect(opts).toEqual([
      { id: "u1", username: "nadish" },
      { id: "u2", username: "rafi k" },
    ]);
  });
});

describe("query and CSV names", () => {
  it("uses ?date= for a day and from/to for a range", () => {
    expect(reportQuery({ date: "2026-10-27" })).toBe("date=2026-10-27");
    expect(reportQuery({ date: "2026-10-27", user: "u1" }, "daily")).toBe("date=2026-10-27&user=u1&export=daily");
    expect(reportQuery({ from: "2026-10-01", to: "2026-10-27", branch: "b1" }, "summary")).toBe(
      "from=2026-10-01&to=2026-10-27&branch=b1&export=summary",
    );
    expect(reportQuery({ from: "2026-10-01", to: "2026-10-27", user: "", branch: "" })).toBe(
      "from=2026-10-01&to=2026-10-27",
    );
  });

  it("names the CSV like the server when it sends no filename", () => {
    expect(fallbackCsvName({ date: "2026-10-27" }, "daily")).toBe("attendance-2026-10-27-to-2026-10-27.csv");
    expect(fallbackCsvName({ from: "2026-10-01", to: "2026-10-27" }, "summary")).toBe(
      "attendance-2026-10-01-to-2026-10-27-summary.csv",
    );
  });

  it("knows the owner/manager-only refusal", () => {
    expect(isReportForbidden(new ApiError(403, "forbidden", "no"))).toBe(true);
    expect(isReportForbidden(new ApiError(400, "validation_error", "no"))).toBe(false);
  });
});

describe("API calls", () => {
  const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };

  beforeEach(() => {
    setSession("democafe", "tok-a", { id: "u1", email: "o@x.test", role: "owner" });
    URL.createObjectURL = vi.fn(() => "blob:1") as unknown as typeof URL.createObjectURL;
    URL.revokeObjectURL = vi.fn() as unknown as typeof URL.revokeObjectURL;
  });

  afterEach(() => {
    clearSession();
    URL.createObjectURL = original.create;
    URL.revokeObjectURL = original.revoke;
  });

  it("fetches the day view with ?date= and normalises it", async () => {
    const body = JSON.stringify({
      ok: true,
      data: { from: "2026-10-27", to: "2026-10-27", today: "2026-10-27", staff: [{ user_id: "u1", username: "anu" }] },
      meta: { request_id: "r1" },
    });
    const fetchMock = vi.fn().mockResolvedValue(new Response(body, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const rep = await fetchAttendanceReport({ date: "2026-10-27" });
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/shifts\/report\/\?date=2026-10-27$/);
    expect(rep.staff[0].days["2026-10-27"].status).toBe("not_in");
  });

  it("downloads the day's CSV with the admin token", async () => {
    const clicked: HTMLAnchorElement[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this);
    });
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("﻿Date,Staff\n", { status: 200, headers: { "Content-Type": "text/csv; charset=utf-8" } }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const name = await downloadAttendanceCsv({ date: "2026-10-27", user: "u1" }, "daily");
    expect(name).toBe("attendance-2026-10-27-to-2026-10-27.csv");
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\?date=2026-10-27&user=u1&export=daily$/);
    expect((init.headers as Record<string, string>).Authorization).toBe("Token tok-a");
    expect(clicked[0].download).toBe(name);
  });

  it("prefers the server's filename and keeps error Refs", async () => {
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        new Response("a\n", {
          status: 200,
          headers: { "Content-Type": "text/csv", "Content-Disposition": 'attachment; filename="x-summary.csv"' },
        }),
      ),
    );
    await expect(downloadAttendanceCsv({ from: "2026-10-01", to: "2026-10-27" }, "summary")).resolves.toBe("x-summary.csv");

    const body = JSON.stringify({
      ok: false,
      error: { code: "validation_error", message: "Date range max 31 days" },
      meta: { request_id: "req-9" },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(body, { status: 400, headers: { "Content-Type": "application/json" } })),
    );
    await expect(downloadAttendanceCsv({ from: "2026-09-01", to: "2026-10-27" }, "daily")).rejects.toMatchObject({
      status: 400,
      requestId: "req-9",
      message: "Date range max 31 days (Ref: req-9)",
    });
  });
});
