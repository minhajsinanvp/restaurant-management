/**
 * Quick bill calls (docs/v2/types/quick-bill.md): the sale, the unpaid-bills list and settle.
 *
 * Like `mutateOrQueue`, the online attempt carries `Idempotency-Key: <client_uuid>` and a
 * network failure queues the same job. Unlike it, the queued body can differ from the online
 * one: the total check (`expected_total` / `expected_due`) is left out of a replay, so a sale
 * the cashier already took money for is never refused later for a price change.
 */
import { featureDisabledModule } from "@/lib/apiCore";
import { api, ApiError, apiWithMeta } from "@/lib/pos/api";
import { enqueueOutbox, IDEMPOTENCY_HEADER } from "@/lib/pos/offline/outbox";
import {
  offlineQuickSaleBody,
  splitParts,
  type QuickPayMethod,
  type QuickSaleBody,
  type QuickSplit,
} from "@/lib/pos/quickBill";
import type { RemoveRow } from "@/lib/pos/removeItems";
import type { Invoice, Order } from "@/lib/pos/types";
import type { StaffRef } from "@/lib/staffRef";

export type QuickSaleResult = { order: Order; invoice: Invoice | null };

/** `GET /billing/invoices/unpaid/` row. */
export type UnpaidBill = {
  id: string;
  number: string;
  order_id: string | null;
  order_number: string;
  label: string;
  token_number: number | null;
  /** Parcel contact of the bill's order ("" when none; missing on an older API). */
  parcel_name?: string;
  parcel_phone?: string;
  total: string;
  amount_paid: string;
  amount_due: string;
  currency_code: string;
  created_at: string;
  taken_by?: StaffRef | null;
};

/** `meta` is the envelope's meta (e.g. settle's `bill_print_skipped`). */
export type Sent<T> = { data: T; meta?: Record<string, unknown>; queued?: false } | { queued: true };

/** `meta.pre_bill_job_id` of quick-sale `bill` / quick-edit: the pre-bill slip queued for the
 * print app, null when nothing was queued (quick-bill.md § Pre-bill slip). */
export function preBillJobId(meta: Record<string, unknown> | undefined): string | null {
  const id = meta?.pre_bill_job_id;
  return typeof id === "string" && id ? id : null;
}

function isNetwork(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 0 || err.code === "network_error");
}

async function sendOrQueue<T>(opts: {
  path: string;
  body: object;
  offlineBody: object;
  kind: string;
  clientUuid: string;
  /** false → a network failure is thrown, never queued. */
  queue?: boolean;
  /** Extra headers on the online attempt only (a manager approval is never replayed). */
  headers?: Record<string, string>;
}): Promise<Sent<T>> {
  try {
    if (typeof navigator !== "undefined" && !navigator.onLine) {
      throw new ApiError(0, "network_error", "Offline");
    }
    const { data, meta } = await apiWithMeta<T>(opts.path, {
      method: "POST",
      body: opts.body,
      headers: { ...opts.headers, [IDEMPOTENCY_HEADER]: opts.clientUuid },
    });
    return { data, meta };
  } catch (err) {
    if (!isNetwork(err) || opts.queue === false) throw err;
    await enqueueOutbox({
      client_uuid: opts.clientUuid,
      method: "POST",
      path: opts.path,
      body: opts.offlineBody,
      kind: opts.kind,
    });
    return { queued: true };
  }
}

/**
 * `POST /orders/quick-sale/` — pay now, bill now (pay later) or hold. A hold opens the ticket
 * straight away and a discount carries a manager approval, so neither is ever queued: offline
 * they fail like any other online-only action. `headers`: the approval (`X-Manager-Approval`).
 */
export function postQuickSale(
  body: QuickSaleBody,
  headers?: Record<string, string>,
): Promise<Sent<QuickSaleResult>> {
  return sendOrQueue<QuickSaleResult>({
    path: "/orders/quick-sale/",
    body,
    offlineBody: offlineQuickSaleBody(body),
    kind: "order.quick_sale",
    clientUuid: body.client_uuid,
    queue: body.action !== "hold" && !body.discount,
    headers,
  });
}

/**
 * `POST /billing/invoices/<id>/settle/` — pay what is due and close, in one call: one `method`,
 * or a `split` (the typed cash part, the rest on UPI / card — quick-bill.md § Discount and split pay).
 */
export function settleBill(opts: {
  invoiceId: string;
  method: QuickPayMethod;
  split?: QuickSplit | null;
  reference?: string;
  expectedDue?: string;
  clientUuid: string;
}): Promise<Sent<Invoice>> {
  const body = opts.split
    ? { payments: splitParts(opts.split) }
    : {
        method: opts.method,
        ...(opts.reference?.trim() ? { reference: opts.reference.trim().slice(0, 64) } : {}),
      };
  return sendOrQueue<Invoice>({
    path: `/billing/invoices/${opts.invoiceId}/settle/`,
    body: opts.expectedDue ? { ...body, expected_due: opts.expectedDue } : body,
    offlineBody: body,
    kind: "billing.settle",
    clientUuid: opts.clientUuid,
  });
}

/**
 * `POST /orders/<order_id>/quick-edit/` — Edit items on a printed (open) bill (quick-bill.md
 * § Edit items on a printed bill): new rows and rows taken off in one transaction. The kitchen
 * gets an ADD-ON / CANCEL KOT, the bill is recalculated and (`printPreBill`) an updated pre-bill
 * prints. Online only: a network failure is thrown, not queued. `headers` carries
 * `X-Manager-Approval` when something comes off.
 */
export async function postQuickEdit(opts: {
  orderId: string;
  add: QuickSaleBody["lines"];
  remove: RemoveRow[];
  reason: string;
  printPreBill: boolean;
  clientUuid: string;
  headers?: Record<string, string>;
}): Promise<{ order: Order; invoice: Invoice; preBillJobId: string | null }> {
  const { data, meta } = await apiWithMeta<{ order: Order; invoice: Invoice }>(
    `/orders/${opts.orderId}/quick-edit/`,
    {
      method: "POST",
      body: {
        add: opts.add,
        remove: opts.remove,
        ...(opts.remove.length ? { reason: opts.reason } : {}),
        print_pre_bill: opts.printPreBill,
      },
      headers: { ...(opts.headers ?? {}), [IDEMPOTENCY_HEADER]: opts.clientUuid },
    },
  );
  return { ...data, preBillJobId: preBillJobId(meta) };
}

/**
 * `POST /billing/invoices/<id>/print/` — send the bill to the shop's bill printer (print app):
 * an open bill as a pre-bill, a closed one as its ORIGINAL. 409 `no_bill_printer` (no print app
 * prints bills: use the receipt page) or `already_printed` (use Reprint on the receipt page).
 * Printers switched off (403 `feature_disabled`, plan-modules.md) answers as `no_bill_printer`,
 * so every caller falls back to the browser receipt.
 */
export async function printOnBillPrinter(
  invoiceId: string,
): Promise<{ kind: "pre_bill" | "original"; print_job_id: string }> {
  try {
    return await api(`/billing/invoices/${invoiceId}/print/`, { method: "POST", body: {} });
  } catch (err) {
    if (err instanceof ApiError && featureDisabledModule(err) === "hardware.print") {
      throw new ApiError(409, "no_bill_printer", err.message, err.requestId, err.details);
    }
    throw err;
  }
}

export function listUnpaidBills(): Promise<UnpaidBill[]> {
  return api<UnpaidBill[]>("/billing/invoices/unpaid/");
}
