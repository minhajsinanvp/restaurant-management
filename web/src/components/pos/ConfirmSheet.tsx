"use client";

import "@/styles/manager-pin.css";

import { useId, useRef, type ReactNode } from "react";

import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/**
 * In-app confirm (replaces window.confirm on POS, KDS, Admin and Superadmin).
 * Self-contained look (styles/manager-pin.css) so it reads the same on the dark POS shell
 * and the light Admin shell; a bottom sheet on phones.
 *
 * Keyboard: Esc cancels, Enter confirms, Tab stays inside, focus returns to the opener.
 * Destructive confirms (`danger`) start focus on Cancel so a stray Enter is safe.
 */
export function ConfirmSheet({
  title,
  children,
  confirmLabel,
  cancelLabel = "Cancel",
  danger = false,
  busy = false,
  onConfirm,
  onCancel,
}: {
  title: string;
  children?: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const titleId = useId();
  const descId = useId();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const sheetRef = useRef<HTMLDivElement>(null);
  useDialog(sheetRef, onCancel, {
    initialFocus: danger ? cancelRef : confirmRef,
    canClose: !busy,
  });
  const backdrop = useBackdropDismiss(onCancel, !busy);

  return (
    <div className="mpin-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="mpin-card is-sheet"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={children ? descId : undefined}
        tabIndex={-1}
      >
        <h2 id={titleId} className="mpin-title">
          {title}
        </h2>
        {children ? (
          <div id={descId} className="mpin-desc mpin-body">
            {children}
          </div>
        ) : null}
        <div className="mpin-actions">
          <button
            ref={cancelRef}
            type="button"
            className="mpin-btn is-ghost"
            onClick={onCancel}
            disabled={busy}
          >
            {cancelLabel}
          </button>
          <button
            ref={confirmRef}
            type="button"
            className={`mpin-btn is-primary${danger ? " is-danger" : ""}`}
            onClick={onConfirm}
            disabled={busy}
            data-dialog-primary
          >
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
