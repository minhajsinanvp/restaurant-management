// Superadmin → Biometric (docs/v2/types/biometric.md § Ops / superadmin API): pure helpers and
// API calls (web/src/lib/opsBiometric.ts).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/admin/api";
import { clearOpsSession, setOpsSession } from "@/lib/admin/ops-session";
import {
  canDeleteDevice,
  canSendCommands,
  commandLabel,
  commandStatusText,
  commandTone,
  defaultsForDriver,
  deleteOpsDevice,
  deviceFormFrom,
  deviceSettingsPatch,
  driverOfProfile,
  getDeviceRequestLog,
  groupOpsDevices,
  httpStatusTone,
  isDeviceInUse,
  isEmptyPatch,
  isProfileInUse,
  isReleaseFirst,
  listOpsDevices,
  listOpsShopBranches,
  normalizeProfileCode,
  opsCommandMessage,
  opsDevicesQuery,
  patchOpsDevice,
  profileCodeError,
  profileDeleteBlock,
  profilesForDriver,
  queueOpsCommand,
  requestTarget,
  shopText,
  type OpsDeviceDetail,
  type OpsDeviceRow,
  type OpsProfile,
} from "@/lib/opsBiometric";

function device(over: Partial<OpsDeviceDetail> = {}): OpsDeviceDetail {
  return {
    id: "d1",
    serial_number: "BJ2C184560587",
    label: "Counter",
    status: "active",
    branch: { id: "b1", code: "main", name: "Main" },
    profile: { code: "essl", name: "eSSL push" },
    online: true,
    last_seen_at: "2026-10-27T05:00:00Z",
    last_ip: "203.0.113.5",
    last_punch_at: null,
    claimed_at: "2026-10-24T05:00:00Z",
    info: { firmware: "8.0.4.2" },
    pending_commands: 0,
    tenant: { id: "t1", slug: "nutmug", name: "Nut.Mug", feature_on: true },
    overrides: {},
    apply_from: "2026-10-24T05:00:00Z",
    created_at: "2026-10-24T04:00:00Z",
    punches_7d: 12,
    effective_settings: {},
    device_users: 3,
    att_stamp: "",
    op_stamp: "",
    ...over,
  };
}

function profile(over: Partial<OpsProfile> = {}): OpsProfile {
  return {
    id: "p1",
    code: "essl",
    name: "eSSL push",
    driver: "zk_adms",
    driver_label: "eSSL / ZKTeco push (ADMS)",
    settings: {},
    is_default: true,
    notes: "",
    defaults: { options: {}, commands: {}, line_ending: "\r\n" },
    device_count: 2,
    created_at: "2026-10-24T00:00:00Z",
    updated_at: "2026-10-24T00:00:00Z",
    ...over,
  };
}

describe("device list", () => {
  it("builds the list query from status and search", () => {
    expect(opsDevicesQuery({})).toBe("");
    expect(opsDevicesQuery({ status: "", q: "  " })).toBe("");
    expect(opsDevicesQuery({ status: "pending", q: " bj2 " })).toBe("?status=pending&q=bj2");
  });

  it("groups into waiting / in shops / disabled, keeping server order", () => {
    const rows: OpsDeviceRow[] = [
      device({ id: "a", status: "pending", tenant: null }),
      device({ id: "b" }),
      device({ id: "c", status: "disabled" }),
      device({ id: "d", status: "pending", tenant: null }),
      device({ id: "e" }),
    ];
    const g = groupOpsDevices(rows);
    expect(g.pending.map((d) => d.id)).toEqual(["a", "d"]);
    expect(g.active.map((d) => d.id)).toEqual(["b", "e"]);
    expect(g.disabled.map((d) => d.id)).toEqual(["c"]);
  });

  it("only deletes junk pending serials and only commands active shop devices", () => {
    expect(canDeleteDevice({ status: "pending", tenant: null })).toBe(true);
    expect(canDeleteDevice(device())).toBe(false);
    expect(canDeleteDevice(device({ status: "disabled" }))).toBe(false);
    expect(canSendCommands(device())).toBe(true);
    expect(canSendCommands(device({ status: "disabled" }))).toBe(false);
    expect(canSendCommands({ status: "pending", tenant: null })).toBe(false);
  });

  it("names shops the way operators know them", () => {
    expect(shopText({ name: "Nut.Mug", slug: "nutmug" })).toBe("Nut.Mug (nutmug)");
    expect(shopText({ name: "nutmug", slug: "nutmug" })).toBe("nutmug");
    expect(shopText(null)).toBe("No shop");
  });
});

describe("device settings PATCH", () => {
  it("sends nothing when nothing changed", () => {
    const d = device({ overrides: { options: { Delay: "10" } } });
    const patch = deviceSettingsPatch(d, deviceFormFrom(d));
    expect(patch).toEqual({});
    expect(isEmptyPatch(patch)).toBe(true);
  });

  it("sends only the changed fields (overrides compared ignoring key order)", () => {
    const d = device({ overrides: { a: 1, b: 2 } });
    const form = { ...deviceFormFrom(d), label: " Back door ", overrides: { b: 2, a: 1 } };
    expect(deviceSettingsPatch(d, form)).toEqual({ label: "Back door" });
    const form2 = { ...deviceFormFrom(d), profileCode: "essl-old", status: "disabled" as const, overrides: {} };
    expect(deviceSettingsPatch(d, form2)).toEqual({ profile_code: "essl-old", status: "disabled", overrides: {} });
  });

  it("sends branch (null = shop default) only when the picker was shown", () => {
    const d = device();
    const form = { ...deviceFormFrom(d), branchId: "" };
    expect(deviceSettingsPatch(d, form)).toEqual({ branch_id: null });
    expect(deviceSettingsPatch(d, form, { branchKnown: false })).toEqual({});
    expect(deviceSettingsPatch(d, { ...form, branchId: "b2" })).toEqual({ branch_id: "b2" });
  });

  it("never sends status or branch for a device with no shop", () => {
    const d = device({ status: "pending", tenant: null, branch: null });
    const form = { ...deviceFormFrom(d), status: "disabled" as const, branchId: "b9", label: "X" };
    expect(deviceSettingsPatch(d, form)).toEqual({ label: "X" });
  });

  it("starts the form from the device", () => {
    expect(deviceFormFrom(device({ status: "disabled", branch: null, label: "L" }))).toEqual({
      label: "L",
      profileCode: "essl",
      status: "disabled",
      branchId: "",
      overrides: {},
    });
  });
});

describe("profiles", () => {
  const list = [
    profile(),
    profile({ id: "p2", code: "essl-old", is_default: false, device_count: 0 }),
    profile({ id: "p3", code: "hik", driver: "hik_isapi", defaults: { url: "" }, is_default: true, device_count: 0 }),
  ];

  it("offers profiles of the same driver", () => {
    expect(profilesForDriver(list, "zk_adms").map((p) => p.code)).toEqual(["essl", "essl-old"]);
    expect(profilesForDriver(list, null)).toHaveLength(3);
    expect(driverOfProfile(list, "hik")).toBe("hik_isapi");
    expect(driverOfProfile(list, "nope")).toBeNull();
  });

  it("borrows driver defaults for a new profile", () => {
    expect(defaultsForDriver(list, "zk_adms")).toEqual({ options: {}, commands: {}, line_ending: "\r\n" });
    expect(defaultsForDriver(list, "csv_import")).toBeNull();
  });

  it("explains why a profile can't be deleted", () => {
    expect(profileDeleteBlock(list[0])).toMatch(/default for new devices/);
    expect(profileDeleteBlock({ is_default: false, device_count: 1 })).toMatch(/1 device uses it/);
    expect(profileDeleteBlock({ is_default: false, device_count: 3 })).toMatch(/3 devices use it/);
    expect(profileDeleteBlock(list[1])).toBeNull();
  });

  it("checks new profile codes", () => {
    expect(normalizeProfileCode("  ESSL-X2008 ")).toBe("essl-x2008");
    expect(profileCodeError("essl-x2008")).toBeNull();
    expect(profileCodeError("ESSL_x")).toBeNull();
    expect(profileCodeError("")).toMatch(/Enter a code/);
    expect(profileCodeError("has space")).toMatch(/lower-case/);
    expect(profileCodeError("-dash-first")).toMatch(/lower-case/);
    expect(profileCodeError("x".repeat(65))).toMatch(/up to 64/);
  });
});

describe("labels", () => {
  it("names commands and their state in plain words", () => {
    expect(commandLabel("reboot")).toBe("Restart");
    expect(commandLabel("query_users")).toBe("Read users");
    expect(commandLabel("mystery")).toBe("mystery");
    expect(commandStatusText({ status: "queued", return_code: null, attempts: 0 })).toBe("Waiting");
    expect(commandStatusText({ status: "sent", return_code: null, attempts: 2 })).toBe("Sent (2 tries)");
    expect(commandStatusText({ status: "failed", return_code: -1002, attempts: 1 })).toBe("Failed (code -1002)");
    expect(commandStatusText({ status: "expired", return_code: null, attempts: 3 })).toBe("Gave up (no answer)");
    expect(commandTone("done")).toBe("ok");
    expect(commandTone("sent")).toBe("warn");
    expect(commandTone("failed")).toBe("bad");
    expect(commandTone("expired")).toBe("muted");
  });

  it("colours HTTP statuses and shows the full request target", () => {
    expect(httpStatusTone(200)).toBe("ok");
    expect(httpStatusTone(403)).toBe("warn");
    expect(httpStatusTone(500)).toBe("bad");
    expect(requestTarget({ path: "/iclock/cdata", query: "SN=X&table=ATTLOG" })).toBe("/iclock/cdata?SN=X&table=ATTLOG");
    expect(requestTarget({ path: "/iclock/getrequest", query: "" })).toBe("/iclock/getrequest");
    expect(requestTarget({ path: "/iclock/cdata", query: "?SN=X" })).toBe("/iclock/cdata?SN=X");
  });

  it("says when a queued command runs", () => {
    expect(opsCommandMessage("check", true)).toMatch(/^Check queued\. It runs on the device's next check-in/);
    expect(opsCommandMessage("reboot", false)).toMatch(/^Restart queued\. The device is offline/);
  });

  it("recognises the ops error codes", () => {
    expect(isReleaseFirst(new ApiError(409, "release_first", "x"))).toBe(true);
    expect(isReleaseFirst(new ApiError(400, "release_first", "x"))).toBe(false);
    expect(isDeviceInUse(new ApiError(409, "device_in_use", "x"))).toBe(true);
    expect(isProfileInUse(new ApiError(409, "profile_in_use", "x"))).toBe(true);
    expect(isProfileInUse(new Error("x"))).toBe(false);
  });
});

describe("API calls", () => {
  beforeEach(() => {
    setOpsSession("ops-tok", { id: "o1", email: "ops@x.test", role: "owner" });
  });

  afterEach(() => {
    clearOpsSession();
  });

  function ok(data: unknown) {
    return new Response(JSON.stringify({ ok: true, data, meta: { request_id: "r" } }), { status: 200 });
  }

  it("lists devices with the ops token and no shop header", async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok([]));
    vi.stubGlobal("fetch", fetchMock);
    await listOpsDevices({ status: "pending", q: "BJ2" });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toMatch(/\/ops\/biometric\/devices\/\?status=pending&q=BJ2$/);
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Token ops-tok");
    expect(headers["X-Tenant-Slug"]).toBeUndefined();
  });

  it("PATCHes, DELETEs, queues and reads the log at the contract paths", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(ok(device()))
      .mockResolvedValueOnce(ok({ id: "d1", deleted: true }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, data: { queued: 1 } }), { status: 201 }))
      .mockResolvedValueOnce(ok([]));
    vi.stubGlobal("fetch", fetchMock);

    await patchOpsDevice("d1", { tenant_id: null });
    await deleteOpsDevice("d1");
    await expect(queueOpsCommand("d1", "info")).resolves.toBe(1);
    await getDeviceRequestLog("d1");

    const calls = fetchMock.mock.calls as [string, RequestInit][];
    expect(calls[0][0]).toMatch(/\/ops\/biometric\/devices\/d1\/$/);
    expect(calls[0][1].method).toBe("PATCH");
    expect(JSON.parse(String(calls[0][1].body))).toEqual({ tenant_id: null });
    expect(calls[1][1].method).toBe("DELETE");
    expect(calls[2][0]).toMatch(/\/ops\/biometric\/devices\/d1\/commands\/$/);
    expect(JSON.parse(String(calls[2][1].body))).toEqual({ kind: "info" });
    expect(calls[3][0]).toMatch(/\/ops\/biometric\/devices\/d1\/log\/\?limit=100$/);
  });

  it("reads a shop's branches from its printer map", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(ok({ branches: [{ id: "b1", name: "Main", is_default: true }], printers: [] })),
    );
    await expect(listOpsShopBranches("t1")).resolves.toEqual([{ id: "b1", name: "Main", is_default: true }]);
  });

  it("keeps the server's 409 code and Ref", async () => {
    const body = JSON.stringify({
      ok: false,
      error: { code: "release_first", message: "Release it from Nut.Mug first" },
      meta: { request_id: "req-1" },
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body, { status: 409 })));
    const err = await patchOpsDevice("d1", { tenant_id: "t2" }).catch((e: unknown) => e);
    expect(isReleaseFirst(err)).toBe(true);
    expect((err as ApiError).message).toBe("Release it from Nut.Mug first (Ref: req-1)");
  });
});
