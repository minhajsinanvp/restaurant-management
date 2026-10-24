"use client";

import Link from "next/link";
import { useId, useRef, useState } from "react";

import { CashGiven } from "@/components/pos/CashGiven";
import type { QuickPayMethod } from "@/lib/pos/quickBill";
import type { UnpaidBill } from "@/lib/pos/quickSale";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/** "Token 23 · Counter", or just the label / order number. */
export function unpaidBillTitle(bill: Pick<UnpaidBill, "token_number" | "label" | "order_number">): string {
  const label = bill.label || bill.order_number || "Bill";
  return bill.token_number ? `Token ${bill.token_number} · ${label}` : label;
}

/** "now", "4 min", "1 h 5 min", "3 d" since the bill was printed. */
export function billAge(createdAt: string, now: number): string {
  const ms = now - new Date(createdAt).getTime();
  if (!Number.isFinite(ms) || ms < 60_000) return "now";
  const min = Math.floor(ms / 60_000);
  if (min < 60) return `${min} min`;
  if (min < 24 * 60) return `${Math.floor(min / 60)} h ${min % 60} min`;
  return `${Math.floor(min / (24 * 60))} d`;
}

/** Strip of bills printed but not paid yet (quick-bill.md § Unpaid bills). */
export function UnpaidBills({
  bills,
  now,
  disabled,
  money,
  onPick,
}: {
  bills: readonly UnpaidBill[];
  now: number;
  disabled?: boolean;
  money: (v: string | number | null | undefined, currency?: string) => string;
  onPick: (bill: UnpaidBill) => void;
}) {
  if (bills.length === 0) return null;
  return (
    <section className="unpaid-strip" aria-label={`Unpaid bills (${bills.length})`}>
      <h2 className="unpaid-strip__title">
        Unpaid bills <span className="unpaid-strip__count">{bills.length}</span>
      </h2>
      <ul className="unpaid-strip__list">
        {bills.map((b) => (
          <li key={b.id}>
            <button type="button" className="unpaid-bill" disabled={disabled} onClick={() => onPick(b)}>
              <span className="unpaid-bill__name">{unpaidBillTitle(b)}</span>
              <strong className="unpaid-bill__due">{money(b.amount_due, b.currency_code)}</strong>
              <span className="unpaid-bill__age">{billAge(b.created_at, now)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Take payment for an unpaid bill: one tap pays what is due and closes it (…/settle/). */
export function SettleSheet({
  bill,
  busy,
  error,
  money,
  onSettle,
  onAddItems,
  onCancel,
}: {
  bill: UnpaidBill;
  busy: boolean;
  error: string | null;
  money: (v: string | number | null | undefined, currency?: string) => string;
  onSettle: (method: QuickPayMethod) => void;
  /** More items on this bill (quick-bill.md § Add items); missing → no button. */
  onAddItems?: () => void;
  onCancel: () => void;
}) {
  const titleId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const cashRef = useRef<HTMLButtonElement>(null);
  const [given, setGiven] = useState("");
  useDialog(sheetRef, onCancel, { initialFocus: cashRef, canClose: !busy });
  const backdrop = useBackdropDismiss(onCancel, !busy);
  const due = money(bill.amount_due, bill.currency_code);
  const fmt = (v: string | number | null | undefined) => money(v, bill.currency_code);

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel settle-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <h2 id={titleId} style={{ marginTop: 0, marginBottom: "0.25rem" }}>
          {unpaidBillTitle(bill)}
        </h2>
        <p className="muted" style={{ marginTop: 0 }}>
          {bill.order_number}
          {Number(bill.amount_paid) > 0 ? ` · paid ${fmt(bill.amount_paid)} of ${fmt(bill.total)}` : ""}
        </p>
        <p className="settle-sheet__due">
          <span>Due</span> <strong>{due}</strong>
        </p>
        <CashGiven total={bill.amount_due} value={given} disabled={busy} money={fmt} onChange={setGiven} />
        {error ? (
          <div className="error" role="alert" style={{ marginTop: "0.75rem" }}>
            {error}
          </div>
        ) : null}
        <div className="quick-pay">
          <button
            ref={cashRef}
            type="button"
            className="btn btn-primary quick-pay__main"
            disabled={busy}
            onClick={() => onSettle("cash")}
            data-dialog-primary
          >
            {busy ? "Saving…" : `Cash ${due}`}
          </button>
          <button
            type="button"
            className="btn btn-secondary quick-pay__main"
            disabled={busy}
            onClick={() => onSettle("upi")}
          >
            UPI {due}
          </button>
        </div>
        <div className="quick-actions">
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onSettle("card")}>
            Card
          </button>
          <Link className="btn btn-ghost" href={`/pos/receipt/${bill.id}`}>
            Show bill
          </Link>
          {onAddItems ? (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={onAddItems}>
              + Add items
            </button>
          ) : null}
          {bill.order_id ? (
            <Link className="btn btn-ghost" href={`/pos/ticket/${bill.order_id}`}>
              Open ticket
            </Link>
          ) : null}
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={onCancel}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
