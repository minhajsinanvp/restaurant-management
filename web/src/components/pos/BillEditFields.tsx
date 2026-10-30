"use client";

import type { ReactNode } from "react";

import { VOID_REASONS } from "@/components/pos/ReasonSheet";
import type { BillEdit } from "@/lib/pos/billEdit";
import { removedCount, removedValue } from "@/lib/pos/removeItems";

/**
 * Edit items, under the slip (quick-bill.md § Edit items on a printed bill): the "that is every
 * item" note, and — when something comes off — reason chips + text and, for a cashier with the
 * shop's PIN switch on, the manager PIN box (Enter saves and prints). Counter and ticket.
 */
export function BillEditFields({
  edit,
  busy,
  money,
  emptyNote,
  onInput,
  onPinEnter,
}: {
  edit: BillEdit;
  busy: boolean;
  money: (v: string | number | null | undefined, currency?: string) => string;
  /** "That is every item. To cancel the whole bill, …" (where depends on the screen). */
  emptyNote: ReactNode;
  /** A reason or PIN changed: a new save attempt, the old error goes. */
  onInput: () => void;
  onPinEnter: () => void;
}) {
  const target = edit.editing;
  if (!target) return null;
  if (edit.empty) {
    return (
      <p className="qr-edit__note" role="status">
        {emptyNote}
      </p>
    );
  }
  if (edit.remove.length === 0) return null;
  return (
    <div
      className="qr-edit"
      role="group"
      aria-label={`Taking off ${removedCount(target.lines, edit.keep)} item(s), ${money(removedValue(target.lines, edit.keep), target.currency)}`}
    >
      <div className="disc-reason-chips" role="group" aria-label="Reason">
        {VOID_REASONS.map((r) => (
          <button
            key={r}
            type="button"
            className="disc-reason-chip"
            aria-pressed={edit.reason === r}
            disabled={busy}
            onClick={() => {
              edit.setReason(r);
              onInput();
            }}
          >
            {r}
          </button>
        ))}
      </div>
      <div className="qr-edit__fields">
        <label className="sr-only" htmlFor="qr-edit-reason">
          Reason (at least 3 characters)
        </label>
        <input
          id="qr-edit-reason"
          ref={edit.reasonRef}
          className="qr-edit__input"
          placeholder="Reason: tap one or type"
          value={edit.reason}
          maxLength={255}
          disabled={busy}
          onChange={(e) => {
            edit.setReason(e.target.value);
            onInput();
          }}
        />
        {edit.needsPin ? (
          <label className="qr-edit__pin">
            <span className="sr-only">Manager PIN (4–6 digits)</span>
            <input
              ref={edit.pinRef}
              className="qr-edit__input"
              type="password"
              inputMode="numeric"
              autoComplete="off"
              pattern="[0-9]*"
              maxLength={6}
              placeholder="Manager PIN"
              value={edit.pin}
              disabled={busy}
              onChange={(e) => {
                edit.setPin(e.target.value.replace(/\D/g, "").slice(0, 6));
                onInput();
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  onPinEnter();
                }
              }}
            />
          </label>
        ) : null}
      </div>
    </div>
  );
}
