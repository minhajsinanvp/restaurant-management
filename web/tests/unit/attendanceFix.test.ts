// Attendance fixes and staff requests (staff-shifts.md § Staff app attendance, requests and admin
// fixes): texts and form checks, Day view Add / Edit / Remove / Put back, the Requests tab, and the
// superadmin "attendance in staff app" switch.
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AttendanceDayView } from "@/components/admin/attendance/AttendanceDayView";
import { AttendanceRequestsView } from "@/components/admin/attendance/AttendanceRequestsView";
import { OpsPosScreen } from "@/components/admin/OpsPosScreen";
import { clearOpsSession, setOpsSession } from "@/lib/admin/ops-session";
import { clearSession, setSession } from "@/lib/admin/session";
import {
  entryLine,
  outIsNextDay,
  reasonProblem,
  requestSpanText,
  shortDate,
  spanText,
  timesProblem,
  type AttendanceRequestRow,
} from "@/lib/attendanceFix";
import { normalizeDay, sourceLabel, type DayEntry } from "@/lib/attendanceReport";
import { addDaysYmd, todayYmd } from "@/lib/datetime";

import { click, flush, mount, type Mounted } from "./renderHelpers";

const entry = (over: Partial<DayEntry> = {}): DayEntry => ({
  id: "s1",
  in: "09:02",
  out: "13:30",
  out_next_day: false,
  source: "biometric",
  open: false,
  missed_out: false,
  edited: false,
  ...over,
});

describe("texts", () => {
  it("labels every source", () => {
    expect(["manual", "biometric", "admin", "request"].map((s) => sourceLabel(s as never))).toEqual([
      "POS",
      "Fingerprint",
      "Added by admin",
      "Request",
    ]);
  });

  it("writes a shift line for open, missed and edited shifts", () => {
    expect(entryLine(entry())).toBe("9:02 AM – 1:30 PM · Fingerprint");
    expect(entryLine(entry({ out: null, open: true, source: "manual" }))).toBe("9:02 AM – still in · POS");
    expect(entryLine(entry({ out: null, missed_out: true }))).toBe("9:02 AM – missed clock-out · Fingerprint");
    expect(entryLine(entry({ in: "22:00", out: "02:00", out_next_day: true, source: "admin", edited: true }))).toBe(
      "10:00 PM – 2:00 AM (next day) · Added by admin · edited",
    );
  });

  it("writes request dates and spans", () => {
    expect(shortDate("2026-10-29")).toBe("Thu 29 Oct");
    expect(spanText("10:00", "19:00")).toBe("10:00 AM – 7:00 PM");
    expect(requestSpanText({ date: "2026-10-29", in_time: "22:00", out_time: "02:00", out_next_day: true })).toBe(
      "Thu 29 Oct · 10:00 PM – 2:00 AM (next day)",
    );
  });

  it("keeps entries from the server and drops broken ones", () => {
    const day = normalizeDay({ entries: [entry(), { id: 5 } as never] }, "2026-10-30", "2026-10-31");
    expect(day.entries).toEqual([entry()]);
    expect(normalizeDay({}, "2026-10-30", "2026-10-31").entries).toEqual([]);
  });
});

describe("form checks", () => {
  const today = "2026-10-31";
  const t = (over: Partial<{ date: string; in_time: string; out_time: string; stillIn: boolean }> = {}) => ({
    date: "2026-10-30",
    in_time: "09:00",
    out_time: "18:00",
    stillIn: false,
    ...over,
  });

  it("asks for a reason", () => {
    expect(reasonProblem(" ab ")).toMatch(/at least 3/);
    expect(reasonProblem("Machine was off")).toBeNull();
  });

  it("checks times like the server", () => {
    expect(timesProblem(t(), today, "15:00")).toBeNull();
    expect(timesProblem(t({ date: "2026-11-01" }), today, "15:00")).toMatch(/future/);
    expect(timesProblem(t({ in_time: "" }), today, "15:00")).toMatch(/in time/);
    expect(timesProblem(t({ out_time: "" }), today, "15:00")).toMatch(/out time/);
    expect(timesProblem(t({ out_time: "09:00" }), today, "15:00")).toMatch(/same time/);
    expect(timesProblem(t({ in_time: "22:00", out_time: "02:00" }), today, "15:00")).toBeNull(); // night shift
    expect(timesProblem(t({ date: today, out_time: "16:00" }), today, "15:00")).toMatch(/later than now/);
    expect(timesProblem(t({ date: today, in_time: "10:00", out_time: "02:00" }), today, "15:00")).toMatch(/later than now/);
    expect(timesProblem(t({ stillIn: true }), today, "15:00")).toMatch(/Only today/);
    expect(timesProblem(t({ date: today, stillIn: true, out_time: "" }), today, "15:00")).toBeNull();
    expect(outIsNextDay("22:00", "02:00")).toBe(true);
    expect(outIsNextDay("09:00", "18:00")).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// Screens
// ---------------------------------------------------------------------------

function ok(data: unknown, meta: Record<string, unknown> = {}) {
  return new Response(JSON.stringify({ ok: true, data, meta: { request_id: "r", ...meta } }), { status: 200 });
}

function fail(status: number, code: string, message: string) {
  return new Response(JSON.stringify({ ok: false, error: { code, message } }), { status });
}

function setValue(el: HTMLInputElement | HTMLSelectElement, value: string) {
  act(() => {
    const proto = el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(el, value);
    el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
  });
}

function submit(form: HTMLFormElement) {
  act(() => {
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
}

async function settle() {
  for (let i = 0; i < 5; i++) await flush();
}

let view: Mounted | null = null;
let fetchMock: ReturnType<typeof vi.fn>;

afterEach(() => {
  view?.unmount();
  view = null;
  clearSession();
  clearOpsSession();
  vi.unstubAllGlobals();
});

function calls(method?: string): { url: string; method: string; body: Record<string, unknown> }[] {
  return (fetchMock.mock.calls as [string, RequestInit?][])
    .map(([url, init]) => ({
      url,
      method: init?.method ?? "GET",
      body: init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {},
    }))
    .filter((c) => !method || c.method === method);
}

describe("Day view fixes", () => {
  const today = todayYmd();
  const yesterday = addDaysYmd(today, -1);

  function report(date: string) {
    return {
      from: date,
      to: date,
      today,
      timezone: "Asia/Kolkata",
      days: [date],
      rules: { work_start: null, work_end: null, late_grace_minutes: 0, half_day_minutes: null },
      staff: [
        {
          user_id: "u1",
          username: "Nadish",
          role: "waiter",
          days: {
            [date]: {
              status: "present",
              first_in: "09:02",
              last_out: "13:30",
              worked_seconds: 16_080,
              shifts: 1,
              sources: ["biometric"],
              punches: [
                { time: "09:02", kind: "in", source: "biometric", next_day: false },
                { time: "13:30", kind: "out", source: "biometric", next_day: false },
              ],
              entries: [entry()],
            },
          },
        },
        { user_id: "u3", username: "Riyas", role: "cleaner", days: { [date]: { status: "absent" } } },
      ],
    };
  }

  beforeEach(() => {
    setSession("democafe", "tok-a", { id: "o1", email: "o@x.test", role: "owner" });
    fetchMock = vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (url.includes("/shifts/report/")) {
        const q = new URLSearchParams(url.split("?")[1]);
        return Promise.resolve(ok(report(q.get("date")!)));
      }
      if (url.includes("removed=1")) {
        return Promise.resolve(
          ok([
            {
              id: "gone1",
              user: "u1",
              user_username: "Nadish",
              clocked_in_at: `${today}T03:30:00Z`,
              clocked_out_at: `${today}T03:31:00Z`,
              source: "biometric",
              removed_at: `${today}T05:00:00Z`,
              remove_reason: "Tapped twice",
              removed_by_username: "owner",
            },
          ]),
        );
      }
      if (method !== "GET") return Promise.resolve(ok({ id: "new" }));
      return Promise.resolve(ok([]));
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  function openRow(name: string) {
    const btn = [...view!.container.querySelectorAll<HTMLButtonElement>("button.att-expander")].find((b) =>
      b.textContent?.includes(name),
    )!;
    click(btn);
  }

  function button(text: string, root: ParentNode = view!.container): HTMLButtonElement {
    const found = [...root.querySelectorAll<HTMLButtonElement>("button")].find(
      (b) => b.textContent?.trim() === text || b.getAttribute("aria-label") === text,
    );
    if (!found) throw new Error(`no button ${text}`);
    return found;
  }

  it("removes a shift with a reason, then reloads", async () => {
    view = mount(AttendanceDayView, { enabled: true });
    await settle();
    openRow("Nadish");
    expect(view.container.querySelector(".att-fix-list")!.textContent).toContain("9:02 AM – 1:30 PM · Fingerprint");
    click(button("Remove shift: Nadish 9:02 AM – 1:30 PM · Fingerprint"));
    const form = view.container.querySelector<HTMLFormElement>(".att-fix-form")!;
    submit(form);
    expect(form.querySelector('[role="alert"]')!.textContent).toMatch(/reason/);
    expect(calls("POST")).toHaveLength(0);

    setValue(form.querySelector<HTMLInputElement>("#att-fix-reason")!, "Tapped twice");
    submit(form);
    await settle();
    expect(calls("POST")).toEqual([
      expect.objectContaining({ url: expect.stringContaining("/shifts/s1/remove/"), body: { reason: "Tapped twice" } }),
    ]);
    expect(view.container.querySelector(".att-fix-form")).toBeNull();
    expect(view.container.querySelector(".att-toast")!.textContent).toMatch(/Removed Nadish’s shift/);
    expect(calls("GET").filter((c) => c.url.includes("/shifts/report/")).length).toBeGreaterThan(1);
  });

  it("changes times and sends date, in, out and reason", async () => {
    view = mount(AttendanceDayView, { enabled: true });
    await settle();
    openRow("Nadish");
    click(button("Edit"));
    const form = view.container.querySelector<HTMLFormElement>(".att-fix-form")!;
    expect(form.querySelector<HTMLInputElement>("#att-fix-in")!.value).toBe("09:02");
    setValue(form.querySelector<HTMLInputElement>("#att-fix-date")!, yesterday);
    setValue(form.querySelector<HTMLInputElement>("#att-fix-out")!, "18:00");
    setValue(form.querySelector<HTMLInputElement>("#att-fix-reason")!, "Forgot to punch out");
    submit(form);
    await settle();
    expect(calls("PATCH")).toEqual([
      expect.objectContaining({
        url: expect.stringContaining("/shifts/s1/"),
        body: { date: yesterday, in_time: "09:02", out_time: "18:00", reason: "Forgot to punch out" },
      }),
    ]);
  });

  it("adds a shift for an absent person and shows the server's clash", async () => {
    view = mount(AttendanceDayView, { enabled: true });
    await settle();
    openRow("Riyas");
    expect(view.container.querySelector(".att-detail")!.textContent).toContain("No shifts this day.");
    click(button("Add a shift for Riyas"));
    const form = view.container.querySelector<HTMLFormElement>(".att-fix-form")!;
    expect(form.querySelector<HTMLSelectElement>("#att-fix-staff")!.value).toBe("u3");
    fetchMock.mockImplementationOnce(() =>
      Promise.resolve(fail(409, "shift_overlap", "Clashes with Riyas's shift 30 Oct 08:00–12:00")),
    );
    setValue(form.querySelector<HTMLInputElement>("#att-fix-date")!, yesterday);
    setValue(form.querySelector<HTMLInputElement>("#att-fix-in")!, "10:00");
    setValue(form.querySelector<HTMLInputElement>("#att-fix-out")!, "19:00");
    setValue(form.querySelector<HTMLInputElement>("#att-fix-reason")!, "Machine was off");
    submit(form);
    await settle();
    expect(calls("POST")[0].body).toEqual({
      date: yesterday,
      in_time: "10:00",
      out_time: "19:00",
      reason: "Machine was off",
      user: "u3",
    });
    expect(form.querySelector('[role="alert"]')!.textContent).toMatch(/Clashes with Riyas/);
  });

  it("lists removed shifts and puts one back", async () => {
    view = mount(AttendanceDayView, { enabled: true });
    await settle();
    const removed = view.container.querySelector(".att-removed")!;
    expect(removed.querySelector("summary")!.textContent).toBe("Removed on this day (1)");
    expect(removed.textContent).toContain("Removed by owner: Tapped twice");
    click(button("Put back", removed));
    await settle();
    expect(calls("POST")).toEqual([expect.objectContaining({ url: expect.stringContaining("/shifts/gone1/restore/") })]);
    expect(view.container.querySelector(".att-toast")!.textContent).toMatch(/Put back Nadish’s shift/);
  });
});

describe("Requests tab", () => {
  const row = (over: Partial<AttendanceRequestRow> = {}): AttendanceRequestRow => ({
    id: "r1",
    user_id: "u1",
    username: "waiter1",
    role: "waiter",
    kind: "add",
    status: "waiting",
    date: "2026-10-29",
    in_time: "10:00",
    out_time: "19:00",
    out_next_day: false,
    shift_id: null,
    reason: "Machine was off",
    created_at: "2026-10-31T05:00:00Z",
    decided_by_name: null,
    decided_at: null,
    decision_note: "",
    ...over,
  });

  beforeEach(() => {
    setSession("democafe", "tok-a", { id: "o1", email: "o@x.test", role: "owner" });
    fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if ((init?.method ?? "GET") !== "GET") return Promise.resolve(ok(row({ status: "approved" })));
      if (url.includes("status=waiting")) {
        return Promise.resolve(ok([row(), row({ id: "r2", kind: "remove", username: "cook2" })], { waiting: 2 }));
      }
      return Promise.resolve(
        ok([row({ status: "rejected", decided_by_name: "owner", decision_note: "No" })], { waiting: 0 }),
      );
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  it("shows waiting requests, approves with a note and reports the count", async () => {
    const counts: number[] = [];
    view = mount(AttendanceRequestsView, { enabled: true, onWaitingChange: (n: number) => counts.push(n) });
    await settle();
    const cards = [...view.container.querySelectorAll(".att-request")];
    expect(cards).toHaveLength(2);
    expect(cards[0].textContent).toContain("Add missed shift");
    expect(cards[0].textContent).toContain("Thu 29 Oct · 10:00 AM – 7:00 PM");
    expect(cards[1].textContent).toContain("Remove wrong shift");
    expect(counts).toEqual([2]);

    setValue(cards[0].querySelector<HTMLInputElement>("input")!, "OK this once");
    click([...cards[0].querySelectorAll("button")].find((b) => b.textContent === "Approve")!);
    await settle();
    expect(calls("POST")).toEqual([
      expect.objectContaining({ url: expect.stringContaining("/shifts/requests/r1/approve/"), body: { note: "OK this once" } }),
    ]);
    expect(view.container.querySelector(".att-toast")!.textContent).toMatch(/Approved\. waiter1’s shift/);
  });

  it("turns one down and filters to past ones", async () => {
    view = mount(AttendanceRequestsView, { enabled: true });
    await settle();
    const card = view.container.querySelector(".att-request")!;
    click([...card.querySelectorAll("button")].find((b) => b.textContent === "Turn down")!);
    await settle();
    expect(calls("POST")[0].url).toContain("/shifts/requests/r1/reject/");

    click([...view.container.querySelectorAll("button")].find((b) => b.textContent === "Turned down")!);
    await settle();
    expect(calls("GET").at(-1)!.url).toContain("status=rejected");
    const past = view.container.querySelector(".att-request")!;
    expect(past.textContent).toContain("Turned down by owner");
    expect(past.querySelector("input")).toBeNull();
  });
});

describe("Superadmin POS screen switch", () => {
  beforeEach(() => {
    setOpsSession("ops-t0ken", { id: "u1", email: "ops@meelmate.test" } as never);
    fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      if (init?.method === "PATCH") {
        return Promise.resolve(ok({ pos_top_sellers: true, ...JSON.parse(String(init.body)) }));
      }
      return Promise.resolve(ok({ pos_top_sellers: true, staff_app_attendance: false }));
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  it("saves only the attendance switch when only it changed", async () => {
    view = mount(OpsPosScreen, { shopId: "t1" });
    await settle();
    const radios = [...view.container.querySelectorAll<HTMLInputElement>('input[type="radio"]')];
    expect(radios).toHaveLength(4);
    expect(view.container.textContent).toContain("Attendance in the staff phone app");
    const show = radios.find((r) => r.closest("label")!.textContent!.startsWith("Show attendance"))!;
    expect(show.checked).toBe(false);
    click(show);
    click([...view.container.querySelectorAll("button")].find((b) => b.textContent?.includes("Save POS screen"))!);
    await settle();
    expect(calls("PATCH")).toEqual([
      expect.objectContaining({ url: expect.stringContaining("/ops/tenants/t1/pos-screen/"), body: { staff_app_attendance: true } }),
    ]);
    expect(view.container.textContent).toContain("Staff see Attendance in the phone app");
  });
});
