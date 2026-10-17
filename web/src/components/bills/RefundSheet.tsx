"use client";

import { useMemo, useRef, useState } from "react";

import {
  createCreditNote,
  formatAmount,
  REFUND_METHODS,
  REFUND_REASONS,
  type ApiFn,
  type Bill,
  type InvoiceCredit,
  type RefundMethod,
  type RefundMode,
  type RefundReason,
} from "@/lib/bills";
import { nameWithModifiers } from "@/lib/lineModifiers";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { moneyUnits } from "@/lib/money";
import { newClientUuid } from "@/lib/pos/offline/outbox";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/**
 * Refund / credit-note form (credit-notes.md): full, selected lines + qty, or amount;
 * reason, refund method, optional restock. A cashier gets the manager PIN pad (refund).
 * One idempotency key per open sheet, so a retried submit never issues two notes.
 */
export function RefundSheet({
  api,
  bill,
  credit,
  onClose,
  onDone,
}: {
  api: ApiFn;
  bill: Bill;
  credit: InvoiceCredit;
  onClose: () => void;
  onDone: (creditNoteId: string) => void;
}) {
  const cur = bill.currency_code || "INR";
  const [mode, setMode] = useState<RefundMode>("full");
  const [qty, setQty] = useState<Record<string, string>>({});
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState<RefundReason>("returned");
  const [reasonNote, setReasonNote] = useState("");
  const [method, setMethod] = useState<RefundMethod>("cash");
  const [restock, setRestock] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const keyRef = useRef(newClientUuid());
  const formRef = useRef<HTMLFormElement>(null);
  useDialog(formRef, onClose, { canClose: !busy });
  const backdrop = useBackdropDismiss(onClose, !busy);

  // A complimentary (NC) line has nothing to refund: remaining value 0 (line-discounts.md).
  const refundable = credit.lines.filter(
    (l) => Number(l.remaining_quantity) > 0 && moneyUnits(l.remaining_total) > 0,
  );
  const freeLines = credit.lines.filter(
    (l) => Number(l.remaining_quantity) > 0 && moneyUnits(l.remaining_total) <= 0,
  ).length;

  const estimate = useMemo(() => {
    if (mode === "full") return Number(credit.remaining_total);
    if (mode === "amount") return Number(amount) || 0;
    return credit.lines.reduce((sum, l) => {
      const q = Number(qty[l.invoice_line_id] || 0);
      const lineQty = Number(l.quantity) || 1;
      return sum + (q > 0 ? (Number(l.line_total) * q) / lineQty : 0);
    }, 0);
  }, [mode, amount, qty, credit]);

  /**
   * Max refund the manager approves. Full/amount refunds are exact; an item refund is an
   * estimate until the server splits discount/round-off, so allow ₹1 of headroom (never
   * more than what is left to credit).
   */
  function approvedCeiling(): string {
    const left = Number(credit.remaining_total) || 0;
    if (mode === "full") return left.toFixed(2);
    if (mode === "amount") return (Number(amount) || 0).toFixed(2);
    return Math.min(left, Math.ceil(estimate) + 1).toFixed(2);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const lines =
      mode === "lines"
        ? Object.entries(qty)
            .filter(([, v]) => Number(v) > 0)
            .map(([invoice_line_id, quantity]) => ({ invoice_line_id, quantity }))
        : undefined;
    if (mode === "lines" && (!lines || lines.length === 0)) {
      setError("Choose at least one item and quantity.");
      return;
    }
    if (mode === "amount" && !(Number(amount) > 0)) {
      setError("Enter the amount to refund.");
      return;
    }
    if (reason === "other" && reasonNote.trim().length < 3) {
      setError("Describe the reason (at least 3 characters).");
      return;
    }
    setBusy(true);
    try {
      const body = {
        mode,
        lines,
        amount: mode === "amount" ? Number(amount).toFixed(2) : undefined,
        reason_code: reason,
        reason_note: reasonNote.trim(),
        refund_method: method,
        restock: mode !== "amount" && restock,
        idempotency_key: keyRef.current,
      };
      const note = await withManagerApproval(
        "refund",
        (headers) => createCreditNote(api, bill.id, body, headers),
        {
          // Token is bound to this bill and covers at most `approvedCeiling`.
          objectType: "Invoice",
          objectId: bill.id,
          amount: approvedCeiling(),
          description: `Refund on ${bill.number}: ${mode === "lines" ? "≈ " : ""}${formatAmount(estimate, cur)}`,
        },
      );
      onDone(note.id);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(err instanceof Error ? err.message : "Refund failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="bh-sheet-backdrop" role="presentation" {...backdrop}>
      <form
        ref={formRef}
        className="bh-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby="bh-refund-title"
        onSubmit={submit}
      >
        <h2 id="bh-refund-title">Refund · {bill.number}</h2>
        <p className="bh-muted">
          Left to credit: {formatAmount(credit.remaining_total, cur)}. Issues a credit note; the
          original bill is not changed.
        </p>

        <fieldset className="bh-seg">
          <legend>What to refund</legend>
          {(
            [
              ["full", "Full bill"],
              ["lines", "Select items"],
              ["amount", "Amount"],
            ] as [RefundMode, string][]
          ).map(([value, label]) => (
            <label key={value} className={`bh-seg-opt${mode === value ? " is-on" : ""}`}>
              <input
                type="radio"
                name="refund-mode"
                value={value}
                checked={mode === value}
                onChange={() => setMode(value)}
              />
              {label}
            </label>
          ))}
        </fieldset>

        {mode === "lines" ? (
          <div className="bh-qty-list">
            {refundable.length === 0 ? (
              <p className="bh-muted">No items left to refund by quantity.</p>
            ) : null}
            {freeLines > 0 ? (
              <p className="bh-muted">
                {freeLines} complimentary item{freeLines === 1 ? " is" : "s are"} not listed: nothing was
                charged, so there is nothing to refund.
              </p>
            ) : null}
            {refundable.map((l) => (
              <label key={l.invoice_line_id} className="bh-qty-row">
                <span>
                  {nameWithModifiers(l.name, l.modifiers)}
                  <small className="bh-muted">
                    {" "}
                    · up to {Number(l.remaining_quantity)} ·{" "}
                    {formatAmount(l.unit_price, cur)} each
                  </small>
                </span>
                <input
                  type="number"
                  inputMode="decimal"
                  min={0}
                  max={Number(l.remaining_quantity)}
                  step="1"
                  value={qty[l.invoice_line_id] ?? ""}
                  aria-label={`Quantity to refund for ${nameWithModifiers(l.name, l.modifiers)}`}
                  onChange={(e) =>
                    setQty((prev) => ({ ...prev, [l.invoice_line_id]: e.target.value }))
                  }
                />
              </label>
            ))}
          </div>
        ) : null}

        {mode === "amount" ? (
          <label className="bh-field">
            <span>Amount (incl. tax)</span>
            <input
              type="number"
              inputMode="decimal"
              min="0.01"
              step="0.01"
              max={credit.remaining_total}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              required
            />
          </label>
        ) : null}

        <label className="bh-field">
          <span>Reason</span>
          <select value={reason} onChange={(e) => setReason(e.target.value as RefundReason)}>
            {REFUND_REASONS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
        <label className="bh-field">
          <span>Note{reason === "other" ? " (required)" : " (optional)"}</span>
          <input
            type="text"
            maxLength={255}
            value={reasonNote}
            onChange={(e) => setReasonNote(e.target.value)}
          />
        </label>
        <label className="bh-field">
          <span>Refund by</span>
          <select value={method} onChange={(e) => setMethod(e.target.value as RefundMethod)}>
            {REFUND_METHODS.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
        </label>
        {mode !== "amount" ? (
          <label className="bh-check">
            <input
              type="checkbox"
              checked={restock}
              onChange={(e) => setRestock(e.target.checked)}
            />
            Put items back in stock (not served / unopened)
          </label>
        ) : null}

        {error ? (
          <p className="bh-error" role="alert">
            {error}
          </p>
        ) : null}

        <div className="bh-sheet-actions">
          <button type="button" className="bh-btn bh-btn--ghost" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button type="submit" className="bh-btn bh-btn--danger" disabled={busy}>
            {/* Item refunds are an estimate until the server splits discount/round-off. */}
            {busy ? "Issuing…" : `Refund ${mode === "lines" ? "≈ " : ""}${formatAmount(estimate, cur)}`}
          </button>
        </div>
      </form>
    </div>
  );
}
