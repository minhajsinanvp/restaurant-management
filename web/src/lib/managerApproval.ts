/**
 * Manager approval (PIN) for sensitive actions — contract: docs/v2/types/manager-approval.md.
 *
 * USAGE (POS or Admin):
 *
 *   import { withManagerApproval, isApprovalCancelled } from "@/lib/managerApproval";
 *
 *   try {
 *     const order = await withManagerApproval(
 *       "void_line",
 *       (headers) =>
 *         api<Order>(`/orders/lines/${id}/void/`, { method: "POST", body: { reason }, headers }),
 *       { objectType: "OrderLine", objectId: id, description: "Void 2 × Masala Dosa" },
 *     );
 *   } catch (e) {
 *     if (isApprovalCancelled(e)) return;   // user closed the PIN pad — not an error
 *     setError(e instanceof Error ? e.message : "Failed");
 *   }
 *
 * How it works:
 *   1. `call({})` runs the request as-is. Owners/managers are auto-approved server-side,
 *      so for them it simply succeeds.
 *   2. If the server answers 403 `manager_approval_required`, the PIN keypad opens.
 *      The manager types their PIN → `POST /auth/manager-approval/ { pin, action,
 *      object_type?, object_id?, amount?, amount_unit? }`.
 *   3. `call({ "X-Manager-Approval": token })` is retried ONCE. Tokens are single-use,
 *      expire in 120 s and are bound to shop + requesting user + action (+ the target
 *      object and approved ceiling you pass in `opts`).
 *
 * Binding is REQUIRED server-side for refund, reprint, discard_invoice, discount,
 * no_charge, void_line and cancel_order: pass `objectId` (the invoice / order / line id) —
 * and `amount` for refund (money) and discount (`amountUnit: "percent"` for % discounts).
 * Item discount / NC (line-discounts.md): `lib/pos/lineDiscounts.ts#lineDiscountApproval`.
 * A token for bill A is rejected on bill B; a ₹50 refund token is rejected for ₹5000.
 *
 * Pass every header you get to your api client's `headers` option (both `lib/pos/api.ts`
 * and `lib/admin/api.ts` accept it). The client used for the PIN exchange is chosen from
 * the URL (`/admin*` → admin, otherwise POS); override with `opts.client`.
 *
 * Action keys: void_line · cancel_order · discount · service_charge_remove ·
 * discard_invoice · refund · reprint · no_charge · price_override · cash_variance ·
 * remove_bill_items (bound to the invoice + removed item value, lib/pos/removeItems.ts).
 *
 * The 403 names the action the server needs (`error.details.action`); when it differs from the
 * one asked (a lower service charge in a pricing save), the keypad asks for that one, bound to
 * the same object (`approvalForRetry`).
 *
 * A shop can turn the PIN off, for every action or some (manager-approval.md § Shop setting):
 * the server then approves the call itself and the keypad never opens.
 */
"use client";

import { createElement } from "react";
import { createRoot } from "react-dom/client";

import {
  ManagerPinDialog,
  type ManagerApprovalResult,
} from "@/components/pos/ManagerPinDialog";
import { api as adminApi } from "./admin/api";
import { ApiError, isManagerApprovalRequired } from "./apiCore";
import { approvalForRetry, approvalRequestBody } from "./approvalBinding";
import { api as posApi } from "./pos/api";

export type ApprovalAction =
  | "void_line"
  | "cancel_order"
  | "discount"
  | "service_charge_remove"
  | "discard_invoice"
  | "refund"
  | "reprint"
  | "no_charge"
  | "price_override"
  | "cash_variance"
  | "open_drawer"
  | "remove_bill_items";

export type ApprovalHeaders = Record<string, string>;

export type ManagerApprovalOptions = {
  /** Which API client/session exchanges the PIN. Default: from `window.location`. */
  client?: "pos" | "admin";
  /** Dialog heading (default "Manager approval: <action>"). */
  title?: string;
  /** Short line under the heading, e.g. "Void 2 × Masala Dosa". */
  description?: string;
  /** Target the token is bound to, e.g. "Invoice" / "Order" / "OrderLine". */
  objectType?: string;
  /** Id of that target (required by the server for bound actions). */
  objectId?: string;
  /** Max amount approved (refund total, discount value, |cash variance|). */
  amount?: string | number;
  /** Unit of `amount`: "money" (default) or "percent" (percent discounts). */
  amountUnit?: "money" | "percent";
};

export type ApprovalBinding = Pick<
  ManagerApprovalOptions,
  "objectType" | "objectId" | "amount" | "amountUnit"
>;

export { approvalRequestBody };

export const APPROVAL_HEADER = "X-Manager-Approval";
export const APPROVAL_CANCELLED = "manager_approval_cancelled";

export type { ManagerApprovalResult };

/** True when the user dismissed the PIN pad (callers usually ignore it silently). */
export function isApprovalCancelled(err: unknown): boolean {
  return err instanceof ApiError && err.code === APPROVAL_CANCELLED;
}

function pickClient(opts?: ManagerApprovalOptions): "pos" | "admin" {
  if (opts?.client) return opts.client;
  if (typeof window !== "undefined" && window.location.pathname.startsWith("/admin")) {
    return "admin";
  }
  return "pos";
}

/** Exchange a manager PIN for a single-use approval token. */
export function requestManagerApproval(
  action: ApprovalAction | string,
  pin: string,
  client: "pos" | "admin" = pickClient(),
  binding?: ApprovalBinding,
): Promise<ManagerApprovalResult> {
  const fn = client === "admin" ? adminApi : posApi;
  return fn<ManagerApprovalResult>("/auth/manager-approval/", {
    method: "POST",
    body: approvalRequestBody(action, pin, binding),
  });
}

let openDialog: Promise<ManagerApprovalResult> | null = null;

/**
 * Open the PIN keypad and resolve with the approval (token + approver), or reject with
 * code `manager_approval_cancelled`. Only one keypad is shown at a time.
 */
export function promptManagerApproval(
  action: ApprovalAction | string,
  opts?: ManagerApprovalOptions,
): Promise<ManagerApprovalResult> {
  if (typeof document === "undefined") {
    return Promise.reject(new ApiError(0, APPROVAL_CANCELLED, "Manager approval unavailable."));
  }
  if (openDialog) return openDialog;
  const client = pickClient(opts);
  const previousFocus = document.activeElement as HTMLElement | null;
  const host = document.createElement("div");
  host.setAttribute("data-manager-pin-host", "");
  document.body.appendChild(host);
  const root = createRoot(host);

  openDialog = new Promise<ManagerApprovalResult>((resolve, reject) => {
    const cleanup = () => {
      // Unmount after the current event finishes to avoid React warnings.
      window.setTimeout(() => {
        root.unmount();
        host.remove();
        previousFocus?.focus?.();
      }, 0);
      openDialog = null;
    };
    root.render(
      createElement(ManagerPinDialog, {
        action,
        title: opts?.title,
        description: opts?.description,
        requestApproval: (pin: string) => requestManagerApproval(action, pin, client, opts),
        onApproved: (result: ManagerApprovalResult) => {
          cleanup();
          resolve(result);
        },
        onCancel: () => {
          cleanup();
          reject(new ApiError(0, APPROVAL_CANCELLED, "Manager approval cancelled."));
        },
      }),
    );
  });
  return openDialog;
}

/**
 * Run `call`; if the server needs a manager, ask for the PIN and retry once with the
 * approval header. See the file header for usage.
 */
export async function withManagerApproval<T>(
  action: ApprovalAction,
  call: (headers: ApprovalHeaders) => Promise<T>,
  opts?: ManagerApprovalOptions,
): Promise<T> {
  let details: unknown = null;
  try {
    return await call({});
  } catch (err) {
    if (!isManagerApprovalRequired(err)) throw err;
    details = err instanceof ApiError ? err.details : null;
  }
  // The server may need another approval than the one asked (`error.details.action`).
  const retry = approvalForRetry(action, opts, details);
  const approval = await promptManagerApproval(
    retry.action,
    retry.switched ? { client: opts?.client, ...retry.binding } : opts,
  );
  return call({ [APPROVAL_HEADER]: approval.approval_token });
}
