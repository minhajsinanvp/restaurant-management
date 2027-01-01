"use client";

import { lineModifierNames, nameWithModifiers } from "@/lib/lineModifiers";
import { lineKitchenNote } from "@/lib/pos/kitchenNotes";
import { lineDiscountLabel, lineDiscountOf, lineGross, lineNet } from "@/lib/pos/lineDiscounts";
import type { Order } from "@/lib/pos/types";

type Line = Order["lines"][number];

/**
 * One line on the ticket check: select box (48px hit area), name + status, price; below,
 * qty stepper, kitchen-note button (pending lines), discount / NC button, void button; modifiers
 * under the name ("+ Extra cheese"), then the kitchen note ("> Less spicy, No onion",
 * kitchen-notes.md — read-only once fired); an item adjustment shows as a chip
 * ("Complimentary", "−10 %") with the gross struck through next to the net
 * (line-discounts.md § POS UI). A counter shop (no tables, no kitchen) drops the select box and
 * the kitchen status (pos.md § Counter ticket). Presentational — the ticket page owns the rules.
 */
export function TicketLineRow({
  line,
  selectable,
  selected,
  selectDisabled,
  canChangeQty,
  canVoid,
  canDiscount = false,
  canEditNote = false,
  showCheck = true,
  showStatus = true,
  busy,
  money,
  onToggle,
  onQty,
  onVoid,
  onDiscount,
  onEditNote,
}: {
  line: Line;
  selectable: boolean;
  selected: boolean;
  selectDisabled: boolean;
  canChangeQty: boolean;
  canVoid: boolean;
  /** Unbilled or on the open bill, order active, role may bill (page decides). */
  canDiscount?: boolean;
  /** Pending (not yet sent) line on an open order, kitchen notes supported (page decides). */
  canEditNote?: boolean;
  /** Select-box column; off in a shop without tables (one bill per ticket). */
  showCheck?: boolean;
  /** pending / preparing / served; off in a shop without a kitchen. Void always shows. */
  showStatus?: boolean;
  busy: boolean;
  money: (v: string | number | null | undefined) => string;
  onToggle: () => void;
  onQty: (next: number) => void;
  onVoid: () => void;
  onDiscount?: () => void;
  onEditNote?: () => void;
}) {
  const onBill = Boolean(line.invoice);
  const voided = line.status === "void";
  const adj = lineDiscountOf(line);
  const adjusted = !voided && adj.type !== "none";
  const gross = lineGross(line);
  const name = line.name_snapshot;
  const mods = lineModifierNames(line.modifiers);
  // Same dish with different modifiers = separate lines; labels must tell them apart.
  const fullName = nameWithModifiers(name, line.modifiers);
  const kitchenNote = lineKitchenNote(line);
  const meta = [
    showStatus || voided ? line.status : "",
    line.seat ? `seat ${line.seat}` : "",
    onBill ? "on bill" : "",
    voided && line.void_reason ? line.void_reason : "",
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <li style={voided ? { opacity: 0.55, textDecoration: "line-through" } : undefined}>
      <span className="ticket-line-main">
        {!showCheck ? null : selectable ? (
          <label className="ticket-line-check">
            <input type="checkbox" checked={selected} disabled={selectDisabled} onChange={onToggle} />
            <span className="sr-only">Select {fullName}</span>
          </label>
        ) : (
          <span className="ticket-line-check muted" aria-hidden="true">
            {onBill ? "·" : ""}
          </span>
        )}
        <span className="ticket-line-copy" title={fullName}>
          <span className="ticket-line-name">{name}</span>
          {mods.length ? (
            <span className="ticket-line-mods">
              {mods.map((m, i) => (
                <span key={`${m}-${i}`} className="ticket-line-mod">
                  + {m}
                </span>
              ))}
            </span>
          ) : null}
          {kitchenNote ? (
            <span className="ticket-line-note">
              <span className="ticket-line-note__mark" aria-hidden="true">
                &gt;
              </span>{" "}
              <span className="sr-only">Kitchen note: </span>
              {kitchenNote}
            </span>
          ) : null}
          {adjusted ? (
            <span className="ticket-line-adj-row">
              <span className={`ticket-line-adj${adj.type === "nc" ? " is-nc" : ""}`}>
                {lineDiscountLabel(adj, money)}
              </span>
              {adj.reason ? <span className="ticket-line-adj-reason">{adj.reason}</span> : null}
            </span>
          ) : null}
          {meta ? <span className="ticket-line-meta">{meta}</span> : null}
        </span>
      </span>
      {adjusted ? (
        <span className="ticket-line-price ticket-line-price--adjusted">
          <s className="ticket-line-gross">
            <span className="sr-only">was </span>
            {money(gross)}
          </s>
          <strong>
            <span className="sr-only">now </span>
            {money(lineNet(line))}
          </strong>
        </span>
      ) : (
        <strong className="ticket-line-price">{money(gross)}</strong>
      )}
      <TicketLineActions
        line={line}
        canChangeQty={canChangeQty}
        canVoid={canVoid}
        canDiscount={canDiscount}
        canEditNote={canEditNote}
        busy={busy}
        onQty={onQty}
        onVoid={onVoid}
        onDiscount={onDiscount}
        onEditNote={onEditNote}
      />
    </li>
  );
}

/**
 * A line's controls: − qty + (or "2×"), kitchen note, discount / complimentary, void. Used by
 * the ticket row and by the table bill's receipt when a line is tapped open.
 */
export function TicketLineActions({
  line,
  canChangeQty,
  canVoid,
  canDiscount = false,
  canEditNote = false,
  busy,
  cut = null,
  onCut,
  onQty,
  onVoid,
  onDiscount,
  onEditNote,
}: {
  line: Line;
  canChangeQty: boolean;
  canVoid: boolean;
  canDiscount?: boolean;
  canEditNote?: boolean;
  busy: boolean;
  /** A sent row: plates marked to cancel so far (− marks one more, + puts one back). null = not sent. */
  cut?: number | null;
  onCut?: (count: number) => void;
  onQty: (next: number) => void;
  onVoid: () => void;
  onDiscount?: () => void;
  onEditNote?: () => void;
}) {
  const marking = cut !== null && !!onCut;
  const cutNow = cut ?? 0;
  const qtyNum = Math.max(1, Math.round(Number(line.quantity)) || 1);
  const fullName = nameWithModifiers(line.name_snapshot, line.modifiers);
  const kitchenNote = lineKitchenNote(line);
  const adjusted = line.status !== "void" && lineDiscountOf(line).type !== "none";
  return (
    <span className="ticket-line-actions">
      {canChangeQty ? (
        <div className="qty-row qty-row--inline qty-row--ticket" role="group" aria-label={`${fullName} quantity`}>
          <button
            type="button"
            className="qty-step"
            disabled={busy || (marking ? cutNow >= qtyNum : qtyNum <= 1)}
            aria-label={`Decrease ${fullName} quantity`}
            onClick={() => (marking ? onCut?.(cutNow + 1) : onQty(qtyNum - 1))}
          >
            −
          </button>
          <span className="qty-value" aria-live="polite">
            {qtyNum - cutNow}
          </span>
          <button
            type="button"
            className="qty-step"
            disabled={busy || (cutNow === 0 && qtyNum >= 99)}
            aria-label={cutNow > 0 ? `Put back one ${fullName}` : `Increase ${fullName} quantity`}
            onClick={() => (cutNow > 0 ? onCut?.(cutNow - 1) : onQty(qtyNum + 1))}
          >
            +
          </button>
        </div>
      ) : (
        <span className="ticket-line-qty-fallback">{Number(line.quantity)}×</span>
      )}
      {canEditNote && onEditNote ? (
        <button
          type="button"
          className={`btn btn-line-note${kitchenNote ? " is-set" : ""}`}
          disabled={busy}
          title={kitchenNote ? "Edit kitchen note" : "Add kitchen note"}
          aria-label={`${kitchenNote ? "Edit" : "Add"} kitchen note for ${fullName}`}
          onClick={onEditNote}
        >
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
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            <line x1="8" y1="9" x2="16" y2="9" />
            <line x1="8" y1="13" x2="13" y2="13" />
          </svg>
        </button>
      ) : null}
      {canDiscount && onDiscount ? (
        <button
          type="button"
          className={`btn btn-line-disc${adjusted ? " is-set" : ""}`}
          disabled={busy}
          title="Discount / complimentary"
          aria-label={`Discount or complimentary for ${fullName}`}
          onClick={onDiscount}
        >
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
            <path d="M20.59 13.41 13.42 20.58a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z" />
            <line x1="7" y1="7" x2="7.01" y2="7" />
          </svg>
        </button>
      ) : null}
      {canVoid ? (
        <button
          type="button"
          className="btn btn-void"
          disabled={busy}
          title="Void line"
          aria-label={`Void ${fullName}`}
          onClick={() => (marking ? onCut?.(Number(line.quantity)) : onVoid())}
        >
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
        </button>
      ) : (
        <span className="ticket-line-void-spacer" aria-hidden="true" />
      )}
    </span>
  );
}
