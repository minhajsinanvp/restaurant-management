// Attendance Day and Summary views (staff-shifts.md § Attendance day view): rows, status chips,
// punch expanders, day counts, date navigation, CSV and the person day grid.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AttendanceDayView } from "@/components/admin/attendance/AttendanceDayView";
import { AttendanceSummaryView } from "@/components/admin/attendance/AttendanceSummaryView";
import { clearSession, setSession } from "@/lib/admin/session";
import type { AttendanceDay, RawReport } from "@/lib/attendanceReport";
import { addDaysYmd, todayYmd } from "@/lib/datetime";

import { click, flush, mount, type Mounted } from "./renderHelpers";

function day(date: string, over: Partial<AttendanceDay> = {}): AttendanceDay {
  return {
    date,
    status: "absent",
    first_in: null,
    last_out: null,
    worked_seconds: 0,
    break_seconds: 0,
    total_seconds: null,
    shifts: 0,
    open: false,
    missed_out: false,
    sources: [],
    punches: [],
    entries: [],
    late_minutes: null,
    early_minutes: null,
    ...over,
  };
}

function present(date: string): AttendanceDay {
  return day(date, {
    status: "present",
    first_in: "09:02",
    last_out: "21:10",
    worked_seconds: 38_280,
    break_seconds: 5_400,
    total_seconds: 43_680,
    shifts: 2,
    sources: ["biometric", "manual"],
    punches: [
      { time: "09:02", kind: "in", source: "biometric", next_day: false },
      { time: "13:30", kind: "out", source: "manual", next_day: false },
      { time: "15:00", kind: "in", source: "biometric", next_day: false },
      { time: "21:10", kind: "out", source: "biometric", next_day: false },
    ],
    late_minutes: 12,
  });
}

/** A report for `from`..`to`: Nadish present, Ajmal still in, Riyas absent, Joiner not joined. */
function reportFor(from: string, to: string, today: string): RawReport {
  const dates: string[] = [];
  for (let d = from; d <= to; d = addDaysYmd(d, 1)) dates.push(d);
  const fill = (f: (date: string) => AttendanceDay) => Object.fromEntries(dates.map((d) => [d, f(d)]));
  return {
    from,
    to,
    today,
    timezone: "Asia/Kolkata",
    days: dates,
    rules: { work_start: "09:00", work_end: "18:00", late_grace_minutes: 5, half_day_minutes: 240 },
    staff: [
      {
        user_id: "u1",
        username: "Nadish",
        role: "waiter",
        work_start: "09:00",
        work_end: "18:00",
        days_present: dates.length,
        late_days: dates.length,
        worked_seconds: 38_280 * dates.length,
        break_seconds: 5_400 * dates.length,
        days: fill(present),
      },
      {
        user_id: "u2",
        username: "Ajmal",
        role: "cook",
        days_present: 1,
        days: fill((d) =>
          d === today
            ? day(d, {
                status: "still_in",
                open: true,
                first_in: "00:00",
                shifts: 1,
                sources: ["biometric"],
                punches: [{ time: "00:00", kind: "in", source: "biometric", next_day: false }],
              })
            : day(d),
        ),
      },
      { user_id: "u3", username: "Riyas", role: "cleaner", absent_days: dates.length, days: fill((d) => day(d)) },
      { user_id: "u4", username: "Joiner", role: "waiter", days: fill((d) => day(d, { status: "not_joined" })) },
    ],
  };
}

function ok(data: unknown) {
  return new Response(JSON.stringify({ ok: true, data, meta: { request_id: "r" } }), { status: 200 });
}

let view: Mounted | null = null;
let fetchMock: ReturnType<typeof vi.fn>;
const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };

beforeEach(() => {
  setSession("democafe", "tok-a", { id: "o1", email: "o@x.test", role: "owner" });
  const today = todayYmd();
  fetchMock = vi.fn((url: string) => {
    if (!url.includes("/shifts/report/")) return Promise.resolve(ok([]));
    if (url.includes("export=")) {
      return Promise.resolve(new Response("a,b\n", { status: 200, headers: { "Content-Type": "text/csv" } }));
    }
    const q = new URLSearchParams(url.split("?")[1]);
    const date = q.get("date");
    return Promise.resolve(ok(reportFor(date ?? q.get("from")!, date ?? q.get("to")!, today)));
  });
  vi.stubGlobal("fetch", fetchMock);
  URL.createObjectURL = vi.fn(() => "blob:1") as unknown as typeof URL.createObjectURL;
  URL.revokeObjectURL = vi.fn() as unknown as typeof URL.revokeObjectURL;
});

afterEach(() => {
  view?.unmount();
  view = null;
  clearSession();
  URL.createObjectURL = original.create;
  URL.revokeObjectURL = original.revoke;
});

async function settle() {
  for (let i = 0; i < 4; i++) await flush();
}

function reportCalls(): string[] {
  return (fetchMock.mock.calls as [string][]).map(([u]) => u).filter((u) => u.includes("/shifts/report/"));
}

function cells(tr: Element): string[] {
  return [...tr.querySelectorAll("th, td")].map((c) => c.textContent?.trim() ?? "");
}

describe("AttendanceDayView", () => {
  it("shows today's staff with times, hours and status, hiding people not joined yet", async () => {
    view = mount(AttendanceDayView, { enabled: true });
    await settle();
    const today = todayYmd();
    expect(reportCalls()[0]).toMatch(new RegExp(`\\?date=${today}$`));

    const rows = [...view.container.querySelectorAll(".att-table tbody tr")];
    expect(rows).toHaveLength(3);
    expect(cells(rows[0])).toEqual([
      "▸Nadish9 AM – 6 PM",
      "9:02 AM",
      "9:10 PM",
      "10h 38m",
      "1h 30m",
      "12h 8m",
      "PresentLate 12m",
    ]);
    expect(cells(rows[1])[0]).toBe("▸Ajmal");
    expect(cells(rows[1])[3]).toMatch(/so far$/);
    expect(cells(rows[1])[6]).toBe("Still in");
    expect(rows[2].getAttribute("data-status")).toBe("absent");
    expect(cells(rows[2])).toEqual(["▸Riyas", "—", "—", "—", "—", "—", "Absent"]);
    // No punches, but the row still opens: the owner can add a shift for an absent day.
    expect(rows[2].querySelector("button")!.getAttribute("aria-label")).toBe("Riyas: show shifts");

    expect(view.container.querySelector(".att-day-summary")!.textContent).toBe(
      "Present 1 · Half day 0 · Absent 1 · Still in 1 · Late 1",
    );
    expect(view.container.textContent).toMatch(/1 person who had not joined yet on this date is not shown/);
  });

  it("expands a row to every punch", async () => {
    view = mount(AttendanceDayView, { enabled: true });
    await settle();
    const btn = view.container.querySelector<HTMLButtonElement>(".att-table tbody tr button.att-expander")!;
    expect(btn.getAttribute("aria-expanded")).toBe("false");
    click(btn);
    expect(btn.getAttribute("aria-expanded")).toBe("true");
    const detail = view.container.querySelector(`#${btn.getAttribute("aria-controls")}`)!;
    expect([...detail.querySelectorAll("li")].map((li) => li.textContent)).toEqual([
      "9:02 AM in · Fingerprint",
      "1:30 PM out · POS",
      "3:00 PM in · Fingerprint",
      "9:10 PM out · Fingerprint",
    ]);
    click(btn);
    expect(view.container.querySelector(".att-detail")).toBeNull();
  });

  it("moves between days, never past today, and downloads that day's CSV", async () => {
    view = mount(AttendanceDayView, { enabled: true });
    await settle();
    const today = todayYmd();
    const next = view.container.querySelector<HTMLButtonElement>('button[aria-label="Next day"]')!;
    const todayBtn = [...view.container.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent === "Today")!;
    expect(next.disabled).toBe(true);
    expect(todayBtn.disabled).toBe(true);

    click(view.container.querySelector<HTMLButtonElement>('button[aria-label="Previous day"]')!);
    await settle();
    const yesterday = addDaysYmd(today, -1);
    expect(reportCalls().at(-1)).toMatch(new RegExp(`\\?date=${yesterday}$`));
    expect(next.disabled).toBe(false);
    expect(todayBtn.disabled).toBe(false);
    // Yesterday: Ajmal was absent, so no "so far".
    expect(view.container.textContent).not.toMatch(/so far/);

    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    click(view.container.querySelector<HTMLButtonElement>('button[aria-label="Download CSV"]')!);
    await settle();
    expect(reportCalls().at(-1)).toMatch(new RegExp(`\\?date=${yesterday}&export=daily$`));
    expect(view.container.textContent).toMatch(new RegExp(`Downloaded attendance-${yesterday}-to-${yesterday}\\.csv`));

    click(todayBtn);
    await settle();
    expect(reportCalls().at(-1)).toMatch(new RegExp(`\\?date=${today}$`));
  });

  it("shows the server error with its Ref", async () => {
    fetchMock.mockImplementation(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({ ok: false, error: { code: "forbidden", message: "Owner or manager only" }, meta: { request_id: "rq-3" } }),
          { status: 403 },
        ),
      ),
    );
    view = mount(AttendanceDayView, { enabled: true });
    await settle();
    expect(view.container.querySelector(".error")!.textContent).toMatch(/Owner or manager only \(Ref: rq-3\)/);
  });
});

describe("AttendanceSummaryView", () => {
  it("loads this month, shows per-staff counts and totals, and opens a person's days", async () => {
    view = mount(AttendanceSummaryView, { enabled: true });
    await settle();
    const today = todayYmd();
    expect(reportCalls()[0]).toMatch(new RegExp(`\\?from=${today.slice(0, 8)}01&to=${today}$`));
    const n = Number(today.slice(8));

    const rows = [...view.container.querySelectorAll(".att-summary-table tbody tr")];
    expect(rows.map((r) => r.querySelector("th")!.textContent)).toEqual([
      "▸Nadishwaiter · 9 AM – 6 PM",
      "▸Ajmalcook",
      "▸Riyascleaner",
      "▸Joinerwaiter",
    ]);
    expect(cells(rows[0]).slice(1)).toEqual([String(n), "0", "0", String(n), "0", expect.any(String), expect.any(String), "0"]);
    expect(cells(rows[2])[3]).toBe(String(n));
    const foot = cells(view.container.querySelector(".att-summary-table tfoot tr")!);
    expect(foot[0]).toBe("Total · 4 staff");
    expect(view.container.querySelector(".att-day-summary")!.textContent).toMatch(/^.+: Present \d+ · Half day 0 · Absent \d+/);

    const name = rows[0].querySelector<HTMLButtonElement>("button")!;
    click(name);
    await settle();
    expect(name.getAttribute("aria-expanded")).toBe("true");
    const days = view.container.querySelector("#att-sum-days")!;
    expect(days.querySelector("h2")!.textContent).toBe("Nadish · each day");
    expect(document.activeElement).toBe(days.querySelector("h2"));
    const dayRows = [...days.querySelectorAll("tbody tr")];
    expect(dayRows).toHaveLength(n);
    const firstBtn = dayRows[0].querySelector<HTMLButtonElement>("button.att-expander")!;
    click(firstBtn);
    expect(days.querySelectorAll(".att-detail li")).toHaveLength(4);

    click(name);
    await settle();
    expect(view.container.querySelector("#att-sum-days")).toBeNull();
  });
});
