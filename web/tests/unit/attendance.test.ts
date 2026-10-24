// Biometric attendance (docs/v2/types/biometric.md § Shop API): pure helpers behind
// Admin → Attendance devices (web/src/lib/attendance.ts).
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/admin/api";
import {
  agoText,
  commandQueuedMessage,
  DEFAULT_DEVICE_SERVER,
  deviceIdError,
  deviceInfoParts,
  deviceName,
  deviceServerHost,
  deviceUserHints,
  groupUnlinked,
  hintsForId,
  hintText,
  isDeviceIdTaken,
  isFeatureDisabled,
  isSerialTaken,
  linkedMessage,
  normalizeSerial,
  punchStatusLabel,
  punchTone,
  readPageInfo,
  removeDevice,
  rulesError,
  serialError,
  suggestDeviceId,
  suggestStaffForId,
  type AttendancePunch,
  type DeviceUserHint,
} from "@/lib/attendance";

function punch(over: Partial<AttendancePunch> = {}): AttendancePunch {
  return {
    id: "p1",
    device_serial: "BJ2C184560587",
    device_label: "Counter",
    device_user_id: "7",
    punch_at: "2026-10-24T04:30:00Z",
    status: "applied",
    action: "in",
    detail: "",
    user: null,
    shift: null,
    status_code: 0,
    verify_code: 1,
    ...over,
  };
}

describe("punchStatusLabel", () => {
  it("names applied punches by their action", () => {
    expect(punchStatusLabel({ status: "applied", action: "in", detail: "" })).toBe("Clocked in");
    expect(punchStatusLabel({ status: "applied", action: "out", detail: "" })).toBe("Clocked out");
    expect(punchStatusLabel({ status: "applied", action: "", detail: "" })).toBe("Applied");
  });

  it("explains ignored and waiting punches", () => {
    expect(punchStatusLabel({ status: "duplicate", action: "", detail: "" })).toBe("Double tap (ignored)");
    expect(punchStatusLabel({ status: "out_of_order", action: "", detail: "" })).toBe(
      "Older than last punch (ignored)",
    );
    expect(punchStatusLabel({ status: "history", action: "", detail: "" })).toBe("Before device was added");
    expect(punchStatusLabel({ status: "unlinked", action: "", detail: "" })).toBe("Needs linking");
    expect(punchStatusLabel({ status: "pending", action: "", detail: "" })).toBe("Processing");
  });

  it("uses the server's detail for rejected punches", () => {
    expect(punchStatusLabel({ status: "rejected", action: "", detail: "Staff member is inactive" })).toBe(
      "Staff member is inactive",
    );
    expect(punchStatusLabel({ status: "rejected", action: "", detail: "  " })).toBe("Rejected");
  });

  it("maps statuses to badge tones", () => {
    expect(punchTone("applied")).toBe("ok");
    expect(punchTone("unlinked")).toBe("warn");
    expect(punchTone("rejected")).toBe("bad");
    expect(punchTone("duplicate")).toBe("muted");
    expect(punchTone("history")).toBe("muted");
  });
});

describe("groupUnlinked", () => {
  it("groups by device ID with count, newest/oldest time and devices; newest group first", () => {
    const groups = groupUnlinked([
      punch({ id: "a", status: "unlinked", device_user_id: "7", punch_at: "2026-10-24T05:00:00Z" }),
      punch({ id: "b", status: "unlinked", device_user_id: "9", punch_at: "2026-10-24T06:00:00Z" }),
      punch({
        id: "c",
        status: "unlinked",
        device_user_id: "7",
        punch_at: "2026-10-24T03:00:00Z",
        device_label: "",
        device_serial: "XYZ1",
      }),
      punch({ id: "d", status: "applied", device_user_id: "7" }),
    ]);
    expect(groups.map((g) => g.deviceUserId)).toEqual(["9", "7"]);
    const seven = groups[1];
    expect(seven.count).toBe(2);
    expect(seven.latestAt).toBe("2026-10-24T05:00:00Z");
    expect(seven.oldestAt).toBe("2026-10-24T03:00:00Z");
    expect(seven.devices).toEqual(["Counter", "XYZ1"]);
  });

  it("is empty when nothing needs linking", () => {
    expect(groupUnlinked([punch()])).toEqual([]);
  });
});

describe("device helpers", () => {
  it("names a device by label, else serial", () => {
    expect(deviceName({ label: " Counter ", serial_number: "BJ2C1" })).toBe("Counter");
    expect(deviceName({ label: "", serial_number: "BJ2C1" })).toBe("BJ2C1");
  });

  it("summarises the info the device reported, skipping unknown or bad values", () => {
    expect(
      deviceInfoParts({ firmware: "8.0.4.2", users: 12, fingerprints: 1, punches: 340, pushver: "2.0.36" }),
    ).toEqual(["Firmware 8.0.4.2", "12 users", "1 fingerprint", "340 punches"]);
    expect(deviceInfoParts({ users: "12", firmware: "" })).toEqual([]);
    expect(deviceInfoParts({})).toEqual([]);
    expect(deviceInfoParts(null)).toEqual([]);
  });

  it("formats last seen relative to now within a day", () => {
    const now = Date.parse("2026-10-24T10:00:00Z");
    expect(agoText("2026-10-24T09:59:30Z", now)).toBe("just now");
    expect(agoText("2026-10-24T09:55:00Z", now)).toBe("5 min ago");
    expect(agoText("2026-10-24T07:00:00Z", now)).toBe("3 h ago");
    expect(agoText("2026-10-22T07:00:00Z", now)).toBeNull();
    expect(agoText(null, now)).toBeNull();
    expect(agoText("nope", now)).toBeNull();
  });
});

describe("device server host", () => {
  it("uses the API base host when it is a public URL", () => {
    expect(deviceServerHost("https://api.meelmate.in/api/v1")).toBe("api.meelmate.in");
    expect(deviceServerHost("https://api.staging.meelmate.in/api/v1")).toBe("api.staging.meelmate.in");
  });

  it("falls back for relative or local bases", () => {
    expect(deviceServerHost("/api/v1")).toBe(DEFAULT_DEVICE_SERVER);
    expect(deviceServerHost("http://localhost:8000/api/v1")).toBe(DEFAULT_DEVICE_SERVER);
    expect(deviceServerHost("http://127.0.0.1:8000/api/v1")).toBe(DEFAULT_DEVICE_SERVER);
    expect(deviceServerHost("http://api.meelmate.test/api/v1")).toBe(DEFAULT_DEVICE_SERVER);
  });
});

describe("device user hints", () => {
  const devices = [
    { id: "d1", label: "Counter", serial_number: "S1" },
    { id: "d2", label: "", serial_number: "S2" },
  ];
  const hints = deviceUserHints(devices, {
    d1: [
      { device_user_id: "10", name: "ANU", last_seen_at: null },
      { device_user_id: "7", name: "RAJU", last_seen_at: null },
    ],
    d2: [{ device_user_id: "7", name: "", last_seen_at: null }],
  });

  it("flattens and sorts by numeric device ID", () => {
    expect(hints.map((h) => `${h.deviceUserId}@${h.deviceName}`)).toEqual(["7@Counter", "7@S2", "10@Counter"]);
    expect(hintText(hints[0])).toBe("ID 7 · RAJU on Counter");
    expect(hintText(hints[1])).toBe("ID 7 on S2");
    expect(hintsForId(hints, " 7 ")).toHaveLength(2);
    expect(hintsForId(hints, "")).toEqual([]);
  });

  it("suggests a device ID whose name matches the staff username", () => {
    expect(suggestDeviceId("raju", hints, [])).toBe("7");
    expect(suggestDeviceId("Raju", hints, ["7"])).toBeNull();
    expect(suggestDeviceId("nobody", hints, [])).toBeNull();
    const twoRajus: DeviceUserHint[] = [...hints, { deviceUserId: "8", name: "Raju", deviceName: "S2" }];
    expect(suggestDeviceId("raju", twoRajus, [])).toBeNull();
  });

  it("suggests the staff member to link a device ID to", () => {
    const staff = [
      { id: "u1", username: "raju", is_active: true },
      { id: "u2", username: "anu", is_active: false },
    ];
    expect(suggestStaffForId("7", hints, staff)).toBe("u1");
    expect(suggestStaffForId("10", hints, staff)).toBeNull(); // inactive
    expect(suggestStaffForId("99", hints, staff)).toBeNull();
  });
});

describe("validation", () => {
  it("checks device IDs (letters and digits, up to 32; empty clears)", () => {
    expect(deviceIdError("")).toBeNull();
    expect(deviceIdError("7")).toBeNull();
    expect(deviceIdError("A12")).toBeNull();
    expect(deviceIdError("7 8")).not.toBeNull();
    expect(deviceIdError("x".repeat(33))).not.toBeNull();
  });

  it("checks and normalises serial numbers", () => {
    expect(normalizeSerial(" bj2c184560587 ")).toBe("BJ2C184560587");
    expect(serialError("bj2c184560587")).toBeNull();
    expect(serialError("")).toBe("Enter the serial number.");
    expect(serialError("ab")).not.toBeNull();
    expect(serialError("AB 123")).not.toBeNull();
  });

  it("checks rule ranges", () => {
    expect(rulesError({ double_tap_seconds: 120, max_shift_hours: 16 })).toBeNull();
    expect(rulesError({ double_tap_seconds: 9, max_shift_hours: 16 })).toMatch(/10–1800/);
    expect(rulesError({ double_tap_seconds: 1801, max_shift_hours: 16 })).toMatch(/seconds/);
    expect(rulesError({ double_tap_seconds: 120, max_shift_hours: 25 })).toMatch(/4–24/);
    expect(rulesError({ double_tap_seconds: 120, max_shift_hours: 4.5 })).toMatch(/hours/);
    expect(rulesError({ double_tap_seconds: Number.NaN, max_shift_hours: 16 })).not.toBeNull();
  });
});

describe("messages", () => {
  const onlineDevice = { label: "Counter", serial_number: "S1", online: true };
  const offlineDevice = { label: "", serial_number: "S2", online: false };

  it("explains queued commands", () => {
    expect(commandQueuedMessage("push_staff", 3, onlineDevice)).toMatch(/^Sending 3 staff names to Counter\./);
    expect(commandQueuedMessage("push_staff", 1, onlineDevice)).toMatch(/1 staff name to/);
    expect(commandQueuedMessage("push_staff", 0, onlineDevice)).toMatch(/No active staff have a device ID/);
    expect(commandQueuedMessage("reboot", 1, offlineDevice)).toMatch(/S2 is offline/);
    expect(commandQueuedMessage("query_users", 1, onlineDevice)).toMatch(/user list/);
  });

  it("reports how many waiting punches linking applied", () => {
    expect(linkedMessage("raju", "7", 0)).toBe("Device ID 7 is now raju.");
    expect(linkedMessage("raju", "7", 1)).toBe("Device ID 7 is now raju. 1 waiting punch was applied.");
    expect(linkedMessage("raju", "7", 4)).toMatch(/4 waiting punches were applied/);
  });
});

describe("API shapes", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("reads meta.pagination", () => {
    expect(readPageInfo({ pagination: { limit: 50, offset: 0, count: 120, next_offset: 50 } })).toEqual({
      limit: 50,
      offset: 0,
      count: 120,
      next_offset: 50,
    });
    expect(readPageInfo({ pagination: { limit: 50, offset: 100, count: 120, next_offset: null } })?.next_offset).toBeNull();
    expect(readPageInfo({})).toBeNull();
    expect(readPageInfo(undefined)).toBeNull();
  });

  it("recognises the API's error codes", () => {
    expect(isFeatureDisabled(new ApiError(403, "feature_disabled", "off"))).toBe(true);
    expect(isFeatureDisabled(new ApiError(403, "permission_denied", "no"))).toBe(false);
    expect(isDeviceIdTaken(new ApiError(409, "device_id_taken", "taken"))).toBe(true);
    expect(isSerialTaken(new ApiError(409, "serial_taken", "taken"))).toBe(true);
    expect(isSerialTaken(new Error("x"))).toBe(false);
  });

  it("removes a device (DELETE devices/<id>/ → envelope)", async () => {
    const body = JSON.stringify({ ok: true, data: { id: "d1", released: true }, meta: { request_id: "r" } });
    const fetchMock = vi.fn().mockResolvedValue(new Response(body, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(removeDevice("d1")).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/biometric\/devices\/d1\/$/);
  });

  it("still throws real DELETE errors", async () => {
    const body = JSON.stringify({ ok: false, error: { code: "not_found", message: "Device not found" } });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body, { status: 404 })));
    await expect(removeDevice("d1")).rejects.toMatchObject({ status: 404, code: "not_found" });
  });
});
