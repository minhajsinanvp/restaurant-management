"use client";

import "@/styles/manager-pin.css";

import { useCallback, useEffect, useId, useRef, useState } from "react";

import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { trapTab } from "@/lib/useDialog";

/**
 * Manager PIN keypad (touch-first, keyboard-friendly). Shared by POS and Admin.
 *
 * Usually you don't render this yourself — call `withManagerApproval()` from
 * `lib/managerApproval.ts`, which mounts it on demand. Render it directly only when
 * you need a custom flow; pass `requestApproval` that exchanges the PIN for a token.
 */

export type ManagerApprovalResult = {
  approval_token: string;
  action: string;
  approver: { id: string; name: string };
  expires_in: number;
  /** Echo of the binding the token carries (manager-approval.md). */
  object_type?: string;
  object_id?: string;
  amount?: string | null;
  amount_unit?: "money" | "percent" | null;
};

const ACTION_LABELS: Record<string, string> = {
  void_line: "Void item",
  cancel_order: "Cancel order",
  discount: "Bill discount",
  service_charge_remove: "Remove service charge",
  discard_invoice: "Discard bill",
  refund: "Refund",
  reprint: "Reprint bill",
  no_charge: "No charge",
  price_override: "Price override",
  cash_variance: "Accept cash variance",
  open_drawer: "Open cash drawer",
  remove_bill_items: "Remove items from a bill",
};

export function approvalActionLabel(action: string): string {
  return ACTION_LABELS[action] || action.replace(/_/g, " ");
}

const MIN_LEN = 4;
const MAX_LEN = 6;
const SUCCESS_HOLD_MS = 700;

export function ManagerPinDialog({
  action,
  title,
  description,
  requestApproval,
  onApproved,
  onCancel,
}: {
  action: string;
  title?: string;
  description?: string;
  /** Exchange the PIN for an approval. Throw (Error.message shown) on a wrong PIN. */
  requestApproval: (pin: string) => Promise<ManagerApprovalResult>;
  onApproved: (result: ManagerApprovalResult) => void;
  onCancel: () => void;
}) {
  const titleId = useId();
  const descId = useId();
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [approver, setApprover] = useState<string | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const doneRef = useRef(false);

  const submit = useCallback(async () => {
    if (busy || approver || pin.length < MIN_LEN) return;
    setBusy(true);
    setError(null);
    try {
      const res = await requestApproval(pin);
      setApprover(res.approver?.name || "Manager");
      window.setTimeout(() => {
        if (doneRef.current) return;
        doneRef.current = true;
        onApproved(res);
      }, SUCCESS_HOLD_MS);
    } catch (e) {
      setPin("");
      const msg = e instanceof Error ? e.message : "Could not verify PIN";
      setError(/invalid_pin|incorrect manager pin/i.test(msg) ? "Wrong PIN. Try again." : msg);
    } finally {
      setBusy(false);
    }
  }, [busy, approver, pin, requestApproval, onApproved]);

  const press = useCallback(
    (digit: string) => {
      if (busy || approver) return;
      setError(null);
      setPin((p) => (p.length >= MAX_LEN ? p : p + digit));
    },
    [busy, approver],
  );

  const backspace = useCallback(() => {
    if (busy || approver) return;
    setPin((p) => p.slice(0, -1));
  }, [busy, approver]);

  const cancel = useCallback(() => {
    if (doneRef.current) return;
    doneRef.current = true;
    onCancel();
  }, [onCancel]);

  useEffect(() => {
    // Focus the card, not a digit key: Enter must submit, never "press 1" again.
    cardRef.current?.focus();
  }, []);

  useEffect(() => {
    // Capture phase + stopPropagation: this pad sits on top of other sheets (reason,
    // refund…), which must not also react to its Escape / Enter / Tab.
    function onKey(e: KeyboardEvent) {
      const card = cardRef.current;
      if (!card) return;
      let handled = true;
      if (e.key === "Escape") {
        e.preventDefault();
        cancel();
      } else if (/^\d$/.test(e.key)) {
        e.preventDefault();
        press(e.key);
      } else if (e.key === "Backspace") {
        e.preventDefault();
        backspace();
      } else if (e.key === "Enter") {
        const target = e.target as HTMLElement | null;
        // Enter on Cancel/Clear/Delete keeps its meaning; anywhere else it approves.
        if (target?.closest("[data-mpin-keep-enter]")) {
          handled = false;
        } else {
          e.preventDefault();
          void submit();
        }
      } else if (e.key === "Tab") {
        trapTab(e, card);
      } else {
        handled = false;
      }
      if (handled) e.stopPropagation();
    }
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [cancel, press, backspace, submit]);

  const backdrop = useBackdropDismiss(cancel, !approver);
  const heading = title || `Manager approval: ${approvalActionLabel(action)}`;
  const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9"];

  return (
    <div className="mpin-backdrop" role="presentation" {...backdrop}>
      <div
        ref={cardRef}
        className="mpin-card"
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
      >
        <h2 id={titleId} className="mpin-title">
          {heading}
        </h2>
        <p id={descId} className="mpin-desc">
          {description || "Ask an owner or manager to enter their PIN."}
        </p>

        <div className="mpin-dots" aria-hidden="true">
          {Array.from({ length: Math.max(MIN_LEN, pin.length) }).map((_, i) => (
            <span key={i} className={`mpin-dot${i < pin.length ? " is-filled" : ""}`} />
          ))}
        </div>
        <span className="mpin-sr" aria-live="polite">
          {pin.length} {pin.length === 1 ? "digit" : "digits"} entered
        </span>

        <div
          className={`mpin-status${error ? " is-error" : approver ? " is-ok" : ""}`}
          role={error ? "alert" : "status"}
          aria-live="assertive"
        >
          {error ? error : approver ? `Approved by ${approver}` : busy ? "Checking…" : ""}
        </div>

        <div className="mpin-keypad" role="group" aria-label="PIN keypad">
          {keys.map((k) => (
            <button
              key={k}
              type="button"
              className="mpin-key"
              onClick={() => press(k)}
              disabled={busy || !!approver}
            >
              {k}
            </button>
          ))}
          <button
            type="button"
            className="mpin-key is-aux"
            data-mpin-keep-enter
            onClick={() => setPin("")}
            disabled={busy || !!approver || pin.length === 0}
          >
            Clear
          </button>
          <button
            type="button"
            className="mpin-key"
            onClick={() => press("0")}
            disabled={busy || !!approver}
          >
            0
          </button>
          <button
            type="button"
            className="mpin-key is-aux"
            data-mpin-keep-enter
            onClick={backspace}
            disabled={busy || !!approver || pin.length === 0}
            aria-label="Delete last digit"
          >
            ⌫
          </button>
        </div>

        <div className="mpin-actions">
          <button
            type="button"
            className="mpin-btn is-ghost"
            data-mpin-keep-enter
            onClick={cancel}
            disabled={!!approver}
          >
            Cancel
          </button>
          <button
            type="button"
            className="mpin-btn is-primary"
            onClick={() => void submit()}
            disabled={busy || !!approver || pin.length < MIN_LEN}
          >
            {busy ? "Checking…" : "Approve"}
          </button>
        </div>
      </div>
    </div>
  );
}
