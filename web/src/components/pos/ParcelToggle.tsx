"use client";

import { useId, useRef, useState } from "react";

import { api, ApiError } from "@/lib/pos/api";
import { mutateOrQueue } from "@/lib/pos/offline/mutate";
import { IDEMPOTENCY_HEADER, newClientUuid } from "@/lib/pos/offline/outbox";
import {
  isParcelOrder,
  PARCEL_BILL_SYNC_MESSAGE,
  PARCEL_OPEN_BILL_OFFLINE_MESSAGE,
  parcelRequest,
  parcelRoute,
} from "@/lib/pos/packing";
import type { Invoice, Order } from "@/lib/pos/types";
import { isOnline, useOnline } from "@/lib/ui/useOnline";

/** What the ticket applies after a Parcel change. */
export type ParcelOutcome =
  /** Server answered: use its order; refetch the open bill when `invoiceId` is set. */
  | { kind: "saved"; order: Order; isParcel: boolean; invoiceId: string | null }
  /** Offline, no bill: queued as `order.parcel` (the optimistic flag stays). */
  | { kind: "queued"; isParcel: boolean };

function isNetworkError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 0 || err.code === "network_error");
}

/**
 * **Parcel** chip in the ticket header (packing-charge.md § POS UI). Render it only when the
 * shop charges packing and the order is active.
 *
 * - No open bill: optimistic flip, then `POST /orders/<id>/parcel/` through the outbox
 *   (kind `order.parcel`, scope = order) — queued while offline.
 * - Open bill: online only (the amount due changes). The page is told to hold other bill
 *   actions while it runs and to refetch the invoice afterwards. Offline it explains instead.
 *
 * Errors stay under the chip (ApiError messages carry "(Ref: <request_id>)").
 */
export function ParcelToggle({
  order,
  openInvoice,
  disabled = false,
  blockedReason = null,
  onOptimistic,
  onBillPending,
  onSaved,
}: {
  order: Order;
  /** The open bill on this ticket (an offline estimate too), or null. */
  openInvoice: Pick<Invoice, "id" | "number"> | null;
  disabled?: boolean;
  /** Shown under the chip and blocks the tap (e.g. open bill and this role can't bill). */
  blockedReason?: string | null;
  /** Flip `order.is_parcel` locally (no-bill path), and back if the server refuses. */
  onOptimistic: (isParcel: boolean) => void;
  /** Open-bill path: hold pay / close while the bill is being recalculated. */
  onBillPending?: (pending: boolean) => void;
  onSaved: (outcome: ParcelOutcome) => void | Promise<void>;
}) {
  const hintId = useId();
  const online = useOnline();
  const [pending, setPending] = useState(false);
  const pendingRef = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const on = isParcelOrder(order);
  const provisionalBill = !!openInvoice && openInvoice.number === "OFFLINE";
  // Shown before the tap so nobody tries during a rush; the chip stays focusable (aria-disabled).
  const blockedHint = blockedReason
    ? blockedReason
    : openInvoice
    ? !online
      ? PARCEL_OPEN_BILL_OFFLINE_MESSAGE
      : provisionalBill
        ? PARCEL_BILL_SYNC_MESSAGE
        : null
    : null;
  const message = error ?? blockedHint;

  async function toggle() {
    if (disabled || pendingRef.current) return;
    if (blockedReason) {
      setError(blockedReason);
      return;
    }
    const next = !on;
    const route = parcelRoute({ openBill: !!openInvoice, provisionalBill, online: isOnline() });
    if (route === "offline_blocked") {
      setError(PARCEL_OPEN_BILL_OFFLINE_MESSAGE);
      return;
    }
    if (route === "sync_blocked") {
      setError(PARCEL_BILL_SYNC_MESSAGE);
      return;
    }
    setError(null);
    pendingRef.current = true;
    setPending(true);
    const req = parcelRequest(order.id, next);
    try {
      if (route === "queue") {
        onOptimistic(next);
        const result = await mutateOrQueue<Order>(req);
        if ("queued" in result && result.queued) await onSaved({ kind: "queued", isParcel: next });
        else await onSaved({ kind: "saved", order: result.data, isParcel: next, invoiceId: null });
      } else if (openInvoice) {
        onBillPending?.(true);
        const o = await api<Order>(req.path, {
          method: req.method,
          body: req.body,
          headers: { [IDEMPOTENCY_HEADER]: newClientUuid() },
        });
        await onSaved({ kind: "saved", order: o, isParcel: next, invoiceId: openInvoice.id });
      }
    } catch (err) {
      if (route === "queue") onOptimistic(!next);
      setError(
        isNetworkError(err)
          ? PARCEL_OPEN_BILL_OFFLINE_MESSAGE
          : err instanceof Error && err.message
            ? err.message
            : "Could not change Parcel. Try again.",
      );
    } finally {
      if (route === "online") onBillPending?.(false);
      pendingRef.current = false;
      setPending(false);
    }
  }

  return (
    <div className="parcel-toggle">
      <button
        type="button"
        className={`pay-chip parcel-chip${on ? " is-active" : ""}`}
        aria-pressed={on}
        aria-disabled={blockedHint ? true : undefined}
        aria-busy={pending || undefined}
        aria-describedby={message ? hintId : undefined}
        disabled={disabled}
        onClick={() => void toggle()}
      >
        Parcel
      </button>
      {message ? (
        <p id={hintId} className={`parcel-toggle__msg${error ? " is-error" : ""}`} role={error ? "alert" : undefined}>
          {message}
        </p>
      ) : null}
    </div>
  );
}
