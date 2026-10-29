// Superadmin → shop → Cook times (service-speed.md § Superadmin cook times, 2026-10-29).
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OpsCookTimes } from "@/components/admin/OpsCookTimes";
import type { OpsCookTimeItem } from "@/lib/admin/cookTimes";
import { clearOpsSession, setOpsSession } from "@/lib/admin/ops-session";

import { click, flush, mount, type Mounted } from "./renderHelpers";

type Call = { url: string; method: string; body: unknown };
type Reply = { status: number; body: unknown };

let calls: Call[] = [];
let mounted: Mounted | null = null;

const BIRIYANI: OpsCookTimeItem = {
  id: "item-1",
  name: "Chicken biriyani",
  category_name: "Biriyani",
  cooking_time: true,
  cook_minutes: 12,
  normal_minutes: 14,
  normal_source: "learned",
  learned_minutes: 14,
  learned_lines: 32,
};
const TEA: OpsCookTimeItem = {
  id: "item-2",
  name: "Tea",
  category_name: "Drinks",
  cooking_time: true,
  cook_minutes: null,
  normal_minutes: null,
  normal_source: null,
  learned_minutes: null,
  learned_lines: 2,
};

function json(status: number, body: unknown) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

function fail(status: number, code: string, message: string, details: unknown = null) {
  return { status, body: { ok: false, data: null, error: { code, message, details }, meta: { request_id: "req-42" } } };
}

/**
 * `kitchen_screen` / items for the GET; `patch` answers a PATCH (default: the item with the body
 * merged in, as the server does); `upload` answers the sheet POST.
 */
function mockApi(opts: {
  kitchenScreen?: boolean;
  items?: OpsCookTimeItem[];
  getReply?: Reply;
  patch?: (itemId: string, body: Record<string, unknown>) => Reply;
  upload?: Reply;
} = {}) {
  calls = [];
  const items = opts.items ?? [BIRIYANI, TEA];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit = {}) => {
      const method = init.method || "GET";
      const body =
        init.body instanceof FormData ? init.body : init.body ? (JSON.parse(String(init.body)) as unknown) : undefined;
      calls.push({ url, method, body });
      if (method === "PATCH") {
        const itemId = url.split("/cook-times/")[1].replace(/\/$/, "");
        const patchBody = body as Record<string, unknown>;
        const reply = opts.patch
          ? opts.patch(itemId, patchBody)
          : { status: 200, body: { ok: true, data: { ...items.find((i) => i.id === itemId), ...patchBody } } };
        return json(reply.status, reply.body);
      }
      if (method === "POST") {
        const reply = opts.upload ?? { status: 200, body: { ok: true, data: { updated: 1, unchanged: 1 } } };
        return json(reply.status, reply.body);
      }
      if (opts.getReply) return json(opts.getReply.status, opts.getReply.body);
      return json(200, { ok: true, data: { kitchen_screen: opts.kitchenScreen ?? true, items } });
    }),
  );
}

async function settle() {
  for (let i = 0; i < 6; i += 1) await flush();
}

function byId<T extends HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`no #${id}`);
  return el as T;
}

function button(text: string): HTMLButtonElement {
  const btn = Array.from(document.querySelectorAll("button")).find((b) => b.textContent?.trim() === text);
  if (!btn) throw new Error(`no button "${text}"`);
  return btn as HTMLButtonElement;
}

function maybeButton(text: string): HTMLButtonElement | undefined {
  return Array.from(document.querySelectorAll("button")).find((b) => b.textContent?.trim() === text) as
    | HTMLButtonElement
    | undefined;
}

/** Set a React-controlled input's value the way typing does. */
function typeInto(el: HTMLInputElement, value: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function pickFile(el: HTMLInputElement, file: File) {
  act(() => {
    Object.defineProperty(el, "files", { value: [file], configurable: true });
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

const patches = () => calls.filter((c) => c.method === "PATCH");
const gets = () => calls.filter((c) => c.method === "GET");

beforeEach(() => setOpsSession("ops-t0ken", { id: "u1", email: "ops@meelmate.test" } as never));
afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  clearOpsSession();
  vi.unstubAllGlobals();
});

describe("OpsCookTimes (Superadmin → shop → Cook times)", () => {
  it("lists every item with its switch, minutes and learned time", async () => {
    mockApi();
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    expect(document.body.textContent).toContain("Loading…");
    await settle();
    expect(calls[0].url).toContain("/ops/tenants/shop-1/cook-times/");
    const text = document.body.textContent ?? "";
    expect(text).toContain("Chicken biriyani");
    expect(text).toContain("Biriyani · Learned 14 min (32 orders)");
    expect(text).toContain("~14 min (learned)");
    expect(text).toContain("Learns from sales");
    expect(text).not.toContain("Learned null");
    expect(text).not.toContain("Needs the Kitchen screen");
    expect(byId<HTMLInputElement>("ops-cook-item-1").checked).toBe(true);
    expect(byId<HTMLInputElement>("ops-cook-min-item-1").value).toBe("12");
    expect(byId<HTMLInputElement>("ops-cook-min-item-2").value).toBe("");
    expect(maybeButton("Save")).toBeUndefined();
  });

  it("says the Kitchen screen is needed when it is off, and still lists the items", async () => {
    mockApi({ kitchenScreen: false });
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    expect(document.body.textContent).toContain("Needs the Kitchen screen: nothing is measured until it is on.");
    expect(document.body.textContent).toContain("Chicken biriyani");
  });

  it("shows the error with its Ref when the list can't load", async () => {
    mockApi({ getReply: fail(403, "forbidden", "Platform staff only.") });
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    expect(document.body.textContent).toContain("Platform staff only.");
    expect(document.body.textContent).toContain("Ref: req-42");
    expect(document.getElementById("ops-cook-item-1")).toBeNull();
    expect(maybeButton("Try again")).toBeDefined();
  });

  it("says so when the shop has no menu items", async () => {
    mockApi({ items: [] });
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    expect(document.body.textContent).toContain("No menu items yet");
  });

  it("the Cooking time switch saves at once", async () => {
    mockApi();
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    click(byId("ops-cook-item-2"));
    await settle();
    expect(patches()).toHaveLength(1);
    expect(patches()[0].url).toContain("/ops/tenants/shop-1/cook-times/item-2/");
    expect(patches()[0].body).toEqual({ cooking_time: false });
    expect(byId<HTMLInputElement>("ops-cook-item-2").checked).toBe(false);
    expect(document.body.textContent).toContain("No cooking time");
    expect(document.body.textContent).toContain("Tea: no cooking time (left out of kitchen time).");
  });

  it("a refused switch turns back and shows why", async () => {
    mockApi({ patch: () => fail(404, "not_found", "Item not found.") });
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    click(byId("ops-cook-item-1"));
    await settle();
    expect(byId<HTMLInputElement>("ops-cook-item-1").checked).toBe(true);
    expect(document.body.textContent).toContain("Item not found. (Ref: req-42)");
  });

  it("minutes: Save shows when changed, checks 1–180, sends the number or null", async () => {
    mockApi();
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    const box = byId<HTMLInputElement>("ops-cook-min-item-2");

    typeInto(box, "200");
    expect(document.body.textContent).toContain("Between 1 and 180 minutes");
    expect(button("Save").disabled).toBe(true);
    expect(box.getAttribute("aria-invalid")).toBe("true");

    typeInto(box, "15");
    expect(document.body.textContent).not.toContain("Between 1 and 180 minutes");
    expect(button("Save").disabled).toBe(false);
    click(button("Save"));
    await settle();
    expect(patches()).toHaveLength(1);
    expect(patches()[0].url).toContain("/ops/tenants/shop-1/cook-times/item-2/");
    expect(patches()[0].body).toEqual({ cook_minutes: 15 });
    expect(byId<HTMLInputElement>("ops-cook-min-item-2").value).toBe("15");
    expect(maybeButton("Save")).toBeUndefined();
    expect(document.body.textContent).toContain("Tea: 15 min saved.");

    // Blank = learn from sales.
    typeInto(byId<HTMLInputElement>("ops-cook-min-item-1"), "");
    click(button("Save"));
    await settle();
    expect(patches()[1].body).toEqual({ cook_minutes: null });
    expect(document.body.textContent).toContain("Chicken biriyani: minutes cleared, learns from sales.");
  });

  it("minutes typed back to the saved value leave nothing to save", async () => {
    mockApi();
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    const box = byId<HTMLInputElement>("ops-cook-min-item-1");
    typeInto(box, "13");
    expect(maybeButton("Save")).toBeDefined();
    typeInto(box, "12");
    expect(maybeButton("Save")).toBeUndefined();
  });

  it("minutes refused: the server's message shows and the typed value stays", async () => {
    mockApi({
      patch: () => fail(400, "validation_error", "Invalid input.", { cook_minutes: ["Ensure this value is less than or equal to 180."] }),
    });
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    typeInto(byId<HTMLInputElement>("ops-cook-min-item-2"), "20");
    click(button("Save"));
    await settle();
    expect(document.body.textContent).toContain("Ensure this value is less than or equal to 180. (Ref: req-42)");
    expect(byId<HTMLInputElement>("ops-cook-min-item-2").value).toBe("20");
    expect(maybeButton("Save")).toBeDefined();
  });

  it("upload: row errors are listed and nothing reloads", async () => {
    mockApi({
      upload: fail(400, "sheet_errors", "3 rows need fixing.", [
        { row: 3, message: "Minutes must be 1–180" },
        { row: 7, message: "No item with this name" },
      ]),
    });
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    click(button("Upload sheet"));
    const file = document.querySelector<HTMLInputElement>('input[type="file"]');
    if (!file) throw new Error("no file input");
    pickFile(file, new File(["ID,Item"], "cook-times.xlsx"));
    click(button("Upload"));
    await settle();

    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toContain("/ops/tenants/shop-1/cook-times/");
    expect(post?.body).toBeInstanceOf(FormData);
    expect((post?.body as FormData).get("file")).toBeInstanceOf(File);
    const list = document.querySelector('[aria-label="Rows to fix"]');
    expect(list?.textContent).toContain("Row 3");
    expect(list?.textContent).toContain("Minutes must be 1–180");
    expect(list?.textContent).toContain("Row 7");
    expect(document.body.textContent).toContain("nothing was saved");
    expect(gets()).toHaveLength(1);
  });

  it("upload: a wrong file shows the file error", async () => {
    mockApi({ upload: fail(400, "validation_error", "Invalid input.", { file: ["Upload an .xlsx or .csv file."] }) });
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    click(button("Upload sheet"));
    const file = document.querySelector<HTMLInputElement>('input[type="file"]');
    if (!file) throw new Error("no file input");
    pickFile(file, new File(["x"], "menu.pdf"));
    click(button("Upload"));
    await settle();
    expect(document.body.textContent).toContain("Upload an .xlsx or .csv file. (Ref: req-42)");
  });

  it("upload: a saved sheet reloads the list", async () => {
    mockApi({ upload: { status: 200, body: { ok: true, data: { updated: 2, unchanged: 5 } } } });
    mounted = mount(OpsCookTimes, { shopId: "shop-1" });
    await settle();
    click(button("Upload sheet"));
    const file = document.querySelector<HTMLInputElement>('input[type="file"]');
    if (!file) throw new Error("no file input");
    pickFile(file, new File(["ID,Item"], "cook-times.xlsx"));
    click(button("Upload"));
    await settle();
    expect(document.body.textContent).toContain("Saved: 2 items updated, 5 unchanged.");
    expect(gets()).toHaveLength(2);
  });
});
