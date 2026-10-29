// Leaving a ticket with its bill open never asks (quick-bill.md § Leaving an open bill): only a
// draft bill is discarded on the way out; everything else stays open.
import { describe, expect, it } from "vitest";

import { discardsOnLeave, dropsOnLeave, type LeaveBill } from "@/lib/pos/leaveBill";
import type { Order, OrderLine } from "@/lib/pos/types";

function bill(over: Partial<LeaveBill> = {}): LeaveBill {
  return {
    status: "open",
    number: "T-0042",
    amount_paid: "0.00",
    payments: [],
    pre_bill_printed_at: null,
    discount_value: "0.00",
    discount_amount: "0.00",
    service_charge_value: "0.00",
    service_charge_amount: "0.00",
    buyer_name: "",
    buyer_gstin: "",
    buyer_address: "",
    buyer_phone: "",
    is_no_charge: false,
    ...over,
  };
}

describe("discardsOnLeave", () => {
  it("drops a draft bill that holds every item of the ticket", () => {
    expect(discardsOnLeave(bill(), 0)).toBe(true);
  });

  it("drops one from an older API that leaves the optional fields out", () => {
    expect(discardsOnLeave({ status: "open", number: "T-1" }, 0)).toBe(true);
  });

  it("keeps a bill with money in it", () => {
    expect(discardsOnLeave(bill({ amount_paid: "100.00" }), 0)).toBe(false);
    expect(discardsOnLeave(bill({ payments: [{ id: "p1" } as never] }), 0)).toBe(false);
  });

  it("keeps a printed bill (the guest has it)", () => {
    expect(discardsOnLeave(bill({ pre_bill_printed_at: "2026-10-29T10:00:00Z" }), 0)).toBe(false);
  });

  it("keeps a counter pay-later bill even when its slip never printed", () => {
    expect(discardsOnLeave(bill({ pay_later: true }), 0)).toBe(false);
    expect(discardsOnLeave(bill({ pay_later: false }), 0)).toBe(true);
  });

  it("keeps what a fresh bill would not have", () => {
    expect(discardsOnLeave(bill({ discount_value: "10.00" }), 0)).toBe(false);
    expect(discardsOnLeave(bill({ discount_amount: "27.30" }), 0)).toBe(false);
    expect(discardsOnLeave(bill({ service_charge_value: "5.00" }), 0)).toBe(false);
    expect(discardsOnLeave(bill({ service_charge_amount: "13.65" }), 0)).toBe(false);
    expect(discardsOnLeave(bill({ buyer_gstin: "32AAAAA0000A1Z5" }), 0)).toBe(false);
    expect(discardsOnLeave(bill({ buyer_phone: "9876543210" }), 0)).toBe(false);
    expect(discardsOnLeave(bill({ is_no_charge: true }), 0)).toBe(false);
  });

  it("ignores blank customer fields", () => {
    expect(discardsOnLeave(bill({ buyer_name: "  " }), 0)).toBe(true);
  });

  it("keeps a seat or picked-items bill while other items wait", () => {
    expect(discardsOnLeave(bill(), 2)).toBe(false);
  });

  it("keeps an offline bill and ignores a bill that isn't open", () => {
    expect(discardsOnLeave(bill({ number: "OFFLINE" }), 0)).toBe(false);
    expect(discardsOnLeave(bill({ status: "closed" }), 0)).toBe(false);
  });
});

function ticket(lines: OrderLine[], over: Partial<Order> = {}): Order {
  return { id: "o1", number: "ORD-0002", status: "open", table: null, table_label: "Takeaway", invoice: null, lines, ...over };
}

function dish(over: Partial<OrderLine> = {}): OrderLine {
  return { id: "l1", name_snapshot: "Tea", quantity: "1", unit_price: "15.00", status: "pending", invoice: null, ...over };
}

// Leaving a ticket with no items (quick-bill.md § Leaving an empty bill): the server removes or
// cancels it, so it never stays as a "No items" order.
describe("dropsOnLeave", () => {
  it("drops a ticket with no items, or with every item removed", () => {
    expect(dropsOnLeave(ticket([]))).toBe(true);
    expect(dropsOnLeave(ticket([dish({ status: "void" })]))).toBe(true);
    expect(dropsOnLeave(ticket([dish({ status: "void" })], { status: "in_kitchen" }))).toBe(true);
  });

  it("keeps a ticket with an item on it", () => {
    expect(dropsOnLeave(ticket([dish()]))).toBe(false);
    expect(dropsOnLeave(ticket([dish({ status: "void" }), dish({ id: "l2", status: "preparing" })]))).toBe(false);
  });

  it("keeps a closed ticket and one with a bill", () => {
    expect(dropsOnLeave(ticket([], { status: "cancelled" }))).toBe(false);
    expect(dropsOnLeave(ticket([], { status: "billed" }))).toBe(false);
    expect(dropsOnLeave(ticket([], { invoice: "inv1" }))).toBe(false);
    expect(dropsOnLeave(ticket([dish({ status: "void", invoice: "inv1" })]))).toBe(false);
  });
});
