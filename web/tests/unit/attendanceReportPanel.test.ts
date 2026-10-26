// Admin → Staff shifts → Attendance report panel (staff-shifts.md § Attendance report):
// summary table, totals, day grid with absent days.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AttendanceReportPanel } from "@/components/admin/AttendanceReportPanel";
import { clearSession, setSession } from "@/lib/admin/session";
import type { AttendanceReport } from "@/lib/attendanceReport";

import { click, flush, mount, type Mounted } from "./renderHelpers";

const REPORT: AttendanceReport = {
  from: "2026-10-01",
  to: "2026-10-03",
  timezone: "Asia/Kolkata",
  days: ["2026-10-01", "2026-10-02", "2026-10-03"],
  staff: [
    {
      user_id: "u1",
      username: "anu",
      role: "cashier",
      is_active: true,
      device_user_id: "7",
      days_present: 2,
      worked_seconds: 27_000 + 3_600,
      open_shifts: 1,
      missed_punches: 0,
      days: {
        "2026-10-01": {
          first_in: "09:00",
          last_out: "16:30",
          worked_seconds: 27_000,
          shifts: 1,
          open: false,
          missed_out: false,
          sources: ["biometric"],
        },
        "2026-10-03": {
          first_in: "21:15",
          last_out: null,
          worked_seconds: 0,
          shifts: 1,
          open: true,
          missed_out: false,
          sources: ["manual"],
        },
      },
    },
    {
      user_id: "u2",
      username: "rafi",
      role: "waiter",
      is_active: false,
      device_user_id: "",
      days_present: 0,
      worked_seconds: 0,
      open_shifts: 0,
      missed_punches: 1,
      days: {},
    },
  ],
  totals: { staff_count: 2, days_present: 2, worked_seconds: 30_600 },
};

function ok(data: unknown) {
  return new Response(JSON.stringify({ ok: true, data, meta: { request_id: "r" } }), { status: 200 });
}

describe("AttendanceReportPanel", () => {
  let view: Mounted | null = null;
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    setSession("democafe", "tok-a", { id: "o1", email: "o@x.test", role: "owner" });
    fetchMock = vi.fn((url: string) =>
      Promise.resolve(url.includes("/shifts/report/") ? ok(REPORT) : ok([])),
    );
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    view?.unmount();
    view = null;
    clearSession();
  });

  async function render() {
    view = mount(AttendanceReportPanel, { enabled: true });
    await flush();
    await flush();
    return view;
  }

  it("loads this month by default and shows the summary with totals", async () => {
    const v = await render();
    const reportCall = (fetchMock.mock.calls as [string][]).find(([u]) => u.includes("/shifts/report/"));
    expect(reportCall?.[0]).toMatch(/from=\d{4}-\d{2}-01&to=\d{4}-\d{2}-\d{2}$/);

    const rows = [...v.container.querySelectorAll(".att-report-table tbody tr")].map((tr) =>
      [...tr.querySelectorAll("td")].map((td) => td.textContent?.trim()),
    );
    expect(rows).toEqual([
      ["anu", "cashier", "2", "8h 30m", "1", "0"],
      ["rafiinactive", "waiter", "0", "0m", "0", "1"],
    ]);
    const foot = [...v.container.querySelectorAll(".att-report-table tfoot td")].map((td) => td.textContent?.trim());
    expect(foot).toEqual(["Total · 2 staff", "", "2", "8h 30m", "1", "1"]);
    // Staff picker filled from the rows.
    const options = [...v.container.querySelectorAll<HTMLOptionElement>("#att-report-staff option")].map((o) => o.text);
    expect(options).toEqual(["Everyone", "anu", "rafi"]);
  });

  it("opens the day grid for a person, absent days greyed", async () => {
    const v = await render();
    const name = v.container.querySelector<HTMLButtonElement>(".att-report-name")!;
    expect(name.getAttribute("aria-expanded")).toBe("false");
    click(name);
    await flush();

    expect(name.getAttribute("aria-expanded")).toBe("true");
    const grid = v.container.querySelector("#att-report-days")!;
    expect(grid.querySelector("h2")!.textContent).toBe("anu · each day");
    const lines = [...grid.querySelectorAll("tbody tr")];
    expect(lines).toHaveLength(3);
    expect(lines[0].textContent).toMatch(/9:00 AM.*4:30 PM.*7h 30m.*Fingerprint/);
    expect(lines[1].className).toBe("is-absent");
    expect(lines[1].textContent).toMatch(/Absent/);
    expect(lines[2].textContent).toMatch(/9:15 PM.*—.*Still clocked in.*POS/);
    expect(document.activeElement).toBe(grid.querySelector("h2"));

    click(name);
    await flush();
    expect(v.container.querySelector("#att-report-days")).toBeNull();
  });

  it("shows the server error with its Ref", async () => {
    fetchMock.mockImplementation((url: string) =>
      Promise.resolve(
        url.includes("/shifts/report/")
          ? new Response(
              JSON.stringify({ ok: false, error: { code: "forbidden", message: "Owner or manager only" }, meta: { request_id: "rq-3" } }),
              { status: 403 },
            )
          : ok([]),
      ),
    );
    const v = await render();
    expect(v.container.querySelector(".error")!.textContent).toMatch(/Owner or manager only \(Ref: rq-3\)/);
  });
});
