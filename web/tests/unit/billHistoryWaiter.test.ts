// Bill history waiter bits (docs/v2/types/staff-sales.md § UI): "Waiter: <username>" on each
// bill (Admin + POS) and the Admin-only Waiter filter (components/bills/BillHistory.tsx).
import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
}));

import { BillHistory } from "@/components/bills/BillHistory";
import type { ApiFn, Bill } from "@/lib/bills";

import { flush, mount, type Mounted } from "./renderHelpers";

function bill(id: string, over: Partial<Bill> = {}): Bill {
  return {
    id,
    number: `INV-${id}`,
    status: "closed",
    currency_code: "INR",
    subtotal: "100.00",
    tax_amount: "5.00",
    total: "105.00",
    closed_at: "2026-10-19T08:00:00Z",
    created_at: "2026-10-19T07:30:00Z",
    lines: [],
    payments: [],
    ...over,
  };
}

const STAFF = [
  { id: "u-anu", username: "anu", role: "waiter", is_active: true },
  { id: "u-old", username: "old", role: "waiter", is_active: false },
  { id: "u-kit", username: "kitchen1", role: "kitchen", is_active: true },
];

function fakeApi(bills: Bill[]) {
  const calls: string[] = [];
  const fn = vi.fn(async (path: string) => {
    calls.push(path);
    if (path.startsWith("/staff/")) return STAFF;
    if (path.startsWith("/billing/invoices/?")) return bills;
    throw new Error(`unexpected ${path}`);
  });
  return { api: fn as unknown as ApiFn, calls };
}

let view: Mounted | null = null;

afterEach(() => {
  view?.unmount();
  view = null;
});

function choose(select: HTMLSelectElement, value: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set?.call(select, value);
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

const waiterSelect = (root: HTMLElement) =>
  Array.from(root.querySelectorAll("label")).find((l) => l.textContent?.startsWith("Waiter"))?.querySelector("select") ??
  null;

describe("BillHistory waiter", () => {
  it("POS: shows the waiter on each bill, no filter and no staff call", async () => {
    const { api, calls } = fakeApi([
      bill("1", { taken_by: { id: "u-anu", username: "anu", role: "waiter" } }),
      bill("2", { taken_by: null }),
    ]);
    view = mount(BillHistory, { api, surface: "pos" as const });
    await flush();
    await flush();
    const waiters = Array.from(view.container.querySelectorAll(".bh-waiter")).map((el) => el.textContent);
    expect(waiters).toEqual(["Waiter: anu"]);
    expect(waiterSelect(view.container)).toBeNull();
    expect(calls.some((c) => c.startsWith("/staff/"))).toBe(false);
  });

  it("Admin: Waiter filter lists staff (no kitchen), marks inactive, and filters by taken_by", async () => {
    const { api, calls } = fakeApi([bill("1", { taken_by: { id: "u-anu", username: "anu", role: "waiter" } })]);
    view = mount(BillHistory, { api, surface: "admin" as const });
    await flush();
    await flush();
    const select = waiterSelect(view.container);
    expect(select).not.toBeNull();
    const options = Array.from((select as HTMLSelectElement).options).map((o) => [o.value, o.textContent]);
    expect(options).toEqual([
      ["", "All"],
      ["u-anu", "anu"],
      ["u-old", "old (inactive)"],
      ["none", "Not recorded"],
    ]);

    choose(select as HTMLSelectElement, "none");
    await flush();
    expect(calls.at(-1)).toContain("taken_by=none");
    choose(select as HTMLSelectElement, "u-anu");
    await flush();
    expect(calls.at(-1)).toContain("taken_by=u-anu");
    choose(select as HTMLSelectElement, "");
    await flush();
    expect(calls.at(-1)).not.toContain("taken_by");
  });

  it("Admin on an older API (bills without taken_by): no Waiter filter, no waiter line", async () => {
    const { api } = fakeApi([bill("1"), bill("2")]);
    view = mount(BillHistory, { api, surface: "admin" as const });
    await flush();
    await flush();
    expect(waiterSelect(view.container)).toBeNull();
    expect(view.container.querySelector(".bh-waiter")).toBeNull();
  });
});
