"use client";

import { useEffect, useRef, useState } from "react";

import { NC_REASONS, ReasonSheet } from "@/components/pos/ReasonSheet";
import { isApprovalCancelled, withManagerApproval } from "@/lib/managerApproval";
import { formatCurrency } from "@/lib/money";
import { api, ApiError } from "@/lib/pos/api";
import { LINE_DISCOUNT_OFFLINE_MESSAGE } from "@/lib/pos/lineDiscounts";
import type { Invoice } from "@/lib/pos/types";
import { isOnline } from "@/lib/ui/useOnline";

function isNetworkError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 0 || err.code === "network_error");
}

/** No payment yet (the server refuses whole-bill NC once money is in). */
export function billHasPayments(invoice: Pick<Invoice, "amount_paid" | "payments">): boolean {
  return Number(invoice.amount_paid ?? 0) > 0 || (invoice.payments?.length ?? 0) > 0;
}

/**
 * **No charge (whole bill)** for an open bill (line-discounts.md § Whole bill): reason
 * (`NC_REASONS` + free text) → manager PIN (`no_charge`, bound to the invoice) →
 * `POST /billing/invoices/<id>/no-charge/`. Every line becomes complimentary and the bill
 * total 0, which then closes with "Close bill" (no payment). Online only.
 * Render it only while the bill is open and has no payment.
 */
export function BillNoChargeButton({
  invoice,
  disabled = false,
  hideTrigger = false,
  openRequest = 0,
  onDone,
}: {
  invoice: Invoice;
  disabled?: boolean;
  /** No button of its own: the table bill opens the sheet from More (quick-bill.md § Table bill panel). */
  hideTrigger?: boolean;
  /** Bump to open the sheet (with `hideTrigger`). */
  openRequest?: number;
  /** The bill is now ₹0 — refetch the invoice and the order (lines are nc now). */
  onDone: (reason: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const currency = invoice.currency_code || "INR";
  const seenRequest = useRef(openRequest);
  useEffect(() => {
    if (openRequest === seenRequest.current) return;
    seenRequest.current = openRequest;
    if (disabled) return;
    setError(null);
    if (!isOnline()) {
      setError(LINE_DISCOUNT_OFFLINE_MESSAGE);
      return;
    }
    setOpen(true);
  }, [openRequest, disabled]);

  function openSheet() {
    setError(null);
    if (!isOnline()) {
      setError(LINE_DISCOUNT_OFFLINE_MESSAGE);
      return;
    }
    setOpen(true);
  }

  async function confirm(reason: string) {
    if (busy) return;
    if (!isOnline()) {
      setError(LINE_DISCOUNT_OFFLINE_MESSAGE);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await withManagerApproval(
        "no_charge",
        (headers) =>
          api<unknown>(`/billing/invoices/${invoice.id}/no-charge/`, {
            method: "POST",
            body: { reason },
            headers,
          }),
        {
          objectType: "Invoice",
          objectId: invoice.id,
          title: "Manager approval: No charge (whole bill)",
          description: `Whole bill ${formatCurrency(invoice.total, currency)} on the house · ${reason}`,
        },
      );
      setOpen(false);
      onDone(reason);
    } catch (err) {
      if (isApprovalCancelled(err)) return;
      setError(
        isNetworkError(err)
          ? LINE_DISCOUNT_OFFLINE_MESSAGE
          : err instanceof Error && err.message
            ? err.message
            : "Could not make this bill complimentary.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {hideTrigger ? null : (
        <button
          type="button"
          className="btn btn-ghost bill-nc-btn"
          disabled={disabled || busy}
          onClick={openSheet}
        >
          No charge (whole bill)
        </button>
      )}
      {error && !open ? (
        <p className="add-sheet-error bill-nc-error" role="alert">
          {error}
        </p>
      ) : null}
      {open ? (
        <ReasonSheet
          title="No charge: whole bill"
          reasons={NC_REASONS}
          confirmLabel="Make bill complimentary"
          busy={busy}
          error={error}
          onConfirm={(reason) => void confirm(reason)}
          onCancel={() => {
            if (busy) return;
            setOpen(false);
            setError(null);
          }}
        >
          Every item on this bill ({formatCurrency(invoice.total, currency)}) becomes complimentary:
          total 0, no GST, bill discount and service charge cleared. A manager PIN may be needed.
          Close the bill afterwards — no payment needed.
        </ReasonSheet>
      ) : null}
    </>
  );
}
