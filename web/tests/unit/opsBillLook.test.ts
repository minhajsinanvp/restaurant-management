// Superadmin → shop → Printers → Bill look (receipt.md § Bill looks, 2026-10-29; waiter name 2026-10-30).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OpsBillLook } from "@/components/admin/OpsBillLook";
import { clearOpsSession, setOpsSession } from "@/lib/admin/ops-session";

import { click, flush, mount, type Mounted } from "./renderHelpers";

type Call = { url: string; method: string; body: unknown };
let calls: Call[] = [];
let mounted: Mounted | null = null;

const DEFAULTS = { bill_look: "classic", bill_brand_line: true, bill_upi_qr: false, bill_waiter_name: false };

function json(status: number, body: unknown) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

function mockApi(getStatus = 200, getBody: unknown = DEFAULTS) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      const call = { url, method: init.method || "GET", body: init.body ? JSON.parse(String(init.body)) : undefined };
      calls.push(call);
      if (call.method === "PATCH") return json(200, { ok: true, data: call.body });
      if (getStatus !== 200) return json(getStatus, { ok: false, data: null, error: { code: "forbidden", message: "No access" } });
      return json(200, { ok: true, data: getBody });
    }),
  );
}

async function settle() {
  for (let i = 0; i < 5; i += 1) await flush();
}

function input(selector: string): HTMLInputElement {
  const el = document.querySelector(selector);
  if (!el) throw new Error(`no ${selector}`);
  return el as HTMLInputElement;
}

function saveButton(): HTMLButtonElement {
  const btn = Array.from(document.querySelectorAll("button")).find((b) => b.textContent?.includes("Save bill look"));
  if (!btn) throw new Error("no save button");
  return btn as HTMLButtonElement;
}

beforeEach(() => setOpsSession("ops-t0ken", { id: "u1", email: "ops@meelmate.test" } as never));
afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  clearOpsSession();
  vi.unstubAllGlobals();
});

describe("OpsBillLook (Superadmin → Printers)", () => {
  it("shows the shop's look and switches, saves all four only on Save", async () => {
    mockApi();
    mounted = mount(OpsBillLook, { shopId: "shop-1" });
    await settle();
    expect(calls[0].url).toContain("/ops/tenants/shop-1/bill-look/");
    expect(document.body.textContent).toContain("Khamang style");
    expect(document.body.textContent).toContain("The shop owner doesn’t see this.");
    expect(input('input[type="radio"][value="classic"]').checked).toBe(true);
    expect(input('input[name="bill_brand_line"]').checked).toBe(true);
    expect(input('input[name="bill_upi_qr"]').checked).toBe(false);
    expect(input('input[name="bill_waiter_name"]').checked).toBe(false);
    expect(saveButton().disabled).toBe(true);

    click(input('input[type="radio"][value="khamang"]'));
    click(input('input[name="bill_brand_line"]'));
    await settle();
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
    expect(saveButton().disabled).toBe(false);

    click(saveButton());
    await settle();
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch?.url).toContain("/ops/tenants/shop-1/bill-look/");
    expect(patch?.body).toEqual({ bill_look: "khamang", bill_brand_line: false, bill_upi_qr: false, bill_waiter_name: false });
    expect(saveButton().disabled).toBe(true);
    expect(document.body.textContent).toContain("Saved. Applies from the shop's next bill.");
  });

  it("waiter name switch: label, hint, saved as bill_waiter_name", async () => {
    mockApi();
    mounted = mount(OpsBillLook, { shopId: "shop-1" });
    await settle();
    const box = input('input[name="bill_waiter_name"]');
    const row = box.closest("label");
    expect(row?.textContent).toContain("Waiter name on bills");
    expect(row?.textContent).toContain(
      "Prints WAITER and the name when a staff member with the Waiter role took the order.",
    );
    click(box);
    await settle();
    expect(saveButton().disabled).toBe(false);
    click(saveButton());
    await settle();
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch?.body).toEqual({ ...DEFAULTS, bill_waiter_name: true });
    expect(input('input[name="bill_waiter_name"]').checked).toBe(true);
    expect(saveButton().disabled).toBe(true);
  });

  it("an older API without bill_waiter_name shows it off and nothing to save", async () => {
    mockApi(200, { bill_look: "khamang", bill_brand_line: false, bill_upi_qr: true });
    mounted = mount(OpsBillLook, { shopId: "shop-1" });
    await settle();
    expect(input('input[name="bill_waiter_name"]').checked).toBe(false);
    expect(input('input[name="bill_upi_qr"]').checked).toBe(true);
    expect(saveButton().disabled).toBe(true);
  });

  it("a change undone leaves nothing to save", async () => {
    mockApi();
    mounted = mount(OpsBillLook, { shopId: "shop-1" });
    await settle();
    click(input('input[name="bill_upi_qr"]'));
    await settle();
    expect(saveButton().disabled).toBe(false);
    click(input('input[name="bill_upi_qr"]'));
    await settle();
    expect(saveButton().disabled).toBe(true);
  });

  it("shows the error and no choices when it can't load", async () => {
    mockApi(403);
    mounted = mount(OpsBillLook, { shopId: "shop-1" });
    await settle();
    expect(document.body.textContent).toContain("No access");
    expect(document.querySelector('input[type="radio"]')).toBeNull();
  });
});
