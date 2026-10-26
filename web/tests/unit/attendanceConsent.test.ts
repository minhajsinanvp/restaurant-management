// Staff fingerprint consent (DPDP) — docs/v2/types/biometric.md § Staff consent.
// Pure helpers in web/src/lib/attendance.ts and the consent flow of StaffDeviceIdsPanel.
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { StaffDeviceIdsPanel, type SaveDeviceIdResult } from "@/components/admin/attendance/StaffDeviceIdsPanel";
import { ApiError } from "@/lib/admin/api";
import { clearSession, setSession } from "@/lib/admin/session";
import {
  consentDateText,
  consentSentence,
  consentState,
  consentTickNeeded,
  consentToast,
  isConsentRequired,
  setStaffDeviceId,
  staffDeviceIdBody,
  withdrawOffered,
  type AttendanceStaff,
  type StaffDeviceIdBody,
} from "@/lib/attendance";

import { click, flush, mount, type Mounted } from "./renderHelpers";

function member(over: Partial<AttendanceStaff> = {}): AttendanceStaff {
  return {
    id: "u1",
    username: "anu",
    role: "cashier",
    is_active: true,
    device_user_id: "",
    consent_at: null,
    work_start: null,
    work_end: null,
    ...over,
  };
}

const GIVEN = "2026-10-27T04:30:00Z";

describe("consent helpers", () => {
  it("says what the staff member agreed to", () => {
    expect(consentSentence("Anu")).toBe(
      "Anu agreed to use their fingerprint for attendance. The fingerprint stays on the device; MeelMate never gets it.",
    );
    expect(consentSentence("  ")).toMatch(/^This staff member agreed/);
  });

  it("knows the three consent states", () => {
    expect(consentState(member())).toBe("none");
    expect(consentState(member({ device_user_id: "7" }))).toBe("missing");
    expect(consentState(member({ device_user_id: "7", consent_at: GIVEN }))).toBe("given");
    // Consent kept after the ID was cleared (withdraw not ticked).
    expect(consentState(member({ consent_at: GIVEN }))).toBe("given");
  });

  it("asks for the tick only for a new ID without consent", () => {
    expect(consentTickNeeded(member(), "7")).toBe(true);
    expect(consentTickNeeded(member(), " ")).toBe(false);
    expect(consentTickNeeded(member({ device_user_id: "7" }), "7")).toBe(false);
    expect(consentTickNeeded(member({ device_user_id: "7" }), "8")).toBe(true);
    expect(consentTickNeeded(member({ consent_at: GIVEN }), "7")).toBe(false);
  });

  it("offers withdraw only when clearing an ID of someone with consent", () => {
    expect(withdrawOffered(member({ device_user_id: "7", consent_at: GIVEN }), "")).toBe(true);
    expect(withdrawOffered(member({ device_user_id: "7", consent_at: GIVEN }), "7")).toBe(false);
    expect(withdrawOffered(member({ device_user_id: "7" }), "")).toBe(false);
    expect(withdrawOffered(member({ consent_at: GIVEN }), "")).toBe(false);
  });

  it("builds the PUT body per the contract table", () => {
    expect(staffDeviceIdBody(member(), " 7 ", { consent: true })).toEqual({ device_user_id: "7", consent: true });
    expect(staffDeviceIdBody(member(), "7")).toEqual({ device_user_id: "7" });
    expect(staffDeviceIdBody(member({ consent_at: GIVEN }), "7", { consent: true })).toEqual({ device_user_id: "7" });
    expect(staffDeviceIdBody(member({ device_user_id: "7", consent_at: GIVEN }), "", { withdraw: true })).toEqual({
      device_user_id: "",
      consent: false,
    });
    expect(staffDeviceIdBody(member({ device_user_id: "7", consent_at: GIVEN }), "")).toEqual({ device_user_id: "" });
    expect(staffDeviceIdBody(member({ device_user_id: "7" }), "", { withdraw: true })).toEqual({ device_user_id: "" });
  });

  it("formats the consent date in the shop zone", () => {
    expect(consentDateText("2026-10-26T20:00:00Z", "Asia/Kolkata")).toBe("27 Oct 2026");
    expect(consentDateText("2026-10-26T20:00:00Z", "UTC")).toBe("26 Oct 2026");
    expect(consentDateText(null)).toBe("");
    expect(consentDateText("nope")).toBe("");
  });

  it("toasts consent changes", () => {
    expect(consentToast("anu", { device_user_id: "7", consent: true })).toBe("Consent recorded for anu.");
    expect(consentToast("anu", { device_user_id: "", consent: false })).toBe("Consent withdrawn for anu.");
    expect(consentToast("anu", { device_user_id: "7" })).toBeNull();
  });

  it("recognises consent_required", () => {
    expect(isConsentRequired(new ApiError(400, "consent_required", "Tick it"))).toBe(true);
    expect(isConsentRequired(new ApiError(400, "validation_error", "x"))).toBe(false);
  });
});

describe("setStaffDeviceId", () => {
  beforeEach(() => setSession("democafe", "tok-a", { id: "o1", email: "o@x.test", role: "owner" }));
  afterEach(() => clearSession());

  it("sends consent only when given", async () => {
    const res = () =>
      new Response(JSON.stringify({ ok: true, data: { staff: member(), replayed: 0 } }), { status: 200 });
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(res()));
    vi.stubGlobal("fetch", fetchMock);
    await setStaffDeviceId("u1", "7", true);
    await setStaffDeviceId("u1", "");
    await setStaffDeviceId("u1", "", false);
    const bodies = (fetchMock.mock.calls as [string, RequestInit][]).map((c) => JSON.parse(String(c[1].body)));
    expect(bodies).toEqual([{ device_user_id: "7", consent: true }, { device_user_id: "" }, { device_user_id: "", consent: false }]);
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/biometric\/staff\/u1\/$/);
  });
});

// ---------------------------------------------------------------------------
// StaffDeviceIdsPanel
// ---------------------------------------------------------------------------

function typeInto(el: HTMLInputElement, value: string) {
  act(() => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    setter.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function submitRow(view: Mounted, id: string) {
  const form = view.container.querySelector<HTMLInputElement>(`#att-staff-${id}`)!.closest("form")!;
  act(() => {
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
}

describe("StaffDeviceIdsPanel consent", () => {
  let view: Mounted | null = null;

  afterEach(() => {
    view?.unmount();
    view = null;
  });

  function render(staff: AttendanceStaff[], onSave = vi.fn(), onRecordConsent = vi.fn()) {
    view = mount(StaffDeviceIdsPanel, {
      staff,
      error: null,
      hints: [],
      canWrite: true,
      onSave: onSave as (m: AttendanceStaff, b: StaffDeviceIdBody) => Promise<SaveDeviceIdResult>,
      onRecordConsent: onRecordConsent as (m: AttendanceStaff) => Promise<SaveDeviceIdResult | null>,
    });
    return view;
  }

  it("needs the consent tick before a new ID is saved, then sends consent: true", async () => {
    const onSave = vi.fn().mockResolvedValue({ ok: true });
    const v = render([member()], onSave);
    const input = v.container.querySelector<HTMLInputElement>("#att-staff-u1")!;
    typeInto(input, "7");

    const box = v.container.querySelector<HTMLInputElement>("#att-consent-u1");
    expect(box).not.toBeNull();
    expect(box!.closest("label")!.textContent).toBe(consentSentence("anu"));

    submitRow(v, "u1");
    await flush();
    expect(onSave).not.toHaveBeenCalled();
    expect(v.container.querySelector('[role="alert"]')!.textContent).toMatch(/Tick the box to confirm anu agreed/);

    click(box!);
    submitRow(v, "u1");
    await flush();
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ id: "u1" }), { device_user_id: "7", consent: true });
  });

  it("shows 'Consent not recorded' with Record consent for old links", async () => {
    const onRecordConsent = vi.fn().mockResolvedValue({ ok: true });
    const v = render([member({ device_user_id: "7" })], vi.fn(), onRecordConsent);
    expect(v.container.textContent).toMatch(/Consent not recorded/);
    const btn = v.container.querySelector<HTMLButtonElement>('button[aria-label="Record consent for anu"]')!;
    click(btn);
    await flush();
    expect(onRecordConsent).toHaveBeenCalledWith(expect.objectContaining({ id: "u1" }));
  });

  it("shows the consent date and offers withdraw when clearing", async () => {
    const onSave = vi.fn().mockResolvedValue({ ok: true });
    const v = render([member({ device_user_id: "7", consent_at: "2026-10-27T04:30:00Z" })], onSave);
    expect(v.container.textContent).toMatch(/Consent given \d{1,2} Oct 2026/);
    expect(v.container.querySelector("#att-consent-u1")).toBeNull();

    typeInto(v.container.querySelector<HTMLInputElement>("#att-staff-u1")!, "");
    const withdraw = v.container.querySelector<HTMLInputElement>("#att-withdraw-u1")!;
    expect(withdraw.closest("label")!.textContent).toBe("Also withdraw consent");
    click(withdraw);
    submitRow(v, "u1");
    await flush();
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ id: "u1" }), { device_user_id: "", consent: false });
  });

  it("asks for the tick when the server says consent_required", async () => {
    const onSave = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, consentRequired: true, error: "Tick that the staff member agreed (Ref: r1)" })
      .mockResolvedValueOnce({ ok: true });
    // Our copy says consent is there, but it was withdrawn elsewhere.
    const v = render([member({ device_user_id: "7", consent_at: GIVEN })], onSave);
    typeInto(v.container.querySelector<HTMLInputElement>("#att-staff-u1")!, "8");
    submitRow(v, "u1");
    await flush();
    expect(onSave).toHaveBeenLastCalledWith(expect.anything(), { device_user_id: "8" });
    expect(v.container.textContent).toMatch(/Tick that the staff member agreed \(Ref: r1\)/);

    const box = v.container.querySelector<HTMLInputElement>("#att-consent-u1")!;
    expect(box).not.toBeNull();
    click(box);
    submitRow(v, "u1");
    await flush();
    expect(onSave).toHaveBeenLastCalledWith(expect.anything(), { device_user_id: "8", consent: true });
  });
});
