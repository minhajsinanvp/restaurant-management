"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";

import { AdminAction } from "./AdminAction";

type AdminDrawerProps = {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** Wider panel for multi-field forms (suppliers, menu item). */
  wide?: boolean;
};

export function AdminDrawer({ open, title, onClose, children, wide = false }: AdminDrawerProps) {
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;

    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);

    const root = panelRef.current;
    const focusable = root?.querySelector<HTMLElement>(
      "input:not([type='hidden']):not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled])",
    );
    focusable?.focus();

    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="admin-drawer-root" role="presentation">
      <button
        type="button"
        className="admin-drawer-backdrop"
        aria-label="Close"
        onClick={onClose}
      />
      <div
        ref={panelRef}
        className={`admin-drawer-panel${wide ? " admin-drawer-panel--wide" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <header className="admin-drawer-head">
          <h2 id={titleId}>{title}</h2>
          <AdminAction
            type="button"
            className="btn btn-ghost"
            icon="close"
            label="Close"
            onClick={onClose}
          />
        </header>
        <div className="admin-drawer-body">{children}</div>
      </div>
    </div>
  );
}
