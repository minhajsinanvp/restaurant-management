"use client";

import { ReactNode, useEffect } from "react";

type Props = {
  open: boolean;
  title: string;
  message?: string;
  onClose: () => void;
  primaryLabel?: string;
  onPrimary?: () => void;
  secondaryLabel?: string;
  onSecondary?: () => void;
  tone?: "default" | "danger";
  /** Green check styling for successful saves / posts. */
  variant?: "default" | "success";
  children?: ReactNode;
};

/** Designed dialog — use instead of window.alert / window.confirm. */
export function AppDialog({
  open,
  title,
  message,
  onClose,
  primaryLabel = "OK",
  onPrimary,
  secondaryLabel,
  onSecondary,
  tone = "default",
  variant = "default",
  children,
}: Props) {
  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="app-dialog-root" role="presentation" onMouseDown={onClose}>
      <div
        className={`app-dialog-card${variant === "success" ? " is-success" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="app-dialog-title"
        onMouseDown={(e) => e.stopPropagation()}
      >
        {variant === "success" ? (
          <div className="app-dialog-success-icon" aria-hidden>
            <span className="material-symbols-outlined">check</span>
          </div>
        ) : null}
        <h2 id="app-dialog-title" className="app-dialog-title">
          {title}
        </h2>
        {message ? <p className="app-dialog-msg">{message}</p> : null}
        {children}
        <div className="app-dialog-actions">
          {secondaryLabel ? (
            <button type="button" className="btn btn-ghost" onClick={onSecondary ?? onClose}>
              {secondaryLabel}
            </button>
          ) : null}
          <button
            type="button"
            className={`btn ${tone === "danger" ? "btn-danger" : "btn-primary"}`}
            onClick={onPrimary ?? onClose}
          >
            {primaryLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
