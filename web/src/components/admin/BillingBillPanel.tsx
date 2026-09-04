"use client";

import { useMemo, useState } from "react";
import {
  CashTenderPanel,
  cashTenderBlocksClose,
  parseCashTendered,
} from "@/components/admin/CashTenderPanel";
import { apiFetch } from "@/lib/api";

export type BillLine = {
  orderId: string;
  itemId: string;
  name: string;
  qty: number;
  unit_price: number;
  note?: string | null;
};

type Props = {
  tableId: string;
  tableName: string;
  tableStatus: string;
  lines: BillLine[];
  taxPercent: number;
  onChanged: () => void;
  onClosePanel: () => void;
  /** Fast path: open menu composer for this table. */
  onAddItems?: () => void;
};

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

export function BillingBillPanel({
  tableId,
  tableName,
  tableStatus,
  lines,
  taxPercent,
  onChanged,
  onClosePanel,
  onAddItems,
}: Props) {
  const [method, setMethod] = useState("CASH");
  const [cashGiven, setCashGiven] = useState("");
  const [discountInput, setDiscountInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const subtotal = useMemo(
    () => lines.reduce((s, l) => s + l.unit_price * l.qty, 0),
    [lines],
  );
  const discountRaw = Number(discountInput.trim() || 0);
  const discount =
    Number.isFinite(discountRaw) && discountRaw > 0
      ? Math.min(Math.floor(discountRaw), subtotal)
      : 0;
  const taxable = Math.max(0, subtotal - discount);
  const tax = Math.round((taxable * taxPercent) / 100);
  const due = taxable + tax;

  const blockClose =
    lines.length === 0 ||
    (method === "CASH" && cashTenderBlocksClose(due, cashGiven));

  async function removeLine(line: BillLine) {
    if (!confirm(`Remove ${line.qty}× ${line.name} from the bill?`)) return;
    setRemovingId(line.itemId);
    setError(null);
    try {
      await apiFetch(`/orders/${line.orderId}/items/${line.itemId}/`, {
        method: "DELETE",
      });
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not remove item");
    } finally {
      setRemovingId(null);
    }
  }

  async function markPaid() {
    if (blockClose) return;
    setBusy(true);
    setError(null);
    try {
      const body: {
        table_id: string;
        method: string;
        discount_amount?: number;
        amount_tendered?: number;
      } = {
        table_id: tableId,
        method,
      };
      if (discount > 0) body.discount_amount = discount;
      if (method === "CASH") {
        const tendered = parseCashTendered(cashGiven);
        if (tendered != null) body.amount_tendered = tendered;
      }
      await apiFetch("/billing/close", {
        method: "POST",
        body: JSON.stringify(body),
      });
      setCashGiven("");
      setDiscountInput("");
      onChanged();
      onClosePanel();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not close bill");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="bill-panel">
      <div className="bill-panel-head">
        <div>
          <h2>{tableName}</h2>
          <p className="meta-line">
            {tableStatus === "BILLING" ? "Ready to bill" : "Occupied"} · {lines.length} line
            {lines.length === 1 ? "" : "s"}
          </p>
        </div>
        <button type="button" className="icon-btn" onClick={onClosePanel} aria-label="Close">
          <span className="material-symbols-outlined">close</span>
        </button>
      </div>

      <div className="bill-panel-body">
        {lines.length === 0 ? (
          <p className="dash-empty">No open items on this table.</p>
        ) : (
          <div className="table-wrap bill-lines-wrap">
            <table className="data-table bill-lines-table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th className="bill-col-qty">Qty</th>
                  <th className="bill-col-rate">Rate</th>
                  <th className="bill-col-amt">Amount</th>
                  <th className="bill-col-act">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {lines.map((line) => (
                  <tr key={line.itemId}>
                    <td>
                      <strong>{line.name}</strong>
                      {line.note ? <span className="bill-line-note">{line.note}</span> : null}
                    </td>
                    <td className="bill-col-qty mono">{line.qty}</td>
                    <td className="bill-col-rate mono">{formatMoney(line.unit_price)}</td>
                    <td className="bill-col-amt mono">
                      {formatMoney(line.unit_price * line.qty)}
                    </td>
                    <td className="bill-col-act">
                      <button
                        type="button"
                        className="icon-btn bill-line-delete"
                        disabled={busy || removingId === line.itemId}
                        onClick={() => removeLine(line)}
                        aria-label={`Remove ${line.name}`}
                        title="Remove"
                      >
                        <span className="material-symbols-outlined" aria-hidden>
                          {removingId === line.itemId ? "hourglass_empty" : "delete"}
                        </span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="bill-totals">
          <div className="bill-total-row">
            <span>Subtotal</span>
            <span>{formatMoney(subtotal)}</span>
          </div>
          <div className="field bill-discount-field">
            <label htmlFor="bill-discount">Discount ₹</label>
            <input
              id="bill-discount"
              type="number"
              min={0}
              step={1}
              inputMode="numeric"
              placeholder="0"
              value={discountInput}
              disabled={busy || lines.length === 0}
              onChange={(e) => setDiscountInput(e.target.value)}
            />
          </div>
          {discount > 0 ? (
            <div className="bill-total-row is-disc">
              <span>Discount</span>
              <span>−{formatMoney(discount)}</span>
            </div>
          ) : null}
          {tax > 0 ? (
            <div className="bill-total-row">
              <span>Tax ({taxPercent}%)</span>
              <span>{formatMoney(tax)}</span>
            </div>
          ) : null}
          <div className="bill-total-row is-due">
            <span>Due</span>
            <span>{formatMoney(due)}</span>
          </div>
        </div>

        <div className="field">
          <label>Collect from guest</label>
          <div className="bill-pay-methods" role="group" aria-label="Payment method">
            {(
              [
                ["CASH", "Cash"],
                ["UPI", "UPI"],
                ["CARD", "Card"],
                ["OTHER", "Other"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                className={`bill-pay-chip${method === value ? " is-active" : ""}`}
                disabled={busy}
                onClick={() => {
                  setMethod(value);
                  setCashGiven("");
                }}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {method === "CASH" ? (
          <CashTenderPanel
            billTotal={due}
            cashGiven={cashGiven}
            onCashGivenChange={setCashGiven}
            disabled={busy || lines.length === 0}
          />
        ) : null}

        {method === "UPI" ? (
          <p className="meta-line bill-upi-hint">
            Ask the guest to pay {formatMoney(due)} on UPI, then mark paid when done.
          </p>
        ) : null}

        {error ? <p className="cash-tender-balance is-short">{error}</p> : null}

        {onAddItems ? (
          <button
            type="button"
            className="btn btn-ghost bill-add-items"
            disabled={busy}
            onClick={onAddItems}
          >
            <span className="material-symbols-outlined" aria-hidden>
              add_circle
            </span>
            Add items
          </button>
        ) : null}

        <button
          type="button"
          className="btn btn-primary bill-mark-paid"
          disabled={busy || blockClose}
          onClick={markPaid}
        >
          {busy ? "Closing…" : "Mark paid"}
        </button>
      </div>
    </div>
  );
}
