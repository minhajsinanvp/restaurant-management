// Superadmin → shop → Printers → Bill printing (quick-bill.md § Printing when a bill is paid):
// superadmin only since 2026-10-29.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OpsBillPrinting } from "@/components/admin/OpsBillPrinting";
import { clearOpsSession, setOpsSession } from "@/lib/admin/ops-session";

import { click, flush, mount, type Mounted } from "./renderHelpers";

type Call = { url: string; method: string; body: unknown };
let calls: Call[] = [];
let mounted: Mounted | null = null;

function json(status: number, body: unknown) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

function mockApi(getStatus = 200) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      const call = { url, method: init.method || "GET", body: init.body ? JSON.parse(String(init.body)) : undefined };
      calls.push(call);
      if (call.method === "PATCH") {
        return json(200, { ok: true, data: { paid_bill_print: (call.body as { paid_bill_print: string }).paid_bill_print } });
      }
      if (getStatus !== 200) return json(getStatus, { ok: false, data: null, error: { code: "forbidden", message: "No access" } });
      return json(200, { ok: true, data: { paid_bill_print: "always" } });
    }),
  );
}

async function settle() {
  for (let i = 0; i < 5; i += 1) await flush();
}

function radio(value: string): HTMLInputElement {
  const input = document.querySelector(`input[type="radio"][value="${value}"]`);
  if (!input) throw new Error(`no radio ${value}`);
  return input as HTMLInputElement;
}

function saveButton(): HTMLButtonElement {
  const btn = Array.from(document.querySelectorAll("button")).find((b) => b.textContent?.includes("Save bill printing"));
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

describe("OpsBillPrinting (Superadmin → Printers)", () => {
  it("shows the shop's choice, saves only on Save, to the ops endpoint", async () => {
    mockApi();
    mounted = mount(OpsBillPrinting, { shopId: "shop-1" });
    await settle();
    expect(calls[0].url).toContain("/ops/tenants/shop-1/bill-printing/");
    expect(document.body.textContent).toContain("Bill printing");
    expect(document.body.textContent).toContain("The shop owner doesn’t see this.");
    expect(radio("always").checked).toBe(true);
    expect(saveButton().disabled).toBe(true);

    click(radio("skip_after_pre_bill"));
    await settle();
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
    expect(saveButton().disabled).toBe(false);

    click(saveButton());
    await settle();
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch?.url).toContain("/ops/tenants/shop-1/bill-printing/");
    expect(patch?.body).toEqual({ paid_bill_print: "skip_after_pre_bill" });
    expect(radio("skip_after_pre_bill").checked).toBe(true);
    expect(saveButton().disabled).toBe(true);
    expect(document.body.textContent).toContain("Saved. Applies to the next bill paid.");
  });

  it("shows the error and no choices when it can't load", async () => {
    mockApi(403);
    mounted = mount(OpsBillPrinting, { shopId: "shop-1" });
    await settle();
    expect(document.body.textContent).toContain("No access");
    expect(document.querySelector('input[type="radio"]')).toBeNull();
  });
});
