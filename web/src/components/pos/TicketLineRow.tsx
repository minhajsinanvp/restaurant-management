"use client";

import { lineModifierNames, nameWithModifiers } from "@/lib/lineModifiers";
import type { Order } from "@/lib/pos/types";

type Line = Order["lines"][number];

/**
 * One line on the ticket check: select box (48px hit area), name + status, qty stepper,
 * void button, price; modifiers under the name ("+ Extra cheese"). Presentational — the
 * ticket page owns the rules.
 */
export function TicketLineRow({
  line,
  selectable,
  selected,
  selectDisabled,
  canChangeQty,
  canVoid,
  busy,
  money,
  onToggle,
  onQty,
  onVoid,
}: {
  line: Line;
  selectable: boolean;
  selected: boolean;
  selectDisabled: boolean;
  canChangeQty: boolean;
  canVoid: boolean;
  busy: boolean;
  money: (v: string | number | null | undefined) => string;
  onToggle: () => void;
  onQty: (next: number) => void;
  onVoid: () => void;
}) {
  const onBill = Boolean(line.invoice);
  const voided = line.status === "void";
  const qtyNum = Math.max(1, Math.round(Number(line.quantity)) || 1);
  const name = line.name_snapshot;
  const mods = lineModifierNames(line.modifiers);
  // Same dish with different modifiers = separate lines; labels must tell them apart.
  const fullName = nameWithModifiers(name, line.modifiers);

  return (
    <li style={voided ? { opacity: 0.55, textDecoration: "line-through" } : undefined}>
      <span className="ticket-line-main">
        {selectable ? (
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
          <span className="ticket-line-meta">
            {line.status}
            {line.seat ? ` · seat ${line.seat}` : ""}
            {onBill ? " · on bill" : ""}
            {voided && line.void_reason ? ` · ${line.void_reason}` : ""}
          </span>
        </span>
      </span>
      <span className="ticket-line-actions">
        {canChangeQty ? (
          <div className="qty-row qty-row--inline qty-row--ticket" role="group" aria-label={`${fullName} quantity`}>
            <button
              type="button"
              className="qty-step"
              disabled={busy || qtyNum <= 1}
              aria-label={`Decrease ${fullName} quantity`}
              onClick={() => onQty(qtyNum - 1)}
            >
              −
            </button>
            <span className="qty-value" aria-live="polite">
              {qtyNum}
            </span>
            <button
              type="button"
              className="qty-step"
              disabled={busy || qtyNum >= 99}
              aria-label={`Increase ${fullName} quantity`}
              onClick={() => onQty(qtyNum + 1)}
            >
              +
            </button>
          </div>
        ) : (
          <span className="ticket-line-qty-fallback">{Number(line.quantity)}×</span>
        )}
        {canVoid ? (
          <button
            type="button"
            className="btn btn-void"
            disabled={busy}
            title="Void line"
            aria-label={`Void ${fullName}`}
            onClick={onVoid}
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
        <strong className="ticket-line-price">{money(Number(line.quantity) * Number(line.unit_price))}</strong>
      </span>
    </li>
  );
}
