"use client";

import type { MouseEvent, ReactNode } from "react";

import { OpenButton, openFromPaper, SlipHead, SlipRate } from "@/components/pos/QuickReceipt";
import { lineModifierNames } from "@/lib/lineModifiers";
import { lineKitchenNote } from "@/lib/pos/kitchenNotes";
import { lineDiscountLabel, lineDiscountOf, lineGross, lineNet } from "@/lib/pos/lineDiscounts";
import type { Order } from "@/lib/pos/types";

type Line = Order["lines"][number];

const LINE_STATUS: Record<string, string> = {
  pending: "New · not sent",
  preparing: "In kitchen",
  in_kitchen: "In kitchen",
  ready: "Ready",
  served: "Served",
};

/** "New · not sent", "In kitchen", "Void · Wrong item"; "" when the shop has no kitchen. */
export function lineStatusText(line: Pick<Line, "status" | "void_reason">, showStatus: boolean): string {
  if (line.status === "void") return line.void_reason ? `Void · ${line.void_reason}` : "Void";
  if (!showStatus) return "";
  return LINE_STATUS[line.status] ?? line.status.replace(/_/g, " ");
}

/**
 * The table bill drawn as Quick bill's slip (quick-bill.md § Table bill panel): shop name, the
 * table / order type / time row, then one row per line — name, options, kitchen note, item
 * discount, kitchen status ("New · not sent" in chili) — × qty, rate and amount under an Item /
 * Qty / Rate / Amount heading like the printed bill. A tap on a row opens
 * its controls (`renderActions`: − qty +, note, discount, void) under it; another tap closes
 * them. In select mode (Bill some items) the billable rows get a tick box. `totals` sits under
 * the rows and stays in view while the rows scroll. A printed bill (`billOpen`) looks like
 * Counter's: rows on it drop their kitchen / "On bill" line, and with `onOpen` the bill has its
 * own Edit items button and a tap on it (or on a row on it) opens Edit items.
 */
export function TicketReceipt({
  shopName,
  meta,
  lines,
  money,
  showStatus,
  emptyText,
  expandedId,
  onExpand,
  cuts,
  renderActions,
  selectMode = false,
  isSelectable,
  selectedIds,
  onToggle,
  selectDisabled = false,
  totals,
  stamp = null,
  billOpen = false,
  onOpen,
  busy = false,
}: {
  shopName: string;
  meta: [string, string, string];
  lines: readonly Line[];
  money: (v: string | number | null | undefined) => string;
  /** Kitchen status on each row; off in a shop without a kitchen. */
  showStatus: boolean;
  emptyText: string;
  expandedId: string | null;
  onExpand: (lineId: string | null) => void;
  /** Plates marked to cancel per row: "Cancel 2 of 3", and the row keeps its controls open. */
  cuts?: Readonly<Record<string, number>>;
  /** The opened row's controls; null = the row has none (billed, closed). */
  renderActions: (line: Line) => ReactNode;
  selectMode?: boolean;
  isSelectable?: (line: Line) => boolean;
  selectedIds?: ReadonlySet<string>;
  onToggle?: (lineId: string) => void;
  selectDisabled?: boolean;
  totals: ReactNode;
  /** Across the slip, like Quick bill's (quick-bill.md § Pre-bill slip): grey PRINTING…, red
   * PRINTED · NOT PAID, amber NOT PRINTED · reason, or green PAID · Cash. */
  stamp?: { title: string; sub: string; tone: "printed" | "sending" | "failed" | "paid" } | null;
  /** The order has an open bill: its rows are drawn like Counter's printed bill. */
  billOpen?: boolean;
  /** The open bill can be edited here: Edit items button + tap on the bill. */
  onOpen?: () => void;
  busy?: boolean;
}) {
  const openBill = onOpen && !busy ? onOpen : undefined;
  return (
    // A tap anywhere is the mouse / touch shortcut; the keyboard has the Edit items button.
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
    <div
      className={`qr-paper tb-paper${stamp ? " is-printed" : ""}${onOpen ? " is-openable" : ""}`}
      onClick={openBill ? (e: MouseEvent) => openFromPaper(e, openBill) : undefined}
    >
      <div className="qr-slip">
        <div className="qr-shop">{shopName}</div>
        <div className="qr-meta">
          {meta.map((m, i) => (
            <span key={i}>{m}</span>
          ))}
        </div>
        <div className="qr-rule" />
        <div className="qr-slip__rows">
          {lines.length ? <SlipHead /> : null}
          {lines.length === 0 ? (
            <p className="qr-empty">{emptyText}</p>
          ) : (
            <ul className="qr-lines tb-lines">
              {lines.map((line) => {
                const voided = line.status === "void";
                const onBill = Boolean(line.invoice);
                const adj = lineDiscountOf(line);
                const adjusted = !voided && adj.type !== "none";
                const mods = lineModifierNames(line.modifiers);
                const note = lineKitchenNote(line);
                // On a printed bill a row is just the item (Counter's look); the rest keep their status.
                const printedRow = billOpen && onBill && !voided;
                const status = printedRow ? "" : lineStatusText(line, showStatus);
                const sub = [status, line.seat ? `Seat ${line.seat}` : "", onBill && !printedRow ? "On bill" : ""]
                  .filter(Boolean)
                  .join(" · ");
                const cut = voided || onBill ? 0 : cuts?.[line.id] ?? 0;
                const open = expandedId === line.id || cut > 0;
                const actions = open ? renderActions(line) : null;
                const selectable = selectMode && (isSelectable?.(line) ?? false);
                const qty = Number(line.quantity);
                return (
                  <li
                    key={line.id}
                    className={`qr-line tb-line${voided ? " is-void" : ""}${line.status === "pending" && showStatus ? " is-new" : ""}${open ? " is-open" : ""}${cut ? " is-cut" : ""}`}
                  >
                    {selectable ? (
                      <label className="tb-line__check">
                        <input
                          type="checkbox"
                          checked={selectedIds?.has(line.id) ?? false}
                          disabled={selectDisabled}
                          onChange={() => onToggle?.(line.id)}
                        />
                        <span className="sr-only">Select {line.name_snapshot}</span>
                      </label>
                    ) : null}
                    <button
                      type="button"
                      className="tb-line__main"
                      aria-expanded={open}
                      disabled={voided}
                      onClick={() => (printedRow && onOpen ? openBill?.() : onExpand(open ? null : line.id))}
                    >
                      <span className="qr-line__main">
                        <span className="qr-line__name">{line.name_snapshot}</span>
                        {mods.length ? <span className="qr-line__sub">+ {mods.join(" + ")}</span> : null}
                        {note ? <span className="qr-line__sub">“{note}”</span> : null}
                        {adjusted ? (
                          <span className={`qr-line__sub tb-line__adj${adj.type === "nc" ? " is-nc" : ""}`}>
                            {lineDiscountLabel(adj, money)}
                            {adj.reason ? ` · ${adj.reason}` : ""}
                          </span>
                        ) : null}
                        {sub ? <span className="qr-line__sub tb-line__status">{sub}</span> : null}
                        {cut ? <span className="qr-line__off">Cancel {cut} of {qty}</span> : null}
                      </span>
                      <span className="qr-line__qty">×{Number.isInteger(qty) ? qty : qty.toFixed(3).replace(/0+$/, "")}</span>
                      <SlipRate value={line.unit_price} />
                      <span className="qr-line__amt">
                        {adjusted ? (
                          <>
                            <s className="tb-line__gross">
                              <span className="sr-only">was </span>
                              {money(lineGross(line))}
                            </s>{" "}
                            <span className="sr-only">now </span>
                            {money(lineNet(line))}
                          </>
                        ) : (
                          money(lineGross(line))
                        )}
                      </span>
                    </button>
                    {actions ? <div className="tb-line__actions">{actions}</div> : null}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        {lines.length ? (
          <div className="qr-slip__totals">
            <div className="qr-rule" />
            {totals}
          </div>
        ) : null}
      </div>
      {stamp ? (
        <div className={`qr-stamp${stamp.tone === "printed" ? "" : ` is-${stamp.tone}`}`} aria-hidden="true">
          {stamp.title}
          <small>{stamp.sub}</small>
        </div>
      ) : null}
      {onOpen ? <OpenButton busy={busy} onOpen={onOpen} /> : null}
    </div>
  );
}
