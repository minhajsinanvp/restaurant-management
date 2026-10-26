"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";

import { hasOpenDialog } from "@/lib/useDialog";

import { AdminAction } from "./AdminAction";

type AdminDrawerProps = {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** Wider panel for multi-field forms (suppliers, menu item). */
  wide?: boolean;
  /** Extra class on the panel (a page's own width, e.g. Superadmin → Biometric). */
  panelClassName?: string;
};

export function AdminDrawer({
  open,
  title,
  onClose,
  children,
  wide = false,
  panelClassName,
}: AdminDrawerProps) {
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;

    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const onKey = (e: KeyboardEvent) => {
      // A confirm sheet opened from inside the drawer owns Escape while it is up.
      if (e.key === "Escape" && !hasOpenDialog()) onCloseRef.current();
    };
    window.addEventListener("keydown", onKey);

    const root = panelRef.current;
    // Prefer a form field; header Close is first in DOM and must not steal typing focus.
    const focusable =
      root?.querySelector<HTMLElement>(
        "input:not([type='hidden']):not([disabled]), select:not([disabled]), textarea:not([disabled])",
      ) ?? root?.querySelector<HTMLElement>("button:not([disabled])");
    focusable?.focus();

    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener("keydown", onKey);
    };
    // Only when the drawer opens — not on every parent re-render / onClose identity change.
  }, [open]);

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
        className={`admin-drawer-panel${wide ? " admin-drawer-panel--wide" : ""}${panelClassName ? ` ${panelClassName}` : ""}`}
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
