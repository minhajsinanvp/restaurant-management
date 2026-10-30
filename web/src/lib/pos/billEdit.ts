"use client";

/**
 * Edit items on a printed (open) bill — quick-bill.md § Edit items on a printed bill.
 *
 * One hook for Counter and the ticket, so both screens change a printed bill the same way: the
 * bill's own rows get − / + / bin (`keep`), menu taps add new rows (the caller's `newLines`),
 * something taken off needs a reason (and, for a cashier with the shop's PIN switch on, a
 * manager PIN typed on the screen), and one `quick-edit` call saves it all — never half changed.
 */
import { useCallback, useMemo, useRef, useState } from "react";

import {
  APPROVAL_HEADER,
  isApprovalCancelled,
  requestManagerApproval,
  withManagerApproval,
} from "@/lib/managerApproval";
import { formatCurrency, moneyUnits, unitsToMoney } from "@/lib/money";
import { api, ApiError } from "@/lib/pos/api";
import {
  buildQuickSaleBody,
  estimateQuickTotal,
  type QuickCartLine,
  type QuickDiscount,
  type QuickTaxContext,
  type QuickTotals,
} from "@/lib/pos/quickBill";
import { postQuickEdit } from "@/lib/pos/quickSale";
import {
  billDiscount,
  billRowToLine,
  keptQty,
  removedCount,
  removedValue,
  removeNeedsPin,
  removeRows,
  remainingLines,
  wouldEmptyBill,
  type BillRow,
  type KeepMap,
  type RemovableLine,
} from "@/lib/pos/removeItems";
import type { Invoice, Order } from "@/lib/pos/types";

export const EDIT_OFFLINE_MESSAGE = "You're offline — editing a bill needs a connection.";

/** The open bill being changed. */
export type EditTarget = {
  invoiceId: string;
  orderId: string;
  /** "Token 3" / "Table T2" for the slip. */
  token: string;
  /** The PIN pad's description ("Token 3 · Counter"). */
  title: string;
  takeaway: boolean;
  /** Rows on the bill: − / + / bin lower them (`keep`), menu taps add new ones (`newLines`). */
  lines: RemovableLine[];
  total: string;
  currency: string;
  /** The bill charges packing (`packing_applied`) / prices include GST: the estimate follows it. */
  packing: boolean;
  pricesIncludeTax: boolean;
  /** Bill of supply (no GST to move) and the bill's own discount, for the estimate. */
  billOfSupply: boolean;
  discount: QuickDiscount | null;
};

/** `GET /billing/invoices/<id>/` with the fields Edit items reads. */
export type EditInvoice = Invoice & { lines?: BillRow[]; packing_applied?: boolean; prices_include_tax?: boolean };

/** The bill as an edit target. */
export function editTargetFrom(
  inv: EditInvoice,
  o: { orderId: string; token: string; title: string; takeaway: boolean; currency: string },
): EditTarget {
  return {
    invoiceId: inv.id,
    orderId: o.orderId,
    token: o.token,
    title: o.title,
    takeaway: o.takeaway || !!inv.packing_applied,
    lines: (inv.lines ?? []).map(billRowToLine),
    total: inv.total,
    currency: inv.currency_code || o.currency,
    packing: !!inv.packing_applied,
    pricesIncludeTax: !!inv.prices_include_tax,
    billOfSupply: inv.document_type === "bill_of_supply",
    discount: billDiscount(inv),
  };
}

/**
 * The bill fresh from the server (it may be an old bill, or changed on another screen); null
 * when it was paid or cancelled meanwhile.
 */
export async function loadEditTarget(
  invoiceId: string,
  o: { orderId: string; token: string; title: string; takeaway: boolean; currency: string },
): Promise<EditTarget | null> {
  return (await loadOpenBill(invoiceId, o))?.target ?? null;
}

/** The open bill with its rows (Counter shows a bill picked from Unpaid bills); null when closed. */
export async function loadOpenBill(
  invoiceId: string,
  o: { orderId: string; token: string; title: string; takeaway: boolean; currency: string },
): Promise<{ invoice: EditInvoice; target: EditTarget } | null> {
  const inv = await api<EditInvoice>(`/billing/invoices/${invoiceId}/`);
  if (inv.status !== "open") return null;
  return { invoice: inv, target: editTargetFrom(inv, o) };
}

type EditSettings = (QuickTaxContext & { manager_pin_required?: boolean }) | null;

/** The device's tax context for an open bill: the bill's own packing, GST-inclusive prices and type. */
function billTaxContext(target: EditTarget, settings: EditSettings, taxEnabled: boolean | undefined): QuickTaxContext {
  return {
    ...(settings ?? { currency_code: target.currency }),
    tax_enabled: target.billOfSupply ? false : taxEnabled,
    currency_code: target.currency,
    prices_include_tax: target.pricesIncludeTax,
    packing_charge_enabled: target.packing,
  };
}

/**
 * The open bill as the slip draws it: the device's totals for its rows, and `exact` when they
 * come to the bill's own total (else the slip shows the total only, no GST line).
 */
export function billPicture(
  target: EditTarget,
  settings: EditSettings,
  taxEnabled: boolean | undefined,
): { totals: QuickTotals; exact: boolean } {
  const totals = estimateQuickTotal(target.lines, billTaxContext(target, settings, taxEnabled), {
    parcel: target.packing,
    discount: target.discount,
  });
  return { totals, exact: moneyUnits(totals.total) === moneyUnits(target.total) };
}

/** Saved: the server's order and bill, plus the device's picture of it for the printed panel. */
export type BillEditSaved = {
  order: Order;
  invoice: Invoice;
  preBillJobId: string | null;
  /** What stays of the bill's rows, then the new rows. */
  lines: QuickCartLine[];
  totals: QuickTotals;
  /** The device's GST split matched the bill before the change (else show the total only). */
  exact: boolean;
};

export type BillEditOutcome =
  | { ok: true; saved: BillEditSaved }
  | {
      ok: false;
      /** What to show; null = the manager closed the PIN pad (nothing to say). */
      error: string | null;
      /** The request went out with the key (a later change then needs a new key). */
      sent: boolean;
      /** The server refused it: nothing was saved, so the next try needs a new key. */
      refused: boolean;
      /** The bill can't be edited any more (paid, split, changed): edit mode closed. */
      closed: boolean;
      err?: unknown;
    };

export function useBillEdit({
  newLines,
  settings,
  taxEnabled,
  selfApproves,
}: {
  /** New rows from menu taps (Counter: its cart). */
  newLines: readonly QuickCartLine[];
  settings: EditSettings;
  /** Tax (GST) switch: off → no GST in the estimate. */
  taxEnabled: boolean | undefined;
  /** Owner / manager: no PIN box. */
  selfApproves: boolean;
}) {
  const [editing, setEditing] = useState<EditTarget | null>(null);
  /** What stays of each bill row (invoice line id → qty). */
  const [keep, setKeep] = useState<KeepMap>({});
  const [reason, setReason] = useState("");
  const [pin, setPin] = useState("");
  const reasonRef = useRef<HTMLInputElement>(null);
  const pinRef = useRef<HTMLInputElement>(null);

  /**
   * The bill's total moved by what the device works out for the change (rows lowered or
   * removed, new rows added), with the bill's own packing / GST-inclusive / discount. `exact`:
   * the device's figure matched the bill before, so its GST line can be shown.
   */
  const estimate = useMemo(() => {
    if (!editing) return null;
    const ctx = billTaxContext(editing, settings, taxEnabled);
    const opts = { parcel: editing.packing, discount: editing.discount };
    const { totals: before, exact } = billPicture(editing, settings, taxEnabled);
    const stay = remainingLines(editing.lines, keep);
    const after = estimateQuickTotal([...stay, ...newLines], ctx, opts);
    const totalUnits = moneyUnits(editing.total) + moneyUnits(after.total) - moneyUnits(before.total);
    return { stay, totals: { ...after, total: unitsToMoney(totalUnits) }, exact };
  }, [editing, keep, newLines, settings, taxEnabled]);

  const remove = editing ? removeRows(editing.lines, keep) : [];
  const changed = newLines.length > 0 || remove.length > 0;
  /** Every bill row off and nothing new: the server refuses it (cancel the order instead). */
  const empty = !!editing && newLines.length === 0 && wouldEmptyBill(editing.lines, keep);
  const needsPin = remove.length > 0 && removeNeedsPin(selfApproves, settings);
  /** By invoice line key (`bill:<id>`), for the slip's − / + / bin. */
  const kept = useMemo(() => {
    const out: Record<string, number> = {};
    for (const line of editing?.lines ?? []) out[line.key] = keptQty(line, keep);
    return out;
  }, [editing, keep]);

  // Stable, so a screen can end edit mode from an effect (another ticket opened).
  const begin = useCallback((target: EditTarget) => {
    setEditing(target);
    setKeep({});
    setReason("");
    setPin("");
  }, []);

  const end = useCallback(() => {
    setEditing(null);
    setKeep({});
    setReason("");
    setPin("");
  }, []);

  /** − / + / bin on a bill row; false when nothing changed (unknown row). */
  function setRow(key: string, next: (line: RemovableLine, kept: number) => number): boolean {
    const line = editing?.lines.find((l) => l.key === key);
    if (!line) return false;
    setKeep((prev) => ({ ...prev, [line.invoiceLineId]: next(line, keptQty(line, prev)) }));
    return true;
  }

  /** Why the edit can't be saved yet (the field to fix gets the focus), or null. */
  function problem(): string | null {
    if (!changed) return "Tap menu items to add, or − to take off.";
    if (empty) return "That is every item. To cancel the whole bill, cancel the order on its ticket.";
    if (remove.length > 0 && reason.trim().length < 3) {
      reasonRef.current?.focus();
      return "Pick or type a reason for what comes off.";
    }
    if (needsPin && !/^\d{4,6}$/.test(pin)) {
      pinRef.current?.focus();
      return "Ask a manager to type their PIN (4–6 digits).";
    }
    return null;
  }

  /**
   * Save the edit (`quick-edit`): new rows and rows taken off in one go. A cashier's PIN is
   * checked first (`/auth/manager-approval/`); a server that asks anyway (the switch changed
   * meanwhile) gets the keypad. Success ends edit mode; the caller clears its new rows.
   */
  async function save(printPreBill: boolean, clientUuid: string): Promise<BillEditOutcome> {
    const target = editing;
    if (!target || !estimate) return { ok: false, error: null, sent: false, refused: false, closed: false };
    const why = problem();
    if (why) return { ok: false, error: why, sent: false, refused: false, closed: false };
    const value = removedValue(target.lines, keep);
    const taken = removedCount(target.lines, keep);
    const binding = { objectType: "Invoice", objectId: target.invoiceId, amount: value };
    let pinHeaders: Record<string, string> = {};
    if (needsPin) {
      try {
        const ok = await requestManagerApproval("remove_bill_items", pin, "pos", binding);
        pinHeaders = { [APPROVAL_HEADER]: ok.approval_token };
      } catch (err) {
        setPin("");
        pinRef.current?.focus();
        if (err instanceof ApiError && (err.status === 0 || err.code === "network_error")) {
          return { ok: false, error: EDIT_OFFLINE_MESSAGE, sent: false, refused: false, closed: false };
        }
        const msg = err instanceof Error ? err.message : "";
        const error = /invalid_pin|incorrect manager pin/i.test(msg) || !msg ? "Wrong PIN. Try again." : msg;
        return { ok: false, error, sent: false, refused: false, closed: false };
      }
    }
    try {
      const res = await withManagerApproval(
        "remove_bill_items",
        (headers) =>
          postQuickEdit({
            orderId: target.orderId,
            add: newLines.length ? buildQuickSaleBody(newLines, { clientUuid, action: "bill" }).lines : [],
            remove,
            reason: reason.trim(),
            printPreBill,
            clientUuid,
            headers: { ...pinHeaders, ...headers },
          }),
        {
          title: "Edit items",
          description: `${target.title}: ${taken} item${taken === 1 ? "" : "s"} off (${formatCurrency(value, target.currency)})`,
          ...binding,
        },
      );
      const saved: BillEditSaved = {
        ...res,
        lines: [...estimate.stay, ...newLines],
        totals: estimate.totals,
        exact: estimate.exact,
      };
      end();
      return { ok: true, saved };
    } catch (err) {
      if (isApprovalCancelled(err)) return { ok: false, error: null, sent: true, refused: false, closed: false };
      if (err instanceof ApiError && (err.status === 0 || err.code === "network_error")) {
        return { ok: false, error: EDIT_OFFLINE_MESSAGE, sent: true, refused: false, closed: false, err };
      }
      const closed = err instanceof ApiError && ["bill_not_open", "split_bill", "bill_changed"].includes(err.code);
      if (closed) end();
      const error = err instanceof ApiError ? err.message : "Could not save the bill — try again";
      return { ok: false, error, sent: true, refused: true, closed, err };
    }
  }

  return {
    editing,
    begin,
    end,
    keep,
    kept,
    setRow,
    reason,
    setReason,
    pin,
    setPin,
    reasonRef,
    pinRef,
    estimate,
    remove,
    changed,
    empty,
    needsPin,
    problem,
    save,
  };
}

export type BillEdit = ReturnType<typeof useBillEdit>;
