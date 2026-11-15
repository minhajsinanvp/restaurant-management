"use client";

import Link from "next/link";
import { useId } from "react";

import { ParcelContactLine } from "@/components/pos/ParcelContact";
import { billAge } from "@/lib/pos/billAge";
import {
  openOrderItems,
  RECONNECT_TEXT,
  type CardBilling,
  type CardState,
  type CheckoutTap,
  type OpenOrder,
} from "@/lib/pos/openOrders";
import { isOpenOrderLate, openTicketTakenBy, openTicketTitle } from "@/lib/pos/openTickets";

const PAY_BUTTONS = [
  { method: "cash", label: "Cash", className: "btn btn-primary" },
  { method: "upi", label: "UPI", className: "btn btn-secondary" },
  { method: "card", label: "Card", className: "btn btn-ghost" },
] as const;

/**
 * One card on the Open orders screen (quick-bill.md § Open orders screen): title, age and who
 * took it (late → red), the items, the total, then Cash · UPI · Card and Print bill (pay later).
 * The title and the items open the ticket (one link; the items area is its tap target).
 */
export function OpenOrderCard({
  order,
  now,
  state,
  billing,
  money,
  onTap,
}: {
  order: OpenOrder;
  now: number;
  state: CardState;
  billing: CardBilling;
  money: (v: string | number | null | undefined, currency: string) => string;
  onTap: (tap: CheckoutTap) => void;
}) {
  const titleId = useId();
  const title = openTicketTitle(order);
  const late = isOpenOrderLate(order, now);
  const meta = [order.created_at ? billAge(order.created_at, now) : "", openTicketTakenBy(order)]
    .filter(Boolean)
    .join(" · ");
  const { items, more } = openOrderItems(order);
  const preview = order.bill_preview;
  const total = preview ? money(preview.total, preview.currency_code) : null;
  const busy = state.busy;
  const showButtons = billing === "bill" || billing === "offline";
  const off = !!busy || billing !== "bill";

  function busyIs(tap: CheckoutTap): boolean {
    if (!busy || busy.action !== tap.action) return false;
    return busy.action === "bill" || (tap.action === "pay" && busy.method === tap.method);
  }

  return (
    <article
      className={`panel open-order${late ? " is-late" : ""}${busy ? " is-busy" : ""}`}
      aria-labelledby={titleId}
      aria-busy={busy ? true : undefined}
      data-order-id={order.id}
    >
      <div className="open-order__open">
        <div className="open-order__head">
          <Link id={titleId} className="open-order__title" href={`/pos/ticket/${order.id}`} title="Open the ticket">
            {title}
          </Link>
          {meta ? (
            <span className="open-order__age">
              {late ? <span className="sr-only">Late, </span> : null}
              {meta}
            </span>
          ) : null}
        </div>
        {/* Parcel customer (takeaway-tokens.md § Parcel contact): tap the number to call. */}
        <ParcelContactLine contact={order} className="open-order__contact" />
        {items.length ? (
          <ul className="open-order__items">
            {items.map((item) => (
              <li key={item.key}>
                <span className="open-order__qty">{item.qty} ×</span>
                <span className="open-order__name">
                  {item.name}
                  {item.modifiers.length ? <small>{item.modifiers.join(", ")}</small> : null}
                </span>
              </li>
            ))}
            {more ? <li className="open-order__more">+ {more} more</li> : null}
          </ul>
        ) : (
          <p className="open-order__none">No items</p>
        )}
      </div>

      {total ? (
        <p className="open-order__total">
          <span>Total</span>
          <strong>{total}</strong>
        </p>
      ) : null}

      {state.notice ? (
        <p
          className={`open-order__notice is-${state.notice.tone}`}
          role={state.notice.tone === "error" ? "alert" : "status"}
        >
          {state.notice.text}
        </p>
      ) : null}

      {showButtons ? (
        <div className="open-order__pay" role="group" aria-label={`Bill ${title}`}>
          {PAY_BUTTONS.map((b) => {
            const tap: CheckoutTap = { action: "pay", method: b.method };
            return (
              <button
                key={b.method}
                type="button"
                className={b.className}
                disabled={off}
                aria-label={`${b.label} ${total ?? ""}, ${title}`}
                onClick={() => onTap(tap)}
              >
                {busyIs(tap) ? "Saving…" : b.label}
              </button>
            );
          })}
          <button
            type="button"
            className="btn btn-ghost open-order__later"
            disabled={off}
            onClick={() => onTap({ action: "bill" })}
            title="Print the bill now; take the payment later (Unpaid bills)"
          >
            {busyIs({ action: "bill" }) ? "Printing…" : "Print bill (pay later)"}
          </button>
        </div>
      ) : null}
      {billing === "offline" ? <p className="open-order__offline">{RECONNECT_TEXT}</p> : null}
    </article>
  );
}
