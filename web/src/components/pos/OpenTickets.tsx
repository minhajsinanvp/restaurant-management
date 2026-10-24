"use client";

import { useEffect, useId, useRef, useState } from "react";

import { billAge, isLateBill } from "@/components/pos/UnpaidBills";
import { openTicketItems, openTicketTakenBy, openTicketTitle } from "@/lib/pos/openTickets";
import type { Order } from "@/lib/pos/types";

/**
 * Top-bar button "Open tickets N ▾" for a shop without tables (quick-bill.md § Open tickets and
 * the name menu): same look and behaviour as Unpaid, gold instead of orange. Hidden when there
 * are none; a ticket open 30 min or more is late (red, "· N late"). Tap a row → that ticket.
 */
export function OpenTicketsMenu({
  orders,
  now,
  disabled,
  onPick,
}: {
  /** Open orders without a bill, newest first (`openTicketsWithoutBill`). */
  orders: readonly Order[];
  now: number;
  disabled?: boolean;
  onPick: (order: Order) => void;
}) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const listId = useId();
  const count = orders.length;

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
  const late = orders.filter((o) => o.created_at && isLateBill(o.created_at, now)).length;
  return (
    <div className="unpaid-menu open-menu" ref={wrapRef}>
      <button
        type="button"
        className={`btn btn-ghost unpaid-menu__btn open-menu__btn${late ? " has-late" : ""}`}
        aria-expanded={open}
        aria-controls={listId}
        aria-label={`Open tickets: ${count}${late ? `, ${late} late` : ""}`}
        onClick={() => setOpen((v) => !v)}
      >
        Open tickets <span className="unpaid-strip__count open-menu__count">{count}</span>
        {late ? <span className="unpaid-menu__late">· {late} late</span> : null}
        <span aria-hidden="true">▾</span>
      </button>
      {open ? (
        <div className="unpaid-menu__pop" id={listId} role="region" aria-label={`Open tickets (${count})`}>
          <ul className="unpaid-menu__list">
            {orders.map((o) => {
              const isLate = !!o.created_at && isLateBill(o.created_at, now);
              const who = openTicketTakenBy(o);
              const age = o.created_at ? billAge(o.created_at, now) : "";
              return (
                <li key={o.id}>
                  <button
                    type="button"
                    className={`unpaid-bill open-ticket${isLate ? " is-late" : ""}`}
                    disabled={disabled}
                    onClick={() => {
                      setOpen(false);
                      onPick(o);
                    }}
                  >
                    <span className="unpaid-bill__name">{openTicketTitle(o)}</span>
                    <strong className="unpaid-bill__due open-ticket__items">{openTicketItems(o)}</strong>
                    <span className="unpaid-bill__age">{[age, who].filter(Boolean).join(" · ")}</span>
                  </button>
                </li>
              );
            })}
          </ul>
          <p className="open-menu__hint">Tap one to open its ticket.</p>
        </div>
      ) : null}
    </div>
  );
}
