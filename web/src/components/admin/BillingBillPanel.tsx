"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CashTenderPanel,
  cashTenderBlocksClose,
  parseCashTendered,
} from "@/components/admin/CashTenderPanel";
import { apiFetch } from "@/lib/api";
import { resolveDiscount, type DiscountMode } from "@/lib/discount";
import { computeBillTax } from "@/lib/tax";
import { AppDialog } from "@/components/ui/AppDialog";
import { BillDiscountField } from "@/components/admin/BillDiscountField";

export type BillLine = {
  orderId: string;
  itemId: string;
  name: string;
  qty: number;
  unit_price: number;
  note?: string | null;
  /** From a later KOT after first order on this table (Add items). */
  isAdded?: boolean;
};

type Props = {
  tableId: string;
  tableName: string;
  tableStatus: string;
  lines: BillLine[];
  taxPercent: number;
  taxInclusive?: boolean;
  cgstPercent?: number;
  sgstPercent?: number;
  cgstLabel?: string;
  sgstLabel?: string;
  discountPinPercent?: number;
  /** True when floor staff already printed guest bill for this table. */
  staffBillPrinted?: boolean;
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
  taxInclusive = false,
  cgstPercent,
  sgstPercent,
  cgstLabel = "CGST",
  sgstLabel = "SGST",
  discountPinPercent = 10,
  staffBillPrinted = false,
  onChanged,
  onClosePanel,
  onAddItems,
}: Props) {
  const [method, setMethod] = useState("CASH");
  const [cashGiven, setCashGiven] = useState("");
  const [discountMode, setDiscountMode] = useState<DiscountMode>("percent");
  const [discountInput, setDiscountInput] = useState("");
  const [managerPin, setManagerPin] = useState("");
  const [pinError, setPinError] = useState<string | null>(null);
  const [printOnPay, setPrintOnPay] = useState(!staffBillPrinted);
  const [busy, setBusy] = useState(false);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [paidOk, setPaidOk] = useState<{ amount: number; method: string } | null>(null);

  useEffect(() => {
    setPrintOnPay(!staffBillPrinted);
    setDiscountInput("");
    setDiscountMode("percent");
    setManagerPin("");
    setPinError(null);
  }, [tableId, staffBillPrinted]);

  const subtotal = useMemo(
    () => lines.reduce((s, l) => s + l.unit_price * l.qty, 0),
    [lines],
  );
  const { discount, discountPct } = resolveDiscount(discountInput, discountMode, subtotal);
  const { tax, due, cgst, sgst, taxableValue } = computeBillTax(
    subtotal,
    discount,
    taxPercent,
    taxInclusive,
    { cgstPercent, sgstPercent, cgstLabel, sgstLabel },
  );

  const needsManagerPin =
    discount > 0 && discountPinPercent > 0 && discountPct >= discountPinPercent;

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
    if (needsManagerPin && managerPin.trim().length !== 4) {
      setPinError(`Enter 4-digit manager PIN (discount ≥ ${discountPinPercent}%).`);
      setError(null);
      return;
    }
    setBusy(true);
    setError(null);
    setPinError(null);
    try {
      const body: {
        table_id: string;
        method: string;
        discount_amount?: number;
        amount_tendered?: number;
        manager_pin?: string;
        print_bill?: boolean;
      } = {
        table_id: tableId,
        method,
        print_bill: printOnPay,
      };
      if (discount > 0) body.discount_amount = discount;
      if (needsManagerPin) body.manager_pin = managerPin.trim();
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
      setManagerPin("");
      setPinError(null);
      setPaidOk({ amount: due, method });
      onChanged();
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Could not close bill";
      if (/pin/i.test(msg)) {
        setPinError(msg);
        setError(null);
      } else {
        setPinError(null);
        setError(msg);
      }
    } finally {
      setBusy(false);
    }
  }

  function finishPaid() {
    setPaidOk(null);
    onClosePanel();
  }

  return (
    <div className="bill-panel">
      {paidOk ? (
        <AppDialog
          open
          variant="success"
          title="Payment recorded"
          message={`${formatMoney(paidOk.amount)} collected for ${tableName}`}
          primaryLabel="Done"
          onClose={finishPaid}
          onPrimary={finishPaid}
        />
      ) : null}
      <div className="bill-panel-head">
        <div className="bill-panel-head-main">
          <h2>{tableName}</h2>
          <p className="meta-line">
            {tableStatus === "BILLING" ? "Ready to bill" : "Occupied"} · {lines.length} line
            {lines.length === 1 ? "" : "s"}
          </p>
        </div>
        <div className="bill-panel-head-actions">
          {onAddItems ? (
            <button
              type="button"
              className="btn btn-ghost bill-add-items-top"
              disabled={busy}
              onClick={onAddItems}
            >
              <span className="material-symbols-outlined" aria-hidden>
                add
              </span>
              Add items
            </button>
          ) : null}
          <button type="button" className="icon-btn" onClick={onClosePanel} aria-label="Close">
            <span className="material-symbols-outlined">close</span>
          </button>
        </div>
      </div>

      <div className="bill-panel-body">
        <div className="bill-items-block">
          <div className="bill-items-head">
            <strong>Items</strong>
          </div>
          {lines.length === 0 ? (
            <p className="dash-empty">No open items — use Add items above.</p>
          ) : (
            <ul className="bill-lines">
              {lines.map((line) => (
                <li
                  key={line.itemId}
                  className={`bill-line${line.isAdded ? " is-added" : ""}`}
                >
                  <div className="bill-line-main">
                    <span className="bill-line-name">
                      <span className="bill-line-name-text">{line.name}</span>
                      {line.isAdded ? (
                        <span className="bill-line-tag" title="Added after first order">
                          Added to bill
                        </span>
                      ) : null}
                      {line.note ? <em className="bill-line-note">{line.note}</em> : null}
                    </span>
                    <span className="bill-line-qty mono">×{line.qty}</span>
                    <span className="bill-line-amt mono">
                      {formatMoney(line.unit_price * line.qty)}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="icon-btn bill-line-delete"
                    disabled={busy || removingId === line.itemId}
                    onClick={() => removeLine(line)}
                    aria-label={`Remove ${line.name}`}
                    title="Remove"
                  >
                    <span className="material-symbols-outlined" aria-hidden>
                      {removingId === line.itemId ? "hourglass_empty" : "close"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="bill-checkout">
          <div className="bill-due-card">
            <span className="bill-due-label">Net total</span>
            <strong className="bill-due-value mono">{formatMoney(due)}</strong>
          </div>

          <div className="bill-breakdown">
            <div className="bill-total-row">
              <span>Taxable value</span>
              <span className="mono">{formatMoney(taxableValue)}</span>
            </div>
            {discount > 0 ? (
              <div className="bill-total-row is-disc">
                <span>
                  Discount
                  {discountPct > 0 ? ` (${discountPct.toFixed(discountPct % 1 ? 1 : 0)}%)` : ""}
                </span>
                <span className="mono">−{formatMoney(discount)}</span>
              </div>
            ) : null}
            {tax > 0 ? (
              <>
                <div className="bill-total-row">
                  <span>GST total{taxInclusive ? " (incl.)" : " (+)"}</span>
                  <span className="mono">{formatMoney(tax)}</span>
                </div>
                <div className="bill-total-row bill-tax-split">
                  <span>
                    {sgstLabel} ({sgstPercent ?? taxPercent / 2}%)
                  </span>
                  <span className="mono">{formatMoney(sgst)}</span>
                </div>
                <div className="bill-total-row bill-tax-split">
                  <span>
                    {cgstLabel} ({cgstPercent ?? taxPercent / 2}%)
                  </span>
                  <span className="mono">{formatMoney(cgst)}</span>
                </div>
              </>
            ) : null}
            <BillDiscountField
              id="bill-discount"
              mode={discountMode}
              value={discountInput}
              disabled={busy || lines.length === 0}
              mirrorHint={
                discount > 0
                  ? discountMode === "percent"
                    ? `= ${formatMoney(discount)}`
                    : `= ${discountPct.toFixed(discountPct % 1 ? 1 : 0)}%`
                  : undefined
              }
              onModeChange={(next) => {
                setDiscountMode(next);
                setDiscountInput("");
                setManagerPin("");
                setPinError(null);
              }}
              onChange={(v) => {
                setDiscountInput(v);
                setManagerPin("");
                setPinError(null);
              }}
            />
            {needsManagerPin ? (
              <div className="bill-pin-field">
                <div className="bill-discount-inline">
                  <label htmlFor="bill-mgr-pin">Manager PIN</label>
                  <input
                    id="bill-mgr-pin"
                    type="password"
                    inputMode="numeric"
                    maxLength={4}
                    placeholder="4 digits"
                    value={managerPin}
                    disabled={busy}
                    aria-invalid={Boolean(pinError)}
                    aria-describedby={pinError ? "bill-mgr-pin-error" : undefined}
                    onChange={(e) => {
                      setManagerPin(e.target.value.replace(/\D/g, "").slice(0, 4));
                      setPinError(null);
                    }}
                    autoComplete="off"
                  />
                </div>
                {pinError ? (
                  <p id="bill-mgr-pin-error" className="bill-pin-error" role="alert">
                    {pinError}
                  </p>
                ) : null}
              </div>
            ) : null}
          </div>

          <div className="bill-pay-block">
            <span className="bill-pay-label">Payment</span>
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
                Ask guest to pay {formatMoney(due)} on UPI, then mark paid.
              </p>
            ) : null}

            {error ? <p className="cash-tender-balance is-short">{error}</p> : null}

            {staffBillPrinted ? (
              <p className="meta-line">Staff already printed guest bill.</p>
            ) : null}
            <label className="field-check bill-print-on-pay">
              <input
                type="checkbox"
                checked={printOnPay}
                disabled={busy || lines.length === 0}
                onChange={(e) => setPrintOnPay(e.target.checked)}
              />
              <span>
                {staffBillPrinted
                  ? "Print bill again on Mark paid"
                  : "Print bill on Mark paid"}
              </span>
            </label>
            <button
              type="button"
              className="btn btn-ghost"
              disabled={busy || lines.length === 0}
              onClick={async () => {
                setBusy(true);
                setError(null);
                try {
                  await apiFetch("/billing/print-bill", {
                    method: "POST",
                    body: JSON.stringify({ table_id: tableId }),
                  });
                  onChanged();
                } catch (e) {
                  setError(e instanceof Error ? e.message : "Could not print bill");
                } finally {
                  setBusy(false);
                }
              }}
            >
              Print bill now
            </button>
          </div>

          <div className="bill-checkout-actions">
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
      </div>
    </div>
  );
}
