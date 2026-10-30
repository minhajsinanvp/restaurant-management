"use client";

import { useEffect, useId, useRef, useState } from "react";

import { moneyUnits, unitsToMoney } from "@/lib/money";
import { billAge, isLateBill } from "@/lib/pos/billAge";
import type { UnpaidBill } from "@/lib/pos/quickSale";

/** "Token 23 · Counter", or just the label / order number. */
export function unpaidBillTitle(bill: Pick<UnpaidBill, "token_number" | "label" | "order_number">): string {
  const label = bill.label || bill.order_number || "Bill";
  return bill.token_number ? `Token ${bill.token_number} · ${label}` : label;
}

// The late rule and the age text live in lib (shared with Open orders); kept importable here.
export { LATE_AFTER_MS, billAge, isLateBill } from "@/lib/pos/billAge";

/**
 * Top-bar button "Unpaid N · ₹total ▾" with the bills printed but not paid yet
 * (quick-bill.md § Unpaid bills). Hidden when there are none; Esc or a tap outside closes it.
 * `leaves`: picking a bill opens another screen (a ticket sends it to Counter), so the rows
 * carry `data-leaves` and the ticket's leave guard sees the tap first.
 */
export function UnpaidBillsMenu({
  bills,
  now,
  disabled,
  money,
  leaves,
  onPick,
}: {
  bills: readonly UnpaidBill[];
  now: number;
  disabled?: boolean;
  money: (v: string | number | null | undefined, currency?: string) => string;
  leaves?: boolean;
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
                  data-leaves={leaves ? "" : undefined}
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
