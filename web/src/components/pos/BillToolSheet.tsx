"use client";

import "@/styles/manager-pin.css";

import { useId, useRef, type ReactNode } from "react";

import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/**
 * Split pay / Discount on the table bill (quick-bill.md § Table bill panel) as a sheet over the
 * screen, like Quick bill's, so the slip and the pay buttons keep their room. Esc, the backdrop
 * or **Done** closes it; what was applied stays on the open bill.
 */
export function BillToolSheet({
  title,
  summary,
  children,
  busy = false,
  onClose,
}: {
  title: string;
  /** One line under the title, e.g. "Due ₹53.00 · paid ₹20.00". */
  summary?: string;
  children: ReactNode;
  busy?: boolean;
  onClose: () => void;
}) {
  const titleId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const doneRef = useRef<HTMLButtonElement>(null);
  useDialog(sheetRef, onClose, { initialFocus: doneRef, canClose: !busy });
  const backdrop = useBackdropDismiss(onClose, !busy);

  return (
    <div className="mpin-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="mpin-card is-sheet tb-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <h2 id={titleId} className="mpin-title">
          {title}
        </h2>
        {summary ? <p className="mpin-desc tb-sheet__summary">{summary}</p> : null}
        <div className="mpin-body tb-sheet__body">{children}</div>
        <div className="mpin-actions">
          <button ref={doneRef} type="button" className="mpin-btn is-primary" onClick={onClose} disabled={busy}>
            Done
          </button>
        </div>
      </div>
    </div>
  );
}
