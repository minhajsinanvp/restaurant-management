import { describe, expect, it, vi } from "vitest";

import { listBills, listBillsWithTotals, parseBillTotals, type ApiFn, type ApiMetaFn } from "@/lib/bills";

describe("bill list totals and Paid by filter", () => {
  it("sends method and asks for totals on the first page", async () => {
    const apiMeta = vi.fn(async () => ({
      data: [],
      meta: { totals: { count: 2, total: "300.00", paid: { cash: "100.00", upi: "200.00", card: "0.00", other: "0.00" } } },
    })) as unknown as ApiMetaFn;
    const res = await listBillsWithTotals(apiMeta, { status: "closed", method: "upi", from: "2026-10-24", to: "2026-10-24" });
    const path = (apiMeta as unknown as ReturnType<typeof vi.fn>).mock.calls[0][0] as string;
    expect(path).toContain("method=upi");
    expect(path).toContain("totals=1");
    expect(path).toContain("from=2026-10-24");
    expect(res.totals).toEqual({ count: 2, total: "300.00", paid: { cash: "100.00", upi: "200.00", card: "0.00", other: "0.00" } });
  });

  it("leaves method out when it is Any", async () => {
    const api = vi.fn(async () => []) as unknown as ApiFn;
    await listBills(api, { status: "closed", method: "" });
    expect((api as unknown as ReturnType<typeof vi.fn>).mock.calls[0][0]).not.toContain("method=");
  });

  it("no bar on an older API or an odd shape", () => {
    expect(parseBillTotals(undefined)).toBeNull();
    expect(parseBillTotals({ total: "1.00" })).toBeNull();
    expect(parseBillTotals({ count: 1, total: 5, paid: { cash: 5 } })).toEqual({
      count: 1,
      total: "5",
      paid: { cash: "5", upi: "0", card: "0", other: "0" },
    });
  });
});
