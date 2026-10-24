"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";

import { CashGiven } from "@/components/pos/CashGiven";
import { moneyUnits, unitsToMoney } from "@/lib/money";
import type { QuickPayMethod } from "@/lib/pos/quickBill";
import type { UnpaidBill } from "@/lib/pos/quickSale";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/** "Token 23 · Counter", or just the label / order number. */
export function unpaidBillTitle(bill: Pick<UnpaidBill, "token_number" | "label" | "order_number">): string {
  const label = bill.label || bill.order_number || "Bill";
  return bill.token_number ? `Token ${bill.token_number} · ${label}` : label;
}

/** A bill unpaid this long is late: red in the list, counted on the button (quick-bill.md). */
export const LATE_AFTER_MS = 30 * 60_000;

export function isLateBill(createdAt: string, now: number): boolean {
  const ms = now - new Date(createdAt).getTime();
  return Number.isFinite(ms) && ms >= LATE_AFTER_MS;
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

/**
 * Top-bar button "Unpaid N · ₹total ▾" with the bills printed but not paid yet
 * (quick-bill.md § Unpaid bills). Hidden when there are none; Esc or a tap outside closes it.
 */
export function UnpaidBillsMenu({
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
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const listId = useId();
  const count = bills.length;

  useEffect(() => {
    if (!open) return;
    function onDown(e: PointerEvent) {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false);
    }
    // Document listeners run before the page's window shortcuts, so Esc closes only the list.
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
      }
    }
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  useEffect(() => {
    if (count === 0) setOpen(false);
  }, [count]);

  if (count === 0) return null;
  const due = unitsToMoney(bills.reduce((sum, b) => sum + moneyUnits(b.amount_due), 0));
  const late = bills.filter((b) => isLateBill(b.created_at, now)).length;
  return (
    <div className="unpaid-menu" ref={wrapRef}>
      <button
        type="button"
        className={`btn btn-ghost unpaid-menu__btn${late ? " has-late" : ""}`}
        aria-expanded={open}
        aria-controls={listId}
        aria-label={`Unpaid bills: ${count}${late ? `, ${late} late` : ""}, ${money(due, bills[0].currency_code)} due`}
        onClick={() => setOpen((v) => !v)}
      >
        Unpaid <span className="unpaid-strip__count">{count}</span>
        <strong>{money(due, bills[0].currency_code)}</strong>
        {late ? <span className="unpaid-menu__late">· {late} late</span> : null}
        <span aria-hidden="true">▾</span>
      </button>
      {open ? (
        <div className="unpaid-menu__pop" id={listId} role="region" aria-label={`Unpaid bills (${count})`}>
          <ul className="unpaid-menu__list">
            {bills.map((b) => (
              <li key={b.id}>
                <button
                  type="button"
                  className={`unpaid-bill${isLateBill(b.created_at, now) ? " is-late" : ""}`}
                  disabled={disabled}
                  onClick={() => {
                    setOpen(false);
                    onPick(b);
                  }}
                >
                  <span className="unpaid-bill__name">{unpaidBillTitle(b)}</span>
                  <strong className="unpaid-bill__due">{money(b.amount_due, b.currency_code)}</strong>
                  <span className="unpaid-bill__age">{billAge(b.created_at, now)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

/** Take payment for an unpaid bill: one tap pays what is due and closes it (…/settle/). */
export function SettleSheet({
  bill,
  busy,
  error,
  money,
  onSettle,
  onSplit,
  onAddItems,
  onRemoveItems,
  onCancel,
}: {
  bill: UnpaidBill;
  busy: boolean;
  error: string | null;
  money: (v: string | number | null | undefined, currency?: string) => string;
  onSettle: (method: QuickPayMethod) => void;
  /** Split pay (quick-bill.md § Discount and split pay); missing → no button. */
  onSplit?: () => void;
  /** More items on this bill (quick-bill.md § Add items); missing → no button. */
  onAddItems?: () => void;
  /** Take items off this bill (quick-bill.md § Remove items); missing → no button. */
  onRemoveItems?: () => void;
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
          {onSplit ? (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={onSplit}>
              Split pay
            </button>
          ) : null}
          <Link className="btn btn-ghost" href={`/pos/receipt/${bill.id}`}>
            Show bill
          </Link>
          {onAddItems ? (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={onAddItems}>
              + Add items
            </button>
          ) : null}
          {onRemoveItems ? (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={onRemoveItems}>
              − Remove items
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
