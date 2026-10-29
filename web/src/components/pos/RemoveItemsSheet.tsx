"use client";

import "@/styles/remove-items.css";

import Link from "next/link";
import { useEffect, useId, useMemo, useRef, useState } from "react";

import { VOID_REASONS } from "@/components/pos/ReasonSheet";
import { unpaidBillTitle } from "@/components/pos/UnpaidBills";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { formatCurrency, moneyUnits, unitsToMoney } from "@/lib/money";
import { api, ApiError } from "@/lib/pos/api";
import { newClientUuid } from "@/lib/pos/offline/outbox";
import {
  estimateQuickTotal,
  QUICK_TAKEAWAY_LABEL,
  type QuickCartLine,
  type QuickDiscount,
  type QuickTaxContext,
  type QuickTotals,
} from "@/lib/pos/quickBill";
import type { UnpaidBill } from "@/lib/pos/quickSale";
import {
  billDiscount,
  billRowToLine,
  keptQty,
  postQuickRemove,
  remainingLines,
  removedCount,
  removedValue,
  removeNeedsPin,
  removeRows,
  stepKeep,
  wouldEmptyBill,
  type BillRow,
  type KeepMap,
  type RemovableLine,
} from "@/lib/pos/removeItems";
import type { Invoice, Order } from "@/lib/pos/types";
import { isManagerRole } from "@/lib/roles";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useOnline } from "@/lib/ui/useOnline";
import { useDialog } from "@/lib/useDialog";

/** What the counter needs to show the updated bill in the printed-bill panel. */
export type RemoveItemsResult = {
  order: Order;
  invoice: Invoice;
  /** What stays, as cart lines (the panel's slip). */
  lines: QuickCartLine[];
  /** The device's figures for those lines; `exact` = they match the server's total. */
  totals: QuickTotals;
  exact: boolean;
  parcel: boolean;
  printed: boolean;
  /** The bill's own discount (it stays on the bill), for the panel's discount line. */
  discount: QuickDiscount | null;
};

type Loaded = {
  invoice: Invoice & { lines?: BillRow[]; packing_applied?: boolean; prices_include_tax?: boolean };
  lines: RemovableLine[];
  settings: (QuickTaxContext & { manager_pin_required?: boolean; manager_pin_skip?: string[] }) | null;
};

const OFFLINE = "You're offline. Removing items changes the bill on the server, so it needs a connection.";

/**
 * **− Remove items** on a printed, unpaid bill (quick-bill.md § Remove items from a printed bill).
 * Loads the bill, lets the cashier lower each row (− / +, or the bin for all of it), asks a
 * reason, then `quick-remove` — through the manager PIN pad when the shop asks for it. The
 * `ld-*` sheet look, like the discount sheet.
 */
export function RemoveItemsSheet({
  bill,
  role,
  onDone,
  onClose,
}: {
  bill: UnpaidBill;
  role: string | null;
  onDone: (result: RemoveItemsResult) => void;
  /** `changed`: the bill moved on meanwhile (paid, discarded): refresh the unpaid list. */
  onClose: (changed: boolean) => void;
}) {
  const titleId = useId();
  const reasonId = useId();
  const hintId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const online = useOnline();
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [keep, setKeep] = useState<KeepMap>({});
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const attemptKey = useRef<string | null>(null);
  const currency = bill.currency_code || "INR";
  const money = (v: string | number | null | undefined) => formatCurrency(v, currency);

  useDialog(sheetRef, () => onClose(stale), { canClose: !busy });
  const backdrop = useBackdropDismiss(() => onClose(stale), !busy);

  useEffect(() => {
    let live = true;
    Promise.all([
      api<Loaded["invoice"]>(`/billing/invoices/${bill.id}/`),
      api<NonNullable<Loaded["settings"]>>("/tenant/settings/").catch(() => null),
    ])
      .then(([invoice, settings]) => {
        if (!live) return;
        if (invoice.status !== "open") {
          setStale(true);
          setError("This bill was already paid or cancelled.");
          return;
        }
        setLoaded({ invoice, lines: (invoice.lines ?? []).map(billRowToLine), settings });
      })
      .catch((err) => {
        if (live) setError(err instanceof ApiError ? err.message : "Could not open the bill — check your connection");
      });
    return () => {
      live = false;
    };
  }, [bill.id]);

  const lines = useMemo(() => loaded?.lines ?? [], [loaded]);
  const rows = removeRows(lines, keep);
  const count = removedCount(lines, keep);
  const value = removedValue(lines, keep);
  const empty = wouldEmptyBill(lines, keep);
  const needsPin = removeNeedsPin(isManagerRole(role), loaded?.settings ?? null);
  const trimmed = reason.trim();

  /** New total: the bill's own total moved by what the device works out for the change. */
  const estimate = useMemo(() => {
    if (!loaded) return null;
    const ctx: QuickTaxContext = {
      ...(loaded.settings ?? { currency_code: currency }),
      currency_code: currency,
      prices_include_tax: !!loaded.invoice.prices_include_tax,
      packing_charge_enabled: !!loaded.invoice.packing_applied,
      // A Bill of supply (Tax switch off, composition, unregistered) carries no GST to move.
      ...(loaded.invoice.document_type === "bill_of_supply" ? { tax_enabled: false } : {}),
    };
    const parcel = !!loaded.invoice.packing_applied;
    const discount = billDiscount(loaded.invoice);
    const before = estimateQuickTotal(loaded.lines, ctx, { parcel, discount });
    const stay = remainingLines(loaded.lines, keep);
    const after = estimateQuickTotal(stay, ctx, { parcel, discount });
    const exact = moneyUnits(before.total) === moneyUnits(loaded.invoice.total);
    const total = unitsToMoney(moneyUnits(loaded.invoice.total) + moneyUnits(after.total) - moneyUnits(before.total));
    return { stay, totals: after, total, exact, discount };
  }, [loaded, keep, currency]);

  const invalid = !loaded
    ? "Loading the bill…"
    : rows.length === 0
      ? "Tap − on what comes off."
      : empty
        ? null
        : trimmed.length < 3
          ? "Pick or type a reason."
          : null;
  // While loading, the list's own "Loading the bill…" says it.
  const hint = !online || stale || !loaded ? null : invalid ? invalid : needsPin ? "Needs a manager PIN." : null;
  const canSubmit = online && !stale && !busy && !invalid && !empty;

  function setRow(line: RemovableLine, next: number) {
    if (busy) return;
    attemptKey.current = null;
    setError(null);
    setKeep((prev) => ({ ...prev, [line.invoiceLineId]: next }));
  }

  async function submit(printPreBill: boolean) {
    if (!loaded || !bill.order_id || !canSubmit || !estimate) return;
    const key = attemptKey.current ?? newClientUuid();
    attemptKey.current = key;
    setBusy(true);
    setError(null);
    const what = `${count} item${count === 1 ? "" : "s"}`;
    try {
      const res = await withManagerApproval(
        "remove_bill_items",
        (headers) =>
          postQuickRemove({
            orderId: bill.order_id as string,
            lines: rows,
            reason: trimmed,
            printPreBill,
            clientUuid: key,
            headers,
          }),
        {
          title: "Remove items from a bill",
          description: `${unpaidBillTitle(bill)}: ${what} off (${money(value)})`,
          objectType: "Invoice",
          objectId: bill.id,
          amount: value,
        },
      );
      onDone({
        order: res.order,
        invoice: res.invoice,
        lines: estimate.stay,
        totals: estimate.totals,
        exact: estimate.exact && moneyUnits(estimate.total) === moneyUnits(res.invoice.total),
        parcel: !!loaded.invoice.packing_applied || bill.label === QUICK_TAKEAWAY_LABEL,
        printed: printPreBill,
        discount: estimate.discount,
      });
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      attemptKey.current = null;
      if (err instanceof ApiError && (err.status === 0 || err.code === "network_error")) {
        setError(OFFLINE);
        return;
      }
      if (err instanceof ApiError && ["bill_not_open", "split_bill", "bill_changed"].includes(err.code)) {
        setStale(true);
      }
      setError(err instanceof ApiError ? err.message : "Could not remove the items — try again");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel ld-sheet ri-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-busy={busy || undefined}
        tabIndex={-1}
      >
        <h2 id={titleId} className="ld-title">
          Remove items
        </h2>
        <p className="muted ld-sub">
          {unpaidBillTitle(bill)} · bill {money(loaded?.invoice.total ?? bill.total)}
        </p>

        {!online ? (
          <div className="tm-offline" role="status">
            {OFFLINE}
          </div>
        ) : null}

        {!loaded ? (
          error ? null : <p className="muted ri-loading">Loading the bill…</p>
        ) : (
          <ul className="ri-rows" aria-label="Items on the bill">
            {lines.map((line) => {
              const kept = keptQty(line, keep);
              const off = Math.round((line.qty - kept) * 1000) / 1000;
              const state = kept === 0 ? " is-gone" : off > 0 ? " is-changed" : "";
              return (
                <li key={line.key} className={`ri-row${state}`}>
                  <div className="ri-row__main">
                    <span className="ri-row__name">{line.name}</span>
                    {line.modifier_names.length ? (
                      <span className="ri-row__sub">+ {line.modifier_names.join(" + ")}</span>
                    ) : null}
                    <span className="ri-row__sub">
                      {line.qty} × {money(line.unit_price)}
                    </span>
                  </div>
                  <span className="ri-row__off" aria-live="polite">
                    {off > 0 ? (kept === 0 ? "Removed" : `−${off}`) : ""}
                  </span>
                  <div className="ri-step" role="group" aria-label={`${line.name}: how many stay`}>
                    <button
                      type="button"
                      disabled={busy || stale || kept <= 0}
                      aria-label={`One less ${line.name}`}
                      onClick={() => setRow(line, stepKeep(kept, line.qty, -1))}
                    >
                      −
                    </button>
                    <span>{kept}</span>
                    <button
                      type="button"
                      disabled={busy || stale || kept >= line.qty}
                      aria-label={`Put back one ${line.name}`}
                      onClick={() => setRow(line, stepKeep(kept, line.qty, 1))}
                    >
                      +
                    </button>
                  </div>
                  <button
                    type="button"
                    className="btn btn-void ri-row__all"
                    disabled={busy || stale}
                    aria-pressed={kept === 0}
                    aria-label={kept === 0 ? `Keep all ${line.name}` : `Remove all ${line.name}`}
                    title={kept === 0 ? "Keep it" : "Remove all of it"}
                    onClick={() => setRow(line, kept === 0 ? line.qty : 0)}
                  >
                    {kept === 0 ? (
                      <span aria-hidden="true">↺</span>
                    ) : (
                      <svg
                        width="18"
                        height="18"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2.2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                        focusable="false"
                      >
                        <polyline points="3 6 5 6 21 6" />
                        <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                        <line x1="10" y1="11" x2="10" y2="17" />
                        <line x1="14" y1="11" x2="14" y2="17" />
                      </svg>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        {empty ? (
          <p className="ri-empty" role="status">
            That is every item. To cancel the whole bill,{" "}
            {bill.order_id ? <Link href={`/pos/ticket/${bill.order_id}`}>open the ticket</Link> : "open the ticket"} and
            cancel the order.
          </p>
        ) : null}

        {loaded && rows.length > 0 && !empty ? (
          <>
            <div className="ld-reason">
              <span className="ld-label" id={`${reasonId}-presets`}>
                Reason
              </span>
              <div className="disc-reason-chips" role="group" aria-labelledby={`${reasonId}-presets`}>
                {VOID_REASONS.map((r) => (
                  <button
                    key={r}
                    type="button"
                    className="disc-reason-chip"
                    aria-pressed={reason === r}
                    disabled={busy || stale}
                    onClick={() => setReason(r)}
                  >
                    {r}
                  </button>
                ))}
              </div>
              <label htmlFor={reasonId} className="sr-only">
                Reason (at least 3 characters)
              </label>
              <input
                id={reasonId}
                className="ld-input ld-input--reason"
                placeholder="Or type a reason"
                value={reason}
                maxLength={255}
                disabled={busy || stale}
                onChange={(e) => setReason(e.target.value)}
              />
            </div>

            <p className="ld-preview ri-preview" aria-live="polite">
              <span className="ri-preview__off">
                −{count} item{count === 1 ? "" : "s"} · {money(value)}
              </span>
              <span className="ld-preview__amounts">
                <span className="ri-preview__label">New total</span>
                <strong>{estimate ? money(estimate.total) : "—"}</strong>
              </span>
            </p>
          </>
        ) : null}

        {error ? (
          <div className="add-sheet-error" role="alert">
            {error}
          </div>
        ) : null}
        {hint && !error ? (
          <p id={hintId} className="add-sheet-reason ld-hint" role="status">
            {hint}
          </p>
        ) : null}

        <div className="ld-actions">
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onClose(stale)}>
            {stale ? "Close" : "Cancel"}
          </button>
          {!stale ? (
            <>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={!canSubmit}
                aria-describedby={hint && !error ? hintId : undefined}
                onClick={() => void submit(false)}
              >
                Remove only
              </button>
              <button
                type="button"
                className="btn btn-primary ri-submit"
                disabled={!canSubmit}
                aria-describedby={hint && !error ? hintId : undefined}
                onClick={() => void submit(true)}
                data-dialog-primary
              >
                {busy ? "Removing…" : "Remove · print bill"}
              </button>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
