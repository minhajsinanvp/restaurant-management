// Attendance report (docs/v2/types/staff-shifts.md § Attendance report): pure helpers and the
// CSV download behind Admin → Staff shifts → Attendance report (web/src/lib/attendanceReport.ts).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/admin/api";
import { clearSession, setSession } from "@/lib/admin/session";
import {
  datesBetween,
  dayChips,
  dayGrid,
  defaultReportRange,
  downloadAttendanceCsv,
  fallbackCsvName,
  fetchAttendanceReport,
  formatWorked,
  hhmmTo12h,
  inclusiveDays,
  isReportForbidden,
  mergeStaffOptions,
  periodText,
  rangeProblem,
  REPORT_MAX_DAYS,
  reportQuery,
  reportTotals,
  type AttendanceDay,
  type AttendanceReport,
  type AttendanceReportRow,
} from "@/lib/attendanceReport";

function day(over: Partial<AttendanceDay> = {}): AttendanceDay {
  return {
    first_in: "09:00",
    last_out: "17:30",
    worked_seconds: 30_600,
    shifts: 1,
    open: false,
    missed_out: false,
    sources: ["manual"],
    ...over,
  };
}

function row(over: Partial<AttendanceReportRow> = {}): AttendanceReportRow {
  return {
    user_id: "u1",
    username: "anu",
    role: "cashier",
    is_active: true,
    device_user_id: "7",
    days_present: 1,
    worked_seconds: 30_600,
    open_shifts: 0,
    missed_punches: 0,
    days: { "2026-10-02": day() },
    ...over,
  };
}

function report(over: Partial<AttendanceReport> = {}): AttendanceReport {
  return {
    from: "2026-10-01",
    to: "2026-10-03",
    timezone: "Asia/Kolkata",
    days: ["2026-10-01", "2026-10-02", "2026-10-03"],
    staff: [row()],
    totals: { staff_count: 1, days_present: 1, worked_seconds: 30_600 },
    ...over,
  };
}

describe("formatWorked", () => {
  it("shows hours and minutes like the Today tab", () => {
    expect(formatWorked(27_000)).toBe("7h 30m");
    expect(formatWorked(25_200)).toBe("7h 0m");
    expect(formatWorked(2_700)).toBe("45m");
  });

  it("rounds to the nearest minute and treats nothing as 0m", () => {
    expect(formatWorked(89)).toBe("1m");
    expect(formatWorked(29)).toBe("0m");
    expect(formatWorked(3_599)).toBe("1h 0m");
    expect(formatWorked(0)).toBe("0m");
    expect(formatWorked(-5)).toBe("0m");
    expect(formatWorked(null)).toBe("0m");
    expect(formatWorked(Number.NaN)).toBe("0m");
  });
});

describe("hhmmTo12h", () => {
  it("turns shop-local HH:MM into a 12-hour time", () => {
    expect(hhmmTo12h("09:05")).toBe("9:05 AM");
    expect(hhmmTo12h("00:30")).toBe("12:30 AM");
    expect(hhmmTo12h("12:00")).toBe("12:00 PM");
    expect(hhmmTo12h("23:59")).toBe("11:59 PM");
  });

  it("falls back for empty and leaves odd values alone", () => {
    expect(hhmmTo12h(null)).toBe("—");
    expect(hhmmTo12h("", "-")).toBe("-");
    expect(hhmmTo12h("late")).toBe("late");
    expect(hhmmTo12h("25:00")).toBe("25:00");
  });
});

describe("range limits", () => {
  it("counts both ends", () => {
    expect(inclusiveDays("2026-10-01", "2026-10-01")).toBe(1);
    expect(inclusiveDays("2026-10-01", "2026-10-31")).toBe(31);
    expect(inclusiveDays("2026-02-28", "2026-03-01")).toBe(2);
    expect(inclusiveDays("2026-02-31", "2026-03-01")).toBeNull();
  });

  it("allows a whole month and refuses more than 31 days with an explanation", () => {
    expect(rangeProblem({ from: "2026-10-01", to: "2026-10-31" })).toBeNull();
    expect(rangeProblem({ from: "2026-10-01", to: "2026-10-01" })).toBeNull();
    const long = rangeProblem({ from: "2026-09-01", to: "2026-10-27" });
    expect(long).toMatch(/57 days/);
    expect(long).toMatch(new RegExp(`up to ${REPORT_MAX_DAYS} days`));
    expect(rangeProblem({ from: "2026-10-01", to: "2026-11-01" })).toMatch(/32 days/);
  });

  it("refuses a missing or reversed range", () => {
    expect(rangeProblem({ from: "", to: "2026-10-01" })).toMatch(/start and an end/);
    expect(rangeProblem({ from: "2026-10-05", to: "2026-10-01" })).toMatch(/before the start/);
  });

  it("defaults to the 1st of this month through today", () => {
    expect(defaultReportRange("2026-10-27")).toEqual({ from: "2026-10-01", to: "2026-10-27" });
    expect(defaultReportRange("2026-11-01")).toEqual({ from: "2026-11-01", to: "2026-11-01" });
  });
});

describe("day grid", () => {
  it("lists every date and marks absent days", () => {
    const grid = dayGrid(report(), row());
    expect(grid.map((g) => g.date)).toEqual(["2026-10-01", "2026-10-02", "2026-10-03"]);
    expect(grid[0].day).toBeNull();
    expect(grid[1].day?.first_in).toBe("09:00");
    expect(grid[2].day).toBeNull();
  });

  it("builds the dates itself when the server sent none", () => {
    const grid = dayGrid(report({ days: [], from: "2026-10-30", to: "2026-11-01" }), row());
    expect(grid.map((g) => g.date)).toEqual(["2026-10-30", "2026-10-31", "2026-11-01"]);
  });

  it("datesBetween refuses bad ranges", () => {
    expect(datesBetween("2026-10-03", "2026-10-01")).toEqual([]);
    expect(datesBetween("nope", "2026-10-01")).toEqual([]);
  });

  it("chips say what happened that day", () => {
    expect(dayChips(day({ open: true, last_out: null, sources: ["biometric"] })).map((c) => c.label)).toEqual([
      "Still clocked in",
      "Fingerprint",
    ]);
    expect(dayChips(day({ missed_out: true, sources: ["manual", "biometric"], shifts: 2 })).map((c) => c.label)).toEqual([
      "Missed clock-out",
      "Fingerprint",
      "POS",
      "2 shifts",
    ]);
    expect(dayChips(day({ missed_out: true }))[0].tone).toBe("bad");
  });
});

describe("totals and pickers", () => {
  it("adds open shifts and missed clock-outs to the server totals", () => {
    const t = reportTotals(
      report({
        staff: [row({ open_shifts: 1, missed_punches: 2 }), row({ user_id: "u2", open_shifts: 0, missed_punches: 1 })],
        totals: { staff_count: 2, days_present: 5, worked_seconds: 90_000 },
      }),
    );
    expect(t).toEqual({ staffCount: 2, daysPresent: 5, workedSeconds: 90_000, openShifts: 1, missedPunches: 3 });
  });

  it("merges staff options by id, sorted by name", () => {
    const first = mergeStaffOptions([], [row({ user_id: "u2", username: "rafi" }), row()]);
    expect(first.map((o) => o.username)).toEqual(["anu", "rafi"]);
    const again = mergeStaffOptions(first, [row({ user_id: "u2", username: "rafi k" })]);
    expect(again).toEqual([
      { id: "u1", username: "anu" },
      { id: "u2", username: "rafi k" },
    ]);
  });

  it("writes the period without time zone maths", () => {
    expect(periodText("2026-10-01", "2026-10-27")).toBe("1 Oct – 27 Oct 2026");
    expect(periodText("2026-12-30", "2027-01-02")).toBe("30 Dec 2026 – 2 Jan 2027");
    expect(periodText("2026-10-05", "2026-10-05")).toBe("5 Oct 2026");
  });
});

describe("query and CSV", () => {
  it("builds the report query with optional staff, branch and export", () => {
    expect(reportQuery({ from: "2026-10-01", to: "2026-10-27" })).toBe("from=2026-10-01&to=2026-10-27");
    expect(reportQuery({ from: "2026-10-01", to: "2026-10-27", user: "u1", branch: "b1" }, "summary")).toBe(
      "from=2026-10-01&to=2026-10-27&user=u1&branch=b1&export=summary",
    );
    expect(reportQuery({ from: "2026-10-01", to: "2026-10-27", user: "", branch: "" }, "daily")).toBe(
      "from=2026-10-01&to=2026-10-27&export=daily",
    );
  });

  it("names the CSV like the server when it sends no filename", () => {
    expect(fallbackCsvName({ from: "2026-10-01", to: "2026-10-27" }, "daily")).toBe(
      "attendance-2026-10-01-to-2026-10-27.csv",
    );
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
  let createObjectURL: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    setSession("democafe", "tok-a", { id: "u1", email: "o@x.test", role: "owner" });
    // jsdom has no object URLs.
    createObjectURL = vi.fn(() => "blob:1");
    URL.createObjectURL = createObjectURL as unknown as typeof URL.createObjectURL;
    URL.revokeObjectURL = vi.fn() as unknown as typeof URL.revokeObjectURL;
  });

  afterEach(() => {
    clearSession();
    URL.createObjectURL = original.create;
    URL.revokeObjectURL = original.revoke;
  });

  it("fetches the report from /shifts/report/", async () => {
    const body = JSON.stringify({ ok: true, data: report(), meta: { request_id: "r1" } });
    const fetchMock = vi.fn().mockResolvedValue(new Response(body, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const data = await fetchAttendanceReport({ from: "2026-10-01", to: "2026-10-03", user: "u1" });
    expect(data.staff[0].username).toBe("anu");
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/shifts\/report\/\?from=2026-10-01&to=2026-10-03&user=u1$/);
  });

  it("downloads the CSV with the admin token and the server's filename", async () => {
    const clicked: HTMLAnchorElement[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this);
    });
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("﻿Date,Staff\n", {
        status: 200,
        headers: {
          "Content-Type": "text/csv; charset=utf-8",
          "Content-Disposition": 'attachment; filename="attendance-2026-10-01-to-2026-10-27-summary.csv"',
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const name = await downloadAttendanceCsv({ from: "2026-10-01", to: "2026-10-27" }, "summary");

    expect(name).toBe("attendance-2026-10-01-to-2026-10-27-summary.csv");
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/shifts\/report\/\?from=2026-10-01&to=2026-10-27&export=summary$/);
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Token tok-a");
    expect(headers["X-Tenant-Slug"]).toBe("democafe");
    expect(click).toHaveBeenCalledTimes(1);
    expect(clicked[0].download).toBe("attendance-2026-10-01-to-2026-10-27-summary.csv");
    expect(createObjectURL).toHaveBeenCalledTimes(1);
  });

  it("falls back to its own filename when the header is missing", async () => {
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response("a,b\n", { status: 200, headers: { "Content-Type": "text/csv" } })),
    );
    await expect(downloadAttendanceCsv({ from: "2026-10-01", to: "2026-10-02" }, "daily")).resolves.toBe(
      "attendance-2026-10-01-to-2026-10-02.csv",
    );
  });

  it("turns an error envelope into an ApiError with its Ref", async () => {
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
      code: "validation_error",
      requestId: "req-9",
      message: "Date range max 31 days (Ref: req-9)",
    });
  });
});
