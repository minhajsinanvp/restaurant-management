import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BillPrintingPanel } from "@/components/admin/BillPrintingPanel";

import { click, flush, mount, type Mounted } from "./renderHelpers";

type Call = { url: string; method: string; body: unknown };
let calls: Call[] = [];
let mounted: Mounted | null = null;

function json(status: number, body: unknown) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

function mockSettings(getStatus = 200) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      const call = { url, method: init.method || "GET", body: init.body ? JSON.parse(String(init.body)) : undefined };
      calls.push(call);
      if (call.method === "PATCH") {
        return json(200, { ok: true, data: { paid_bill_print: (call.body as { paid_bill_print: string }).paid_bill_print } });
      }
      if (getStatus !== 200) return json(getStatus, { ok: false, data: null, error: { code: "forbidden", message: "No" } });
      return json(200, { ok: true, data: { paid_bill_print: "always" } });
    }),
  );
}

async function settle() {
  for (let i = 0; i < 5; i += 1) await flush();
}

function radio(value: string): HTMLInputElement {
  const input = document.querySelector(`input[name="paid_bill_print"][value="${value}"]`);
  if (!input) throw new Error(`no radio ${value}`);
  return input as HTMLInputElement;
}

beforeEach(() => localStorage.setItem("meelmate.admin.token", "t0ken"));
afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("BillPrintingPanel (Admin → Printer, moved from Shop profile)", () => {
  it("shows the shop's choice and saves only paid_bill_print", async () => {
    mockSettings();
    mounted = mount(BillPrintingPanel, { canEdit: true });
    await settle();
    expect(document.body.textContent).toContain("Bill printing");
    expect(radio("always").checked).toBe(true);
    click(radio("on_request"));
    await settle();
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch?.url).toContain("/tenant/settings/");
    expect(patch?.body).toEqual({ paid_bill_print: "on_request" });
    expect(radio("on_request").checked).toBe(true);
    expect(document.body.textContent).toContain("Saved — applies to the next bill paid.");
  });

  it("is read-only for staff who can't change it, and hidden when settings can't be read", async () => {
    mockSettings();
    mounted = mount(BillPrintingPanel, { canEdit: false });
    await settle();
    expect(radio("always").closest("fieldset")?.disabled).toBe(true);
    expect(document.body.textContent).toContain("Only the owner or a manager can change this.");
    mounted.unmount();
    mounted = null;
    document.body.innerHTML = "";

    mockSettings(403);
    mounted = mount(BillPrintingPanel, { canEdit: true });
    await settle();
    expect(document.body.textContent).not.toContain("Bill printing");
  });
});
