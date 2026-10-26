// Superadmin → Biometric UI (biometric.md § Ops API): device sections and the device drawer
// (assign / release, overrides JSON check, server field errors, commands).
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OpsDeviceDrawer } from "@/components/admin/opsBiometric/OpsDeviceDrawer";
import { OpsDevicesPanel } from "@/components/admin/opsBiometric/OpsDevicesPanel";
import { clearOpsSession, setOpsSession } from "@/lib/admin/ops-session";
import type { OpsShop } from "@/lib/admin/opsShops";
import type { OpsDeviceDetail, OpsProfile } from "@/lib/opsBiometric";

import { click, flush, mount, type Mounted } from "./renderHelpers";

function device(over: Partial<OpsDeviceDetail> = {}): OpsDeviceDetail {
  return {
    id: "d1",
    serial_number: "BJ2C184560587",
    label: "",
    status: "pending",
    branch: null,
    profile: { code: "essl", name: "eSSL push" },
    online: true,
    last_seen_at: new Date().toISOString(),
    last_ip: "203.0.113.5",
    last_punch_at: null,
    claimed_at: null,
    info: { firmware: "8.0.4.2", users: 3 },
    pending_commands: 0,
    tenant: null,
    overrides: {},
    apply_from: null,
    created_at: "2026-10-24T04:00:00Z",
    punches_7d: 0,
    effective_settings: { options: { Delay: "30" } },
    device_users: 3,
    att_stamp: "",
    op_stamp: "",
    ...over,
  };
}

const PROFILE: OpsProfile = {
  id: "p1",
  code: "essl",
  name: "eSSL push",
  driver: "zk_adms",
  driver_label: "eSSL / ZKTeco push (ADMS)",
  settings: {},
  is_default: true,
  notes: "",
  defaults: { options: {}, commands: {}, line_ending: "\r\n", commands_per_poll: 1 },
  device_count: 1,
  created_at: "2026-10-24T00:00:00Z",
  updated_at: "2026-10-24T00:00:00Z",
};

const SHOPS = [
  { id: "t1", slug: "nutmug", name: "Nut.Mug", features: ["hr.biometric"] },
  { id: "t2", slug: "mazak", name: "Mazak", features: [] },
] as unknown as OpsShop[];

function ok(data: unknown, status = 200) {
  return new Response(JSON.stringify({ ok: true, data, meta: { request_id: "r" } }), { status });
}

function fail(status: number, code: string, message: string, details: unknown = null) {
  return new Response(JSON.stringify({ ok: false, error: { code, message, details }, meta: { request_id: "rq" } }), {
    status,
  });
}

function setValue(el: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement, value: string) {
  act(() => {
    const proto =
      el instanceof HTMLTextAreaElement
        ? HTMLTextAreaElement.prototype
        : el instanceof HTMLSelectElement
          ? HTMLSelectElement.prototype
          : HTMLInputElement.prototype;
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
  for (let i = 0; i < 4; i++) await flush();
}

describe("OpsDevicesPanel", () => {
  let view: Mounted | null = null;
  afterEach(() => {
    view?.unmount();
    view = null;
  });

  it("puts waiting devices first, flags a shop with the module off, and opens a device", () => {
    const onOpen = vi.fn();
    view = mount(OpsDevicesPanel, {
      devices: [
        device({ id: "a", status: "active", tenant: { id: "t2", slug: "mazak", name: "Mazak", feature_on: false } }),
        device({ id: "b", serial_number: "NEW123", tenant: null }),
        device({ id: "c", status: "disabled", tenant: { id: "t1", slug: "nutmug", name: "Nut.Mug", feature_on: true } }),
      ],
      error: null,
      loading: false,
      query: "",
      status: "",
      nowMs: Date.now(),
      onQuery: vi.fn(),
      onStatus: vi.fn(),
      onSearchNow: vi.fn(),
      onRefresh: vi.fn(),
      onOpen,
    });
    const headings = [...view.container.querySelectorAll(".ops-bio-section > h3")].map((h) => h.textContent);
    expect(headings).toEqual(["Waiting to be added 1", "In shops 1", "Disabled 1"]);
    expect(view.container.querySelector("#ops-bio-pending")).toBeNull();
    const waiting = view.container.querySelector(".ops-bio-pending")!;
    expect(waiting.textContent).toMatch(/appears here when it first connects/);
    expect(view.container.textContent).toMatch(/Biometric module off/);
    expect(view.container.textContent).toMatch(/Firmware 8\.0\.4\.2 · 3 users/);

    click(view.container.querySelector<HTMLButtonElement>('button[aria-label="Add device NEW123 to a shop"]')!);
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ id: "b" }));
  });

  it("says when nothing matches a search", () => {
    view = mount(OpsDevicesPanel, {
      devices: [],
      error: null,
      loading: false,
      query: "zzz",
      status: "",
      nowMs: Date.now(),
      onQuery: vi.fn(),
      onStatus: vi.fn(),
      onSearchNow: vi.fn(),
      onRefresh: vi.fn(),
      onOpen: vi.fn(),
    });
    expect(view.container.textContent).toMatch(/No devices match/);
  });
});

describe("OpsDeviceDrawer", () => {
  let view: Mounted | null = null;
  let fetchMock: ReturnType<typeof vi.fn>;
  let current: OpsDeviceDetail;
  let patches: unknown[];

  beforeEach(() => {
    setOpsSession("ops-tok", { id: "o1", email: "ops@x.test", role: "owner" });
    current = device();
    patches = [];
    fetchMock = vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (url.includes("/printer-map/")) return Promise.resolve(ok({ branches: [{ id: "b1", name: "Main", is_default: true }] }));
      if (url.endsWith("/log/?limit=100")) return Promise.resolve(ok([]));
      if (url.endsWith("/commands/") && method === "GET") return Promise.resolve(ok([]));
      if (url.endsWith("/commands/") && method === "POST") return Promise.resolve(ok({ queued: 1 }, 201));
      if (url.endsWith("/devices/d1/") && method === "PATCH") {
        const body = JSON.parse(String(init?.body));
        patches.push(body);
        if ("overrides" in body && body.overrides.commands_per_poll === 99) {
          return Promise.resolve(
            fail(400, "validation_error", "Check the settings", { overrides: ["commands_per_poll: whole number 1–20"] }),
          );
        }
        if (body.tenant_id === "t1") {
          current = device({
            status: "active",
            tenant: { id: "t1", slug: "nutmug", name: "Nut.Mug", feature_on: true },
            claimed_at: new Date().toISOString(),
          });
        } else if (body.tenant_id === null) {
          current = device();
        } else {
          current = { ...current, ...body };
        }
        return Promise.resolve(ok(current));
      }
      if (url.endsWith("/devices/d1/")) return Promise.resolve(ok(current));
      return Promise.resolve(ok([]));
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    view?.unmount();
    view = null;
    clearOpsSession();
  });

  async function render(confirm = vi.fn().mockResolvedValue(true)) {
    const props = {
      deviceId: "d1",
      open: true,
      profiles: [PROFILE],
      shops: SHOPS,
      shopsError: null,
      canWrite: true,
      nowMs: Date.now(),
      confirm,
      onToast: vi.fn(),
      onChanged: vi.fn(),
      onDeleted: vi.fn(),
      onClose: vi.fn(),
    };
    view = mount(OpsDeviceDrawer, props);
    await settle();
    return { view, props };
  }

  it("adds a waiting device to a shop, then releases it after a confirm", async () => {
    const confirm = vi.fn().mockResolvedValue(true);
    const { view: v, props } = await render(confirm);
    expect(v.container.textContent).toMatch(/Waiting to be added/);
    // Commands are only for devices in a shop.
    const check = v.container.querySelector<HTMLButtonElement>('button[aria-label="Check"]')!;
    expect(check.disabled).toBe(true);
    // Junk serials can be deleted.
    expect(v.container.textContent).toMatch(/Delete device/);

    setValue(v.container.querySelector<HTMLSelectElement>("#ops-bio-assign-shop")!, "t2");
    await settle();
    expect(v.container.textContent).toMatch(/Biometric module is off for Mazak/);
    setValue(v.container.querySelector<HTMLSelectElement>("#ops-bio-assign-shop")!, "t1");
    await settle();
    submit(v.container.querySelector<HTMLSelectElement>("#ops-bio-assign-shop")!.closest("form")!);
    await settle();

    expect(patches[0]).toEqual({ tenant_id: "t1" });
    expect(props.onChanged).toHaveBeenCalled();
    expect(v.container.textContent).toMatch(/In Nut\.Mug \(nutmug\)/);
    expect(v.container.querySelector<HTMLButtonElement>('button[aria-label="Check"]')!.disabled).toBe(false);
    expect(v.container.textContent).not.toMatch(/Delete device/);

    click(v.container.querySelector<HTMLButtonElement>('button[aria-label="Release from shop"]')!);
    await settle();
    expect(confirm).toHaveBeenCalledWith(
      expect.objectContaining({ body: expect.stringMatching(/Punches it already sent stay with the shop/), danger: true }),
    );
    expect(patches[1]).toEqual({ tenant_id: null });
  });

  it("stops bad JSON before saving and shows the server's field errors", async () => {
    const { view: v } = await render();
    const textarea = v.container.querySelector<HTMLTextAreaElement>("#ops-bio-overrides")!;
    const form = textarea.closest("form")!;

    setValue(textarea, '{"options": {');
    expect(v.container.textContent).toMatch(/not valid JSON/);
    submit(form);
    await settle();
    expect(patches).toHaveLength(0);
    expect(v.container.textContent).toMatch(/Fix the overrides first/);

    setValue(textarea, '{"colour": 1}');
    expect(v.container.textContent).toMatch(/Unknown setting: colour/);

    setValue(textarea, '{"commands_per_poll": 99}');
    submit(form);
    await settle();
    expect(patches[0]).toEqual({ overrides: { commands_per_poll: 99 } });
    const errors = textarea.closest(".field")!.querySelector(".ops-bio-errors")!;
    expect(errors.textContent).toMatch(/commands_per_poll: whole number 1–20/);
    expect(v.container.textContent).toMatch(/Check the settings \(Ref: rq\)/);
  });

  it("asks before a restart and queues commands for an active device", async () => {
    current = device({ status: "active", tenant: { id: "t1", slug: "nutmug", name: "Nut.Mug", feature_on: true } });
    const confirm = vi.fn().mockResolvedValue(false);
    const { view: v, props } = await render(confirm);
    click(v.container.querySelector<HTMLButtonElement>('button[aria-label="Restart"]')!);
    await settle();
    expect(confirm).toHaveBeenCalled();
    const posts = () =>
      (fetchMock.mock.calls as [string, RequestInit | undefined][]).filter(([, i]) => i?.method === "POST");
    expect(posts()).toHaveLength(0);

    click(v.container.querySelector<HTMLButtonElement>('button[aria-label="Info"]')!);
    await settle();
    expect(posts()).toHaveLength(1);
    expect(JSON.parse(String(posts()[0][1]?.body))).toEqual({ kind: "info" });
    expect(props.onToast).toHaveBeenCalledWith(expect.stringMatching(/^Info queued\./));
  });
});
