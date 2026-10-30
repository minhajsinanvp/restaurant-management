// Bills & refunds `?bill=<id>` (reporting.md § Orders history "UI": a card opens its bill):
// BillHistory's `initialBillId` opens that bill once on mount; without it nothing opens.
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
}));

import { BillHistory } from "@/components/bills/BillHistory";
import type { ApiFn, Bill } from "@/lib/bills";

import { flush, mount, type Mounted } from "./renderHelpers";

const ID = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b";

function bill(id: string, over: Partial<Bill> = {}): Bill {
  return {
    id,
    number: `INV-${id.slice(0, 4)}`,
    status: "closed",
    currency_code: "INR",
    subtotal: "100.00",
    tax_amount: "5.00",
    total: "105.00",
    closed_at: "2026-10-31T08:00:00Z",
    created_at: "2026-10-31T07:30:00Z",
    lines: [],
    payments: [],
    ...over,
  };
}

function fakeApi() {
  const calls: string[] = [];
  const fn = vi.fn(async (path: string) => {
    calls.push(path);
    if (path.startsWith("/staff/")) return [];
    if (path.startsWith("/billing/invoices/?")) return [];
    if (path === `/billing/invoices/${ID}/`) return bill(ID);
    if (path === `/billing/invoices/${ID}/credit-notes/`) {
      return { credit_notes: [], lines: [], credited_total: "0.00", remaining_total: "105.00" };
    }
    throw new Error(`unexpected ${path}`);
  });
  return { api: fn as unknown as ApiFn, calls };
}

let view: Mounted | null = null;

afterEach(() => {
  view?.unmount();
  view = null;
});

async function settle() {
  for (let i = 0; i < 4; i++) await flush();
}

describe("BillHistory initialBillId", () => {
  it("opens the linked bill once, even when the list doesn't show it", async () => {
    const { api, calls } = fakeApi();
    view = mount(BillHistory, { api, surface: "admin" as const, initialBillId: ID });
    await settle();
    expect(calls.filter((c) => c === `/billing/invoices/${ID}/`)).toHaveLength(1);
    expect(view.container.querySelector(".bh-detail")?.getAttribute("aria-label")).toContain("INV-6f1c");
  });

  it("opens nothing without it (POS and a plain Bills page)", async () => {
    const { api, calls } = fakeApi();
    view = mount(BillHistory, { api, surface: "pos" as const });
    await settle();
    expect(calls.some((c) => c.startsWith(`/billing/invoices/${ID}`))).toBe(false);
    expect(view.container.querySelector(".bh-detail")).toBeNull();
  });
});
