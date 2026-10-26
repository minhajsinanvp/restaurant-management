// Attendance → Devices & setup: work hours in Rules and per-staff Shift times
// (biometric.md § Work hours).
import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RulesPanel } from "@/components/admin/attendance/RulesPanel";
import { StaffShiftTimesPanel } from "@/components/admin/attendance/StaffShiftTimesPanel";
import type { AttendanceSettings, AttendanceStaff } from "@/lib/attendance";

import { click, flush, mount, type Mounted } from "./renderHelpers";

const SETTINGS: AttendanceSettings = {
  double_tap_seconds: 120,
  max_shift_hours: 16,
  work_start: null,
  work_end: null,
  late_grace_minutes: 0,
  half_day_minutes: null,
};

function staff(over: Partial<AttendanceStaff> = {}): AttendanceStaff {
  return {
    id: "u1",
    username: "anu",
    role: "waiter",
    is_active: true,
    device_user_id: "7",
    consent_at: null,
    work_start: null,
    work_end: null,
    ...over,
  };
}

function setValue(el: HTMLInputElement, value: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function submit(form: HTMLFormElement) {
  act(() => {
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
}

let view: Mounted | null = null;
afterEach(() => {
  view?.unmount();
  view = null;
});

describe("RulesPanel work hours", () => {
  function render(onSave = vi.fn().mockResolvedValue({ ok: true })) {
    view = mount(RulesPanel, { rules: SETTINGS, error: null, canWrite: true, onSave });
    return { v: view, onSave };
  }

  it("saves the shop's work hours (half day typed in hours)", async () => {
    const { v, onSave } = render();
    const q = (id: string) => v.container.querySelector<HTMLInputElement>(`#${id}`)!;
    setValue(q("att-work-start"), "16:00");
    setValue(q("att-work-end"), "01:00");
    expect(v.container.textContent).toMatch(/End before start = ends next day\. This shift is 4 PM – 1 AM \(next day\)\./);
    setValue(q("att-late-grace"), "10");
    setValue(q("att-half-day"), "4.5");
    submit(q("att-work-start").closest("form")!);
    await flush();
    expect(onSave).toHaveBeenCalledWith(
      { work_start: "16:00", work_end: "01:00", late_grace_minutes: 10, half_day_minutes: 270 },
      "hours",
    );
  });

  it("refuses a start without an end", async () => {
    const { v, onSave } = render();
    setValue(v.container.querySelector<HTMLInputElement>("#att-work-start")!, "09:00");
    submit(v.container.querySelector<HTMLInputElement>("#att-work-start")!.closest("form")!);
    await flush();
    expect(onSave).not.toHaveBeenCalled();
    expect(v.container.querySelector('[role="alert"]')!.textContent).toMatch(/both a start and an end/);
  });

  it("keeps the punch rules a separate save", async () => {
    const { v, onSave } = render();
    setValue(v.container.querySelector<HTMLInputElement>("#att-double-tap")!, "60");
    submit(v.container.querySelector<HTMLInputElement>("#att-double-tap")!.closest("form")!);
    await flush();
    expect(onSave).toHaveBeenCalledWith({ double_tap_seconds: 60, max_shift_hours: 16 }, "rules");
  });
});

describe("StaffShiftTimesPanel", () => {
  it("shows who uses the shop's hours and saves own times", async () => {
    const onSave = vi.fn().mockResolvedValue({ ok: true });
    view = mount(StaffShiftTimesPanel, {
      staff: [staff(), staff({ id: "u2", username: "old", is_active: false })],
      error: null,
      shop: { work_start: "09:00", work_end: "18:00" },
      canWrite: true,
      onSave,
    });
    expect(view.container.textContent).toMatch(/Shop hours: 9 AM – 6 PM/);
    expect(view.container.textContent).not.toMatch(/old/);
    expect(view.container.querySelector('button[aria-label="Use shop default hours for anu"]')).toBeNull();

    setValue(view.container.querySelector<HTMLInputElement>("#att-own-start-u1")!, "22:00");
    setValue(view.container.querySelector<HTMLInputElement>("#att-own-end-u1")!, "06:00");
    expect(view.container.textContent).toMatch(/Ends next day/);
    submit(view.container.querySelector<HTMLFormElement>('form[aria-label="Shift times for anu"]')!);
    await flush();
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ id: "u1" }), { work_start: "22:00", work_end: "06:00" });
  });

  it("goes back to the shop default, and checks the pair first", async () => {
    const onSave = vi.fn().mockResolvedValue({ ok: true });
    view = mount(StaffShiftTimesPanel, {
      staff: [staff({ work_start: "10:00", work_end: "19:00" })],
      error: null,
      shop: { work_start: "09:00", work_end: "18:00" },
      canWrite: true,
      onSave,
    });
    expect(view.container.textContent).toMatch(/Own times: 10 AM – 7 PM/);
    click(view.container.querySelector<HTMLButtonElement>('button[aria-label="Use shop default hours for anu"]')!);
    await flush();
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ id: "u1" }), { work_start: null, work_end: null });

    setValue(view.container.querySelector<HTMLInputElement>("#att-own-end-u1")!, "10:00");
    submit(view.container.querySelector<HTMLFormElement>('form[aria-label="Shift times for anu"]')!);
    await flush();
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(view.container.querySelector('[role="alert"]')!.textContent).toMatch(/can't be the same/);
  });
});
