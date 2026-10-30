"use client";

import type { MouseEvent } from "react";

import { moneyUnits, multiplyMoney } from "@/lib/money";
import type { QuickCartLine, QuickTotals } from "@/lib/pos/quickBill";
import { formatAmount } from "@/lib/receipt";

/**
 * "Item  Qty  Rate  Amount" over the slip's rows: the printed bill's columns (quick-bill.md
 * § Bill panel columns). Sticky at the top of the rows, so it stays when they scroll. `rate`
 * false: "Item  Qty  Amount" (Counter, where the rate is a line under the name).
 */
export function SlipHead({ rate = true }: { rate?: boolean }) {
  return (
    <div className="qr-head" aria-hidden="true">
      <span>Item</span>
      <span>Qty</span>
      {rate ? <span>Rate</span> : null}
      <span>Amount</span>
    </div>
  );
}

/** A row's rate (one unit, add-ons included) as a plain number, like the printed bill. */
export function SlipRate({ value }: { value: string | number }) {
  return (
    <span className="qr-line__rate">
      <span className="sr-only">at </span>
      {formatAmount(value)}
    </span>
  );
}

/** Counter: the rate as a small grey "@ 220.00" line under the item's name. */
function RateLine({ value }: { value: string | number }) {
  return <span className="qr-line__sub qr-line__at">@ {formatAmount(value)}</span>;
}

/**
 * Quick bill panel drawn as the slip (quick-bill.md "Bill panel = receipt preview"): shop
 * name, token / order type / time, rows, subtotal + discount (when there is one), packing, GST, TOTAL. Paper width is the printer's
 * (set by support on the print app), so the preview just fills the panel. Editable rows carry − qty +;
 * a printed bill is dimmed under a PRINTED · NOT PAID stamp (PRINTING… while the print app has it,
 * amber NOT PRINTED when it failed). No band above the bill: a printed bill carries its own
 * **Edit items** button and a tap anywhere on it opens Edit items (`onOpen`); in Edit items the
 * slip's top line says "Editing" with Cancel (`editHead`), the bill's own rows get − qty + and a
 * bin (`fixedEdit`), new rows follow under "+ New items". Rows sit under an Item / Qty / Amount
 * heading and each row's rate is a grey "@ 220.00" line under its name: − qty + leaves no room for
 * a Rate column (quick-bill.md § Bill panel columns). Edit items keeps its own rows (no heading).
 */
export function QuickReceipt({
  shopName,
  subtitle,
  meta,
  lines,
  totals,
  totalText,
  taxLabel,
  showTax,
  discountLabel,
  paidDue,
  money,
  printed = false,
  stamp = "Printed",
  stampSub = "Not paid",
  stampTone = "printed",
  fixedLines = [],
  fixedEdit,
  busy = false,
  onQty,
  emptyText,
  onOpen,
  editHead,
}: {
  shopName: string;
  subtitle?: string;
  /** Left · middle · right of the meta row, e.g. ["Token 12", "Eat here", "12:41 pm"]. */
  meta: [string, string, string];
  lines: readonly QuickCartLine[];
  totals: Pick<QuickTotals, "packing" | "tax" | "round_off"> & Partial<Pick<QuickTotals, "subtotal" | "discount">>;
  totalText: string;
  taxLabel: string;
  showTax: boolean;
  /** "Discount 10% · Regular customer": shown with Subtotal when `totals.discount` > 0. */
  discountLabel?: string;
  /** A bill already part paid (picked from Unpaid bills): Paid / Due under the Total. */
  paidDue?: { paid: string; due: string };
  money: (v: string | number | null | undefined) => string;
  printed?: boolean;
  /** Stamp headline over a printed slip ("Printed"; "Bill" when the update was not printed). */
  stamp?: string;
  /** Second stamp line ("Not paid"; the reason on a NOT PRINTED stamp). */
  stampSub?: string;
  /** Stamp colour (quick-bill.md § Pre-bill slip): red printed, grey sending, amber not printed. */
  stampTone?: "printed" | "sending" | "failed";
  /** Edit items mode: rows already on the bill, above the new ones (read-only without `fixedEdit`). */
  fixedLines?: readonly QuickCartLine[];
  /** Edit items: what stays of each bill row (`line.key` → qty; missing = all) and its controls. */
  fixedEdit?: {
    kept: Readonly<Record<string, number>>;
    onStep: (key: string, dir: -1 | 1) => void;
    /** The bin: all of it off, or (when already off) all of it back. */
    onAll: (key: string) => void;
  };
  busy?: boolean;
  /** Present → rows get − qty + (qty 0 removes the row). */
  onQty?: (key: string, qty: number) => void;
  emptyText?: string;
  /** A printed bill: its Edit items button and a tap anywhere on it open Edit items. */
  onOpen?: () => void;
  /** Edit items: the slip's top line ("Editing" + Cancel / Esc) instead of the shop name. */
  editHead?: { onCancel: () => void };
}) {
  const open = onOpen && !busy ? onOpen : undefined;
  return (
    // The tap anywhere is a shortcut for the mouse / touch; keyboard users have the bill's own
    // Edit items button, so the paper itself needs no key handler or role.
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
    <div
      className={`qr-paper${printed ? " is-printed" : ""}${onOpen ? " is-openable" : ""}`}
      onClick={open ? (e: MouseEvent) => openFromPaper(e, open) : undefined}
    >
      <div className={`qr-slip qr-slip--no-rate${onQty ? " has-steps" : ""}`}>
        {editHead ? (
          <div className="qr-edit-head">
            <span className="qr-edit-head__title">
              <PenIcon />
              Editing
              <small>menu adds · − takes off</small>
            </span>
            <button
              type="button"
              className="qr-edit-head__cancel"
              disabled={busy}
              onClick={editHead.onCancel}
              aria-keyshortcuts="Escape"
            >
              Cancel <span className="kbd-hint" aria-hidden="true">Esc</span>
            </button>
          </div>
        ) : fixedEdit ? null : (
          <div className="qr-shop">{shopName}</div>
        )}
        {subtitle ? <div className="qr-sub">{subtitle}</div> : null}
        <div className="qr-meta">
          {meta.map((m, i) => (
            <span key={i}>{m}</span>
          ))}
        </div>
        <div className="qr-rule" />
        {/* Only the rows scroll (desktop); the totals below stay in view. */}
        <div className="qr-slip__rows">
          {!fixedEdit && (lines.length || fixedLines.length) ? <SlipHead rate={false} /> : null}
          {fixedLines.length && fixedEdit ? (
            <ul className="qr-lines qr-lines--bill" aria-label="On the bill">
              {fixedLines.map((line) => {
                const kept = fixedEdit.kept[line.key] ?? line.qty;
                const off = Math.round((line.qty - kept) * 1000) / 1000;
                const state = kept === 0 ? " is-gone" : off > 0 ? " is-changed" : "";
                return (
                  <li key={line.key} className={`qr-line qr-line--edit${state}`}>
                    <div className="qr-line__main">
                      <span className="qr-line__name">{line.name}</span>
                      {line.modifier_names.length ? (
                        <span className="qr-line__sub">+ {line.modifier_names.join(" + ")}</span>
                      ) : null}
                      {off > 0 ? (
                        <span className="qr-line__off" aria-live="polite">
                          {kept === 0 ? "Removed" : `−${off} of ${line.qty}`}
                        </span>
                      ) : null}
                    </div>
                    <div className="qr-step" role="group" aria-label={`${line.name}: how many stay`}>
                      <button
                        type="button"
                        disabled={busy || kept <= 0}
                        aria-label={`One less ${line.name}`}
                        onClick={() => fixedEdit.onStep(line.key, -1)}
                      >
                        −
                      </button>
                      <span>{kept}</span>
                      <button
                        type="button"
                        disabled={busy || kept >= line.qty}
                        aria-label={`Put back one ${line.name}`}
                        onClick={() => fixedEdit.onStep(line.key, 1)}
                      >
                        +
                      </button>
                    </div>
                    <button
                      type="button"
                      className="qr-line__bin"
                      disabled={busy}
                      aria-pressed={kept === 0}
                      aria-label={kept === 0 ? `Keep all ${line.name}` : `Remove all ${line.name}`}
                      title={kept === 0 ? "Put it back" : "Remove all of it"}
                      onClick={() => fixedEdit.onAll(line.key)}
                    >
                      {kept === 0 ? <span aria-hidden="true">↺</span> : <BinIcon />}
                    </button>
                    <span className="qr-line__amt">
                      {money(multiplyMoney(line.unit_price, kept === 0 ? line.qty : kept))}
                    </span>
                  </li>
                );
              })}
            </ul>
          ) : fixedLines.length ? (
            <ul className="qr-lines qr-lines--fixed" aria-label="Already on the bill">
              {fixedLines.map((line) => (
                <li key={line.key} className="qr-line">
                  <div className="qr-line__main">
                    <span className="qr-line__name">{line.name}</span>
                    {line.modifier_names.length ? (
                      <span className="qr-line__sub">+ {line.modifier_names.join(" + ")}</span>
                    ) : null}
                    <RateLine value={line.unit_price} />
                  </div>
                  <span className="qr-line__qty">×{line.qty}</span>
                  <span className="qr-line__amt">{money(multiplyMoney(line.unit_price, line.qty))}</span>
                </li>
              ))}
            </ul>
          ) : null}
          {fixedLines.length && (lines.length || !fixedEdit) ? <div className="qr-new-label">+ New items</div> : null}
          {lines.length === 0 ? (
            emptyText ? <p className="qr-empty">{emptyText}</p> : null
          ) : (
            <ul className={`qr-lines${fixedLines.length ? " qr-lines--new" : ""}`}>
              {lines.map((line) => (
                <li key={line.key} className="qr-line">
                  <div className="qr-line__main">
                    <span className="qr-line__name">{line.name}</span>
                    {line.modifier_names.length ? (
                      <span className="qr-line__sub">+ {line.modifier_names.join(" + ")}</span>
                    ) : null}
                    {line.kitchen_note ? <span className="qr-line__sub">“{line.kitchen_note}”</span> : null}
                    <RateLine value={line.unit_price} />
                  </div>
                  {onQty ? (
                    <div className="qr-step" role="group" aria-label={`${line.name} quantity`}>
                      <button
                        type="button"
                        disabled={busy}
                        aria-label={line.qty === 1 ? `Remove ${line.name}` : `One less ${line.name}`}
                        onClick={() => onQty(line.key, line.qty - 1)}
                      >
                        −
                      </button>
                      <span aria-live="polite">{line.qty}</span>
                      <button
                        type="button"
                        disabled={busy}
                        aria-label={`One more ${line.name}`}
                        onClick={() => onQty(line.key, line.qty + 1)}
                      >
                        +
                      </button>
                    </div>
                  ) : (
                    <span className="qr-line__qty">×{line.qty}</span>
                  )}
                  <span className="qr-line__amt">{money(multiplyMoney(line.unit_price, line.qty))}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        {lines.length || fixedLines.length ? (
          <div className="qr-slip__totals">
            <div className="qr-rule" />
            <dl className="qr-totals">
              {moneyUnits(totals.discount) > 0 ? (
                <>
                  <div>
                    <dt>Subtotal</dt>
                    <dd>{money(totals.subtotal)}</dd>
                  </div>
                  <div className="qr-totals__discount">
                    <dt>{discountLabel || "Discount"}</dt>
                    <dd>−{money(totals.discount)}</dd>
                  </div>
                </>
              ) : null}
              {moneyUnits(totals.packing) > 0 ? (
                <div>
                  <dt>Packing</dt>
                  <dd>{money(totals.packing)}</dd>
                </div>
              ) : null}
              {showTax && moneyUnits(totals.tax) > 0 ? (
                <div>
                  <dt>{taxLabel}</dt>
                  <dd>{money(totals.tax)}</dd>
                </div>
              ) : null}
              {moneyUnits(totals.round_off) !== 0 ? (
                <div>
                  <dt>Round off</dt>
                  <dd>{money(totals.round_off)}</dd>
                </div>
              ) : null}
              <div className="qr-totals__grand">
                <dt>Total</dt>
                <dd>{totalText}</dd>
              </div>
              {paidDue ? (
                <>
                  <div>
                    <dt>Paid</dt>
                    <dd>{paidDue.paid}</dd>
                  </div>
                  <div className="qr-totals__due">
                    <dt>Due</dt>
                    <dd>{paidDue.due}</dd>
                  </div>
                </>
              ) : null}
            </dl>
          </div>
        ) : null}
      </div>
      {printed ? (
        <div className={`qr-stamp${stampTone === "printed" ? "" : ` is-${stampTone}`}`} aria-hidden="true">
          {stamp}
          <small>{stampSub}</small>
        </div>
      ) : null}
      {onOpen ? <OpenButton busy={busy} onOpen={onOpen} /> : null}
    </div>
  );
}

/**
 * A tap on the printed bill opens Edit items — not one on a control inside it (the bill's own
 * Edit items button handles itself) and not the end of a text selection.
 */
export function openFromPaper(e: MouseEvent, open: () => void) {
  if ((e.target as HTMLElement).closest("button, a, input, label, select, textarea")) return;
  if (window.getSelection()?.toString()) return;
  open();
}

/** The printed bill's own Edit items button, top right on the slip (keyboard: Tab + Enter). */
export function OpenButton({ busy, onOpen }: { busy: boolean; onOpen: () => void }) {
  return (
    <button
      type="button"
      className="qr-open"
      disabled={busy}
      onClick={onOpen}
      title="Add items, or take some off (or tap the bill)"
    >
      <PenIcon />
      Edit items
    </button>
  );
}

function PenIcon() {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M12 20h9" />
      <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
    </svg>
  );
}

function BinIcon() {
  return (
    <svg
      width="16"
      height="16"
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
  );
}
