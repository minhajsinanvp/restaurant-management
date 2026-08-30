"use client";

import { FormEvent, ReactNode, useEffect } from "react";

type OffcanvasProps = {
  open: boolean;
  title: string;
  onClose: () => void;
  onSubmit: (e: FormEvent<HTMLFormElement>) => void;
  children: ReactNode;
  submitLabel?: string;
  submitDisabled?: boolean;
  footer?: ReactNode;
  wide?: boolean;
};

export function Offcanvas({
  open,
  title,
  onClose,
  onSubmit,
  children,
  submitLabel = "Save",
  submitDisabled = false,
  footer,
  wide = false,
}: OffcanvasProps) {
  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    document.body.classList.add("admin-drawer-open");
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.classList.remove("admin-drawer-open");
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  return (
    <div className={`drawer-root${open ? " open" : ""}`} aria-hidden={!open}>
      <button type="button" className="drawer-backdrop" aria-label="Close panel" onClick={onClose} tabIndex={open ? 0 : -1} />
      <aside className={`drawer${wide ? " drawer-wide" : ""}`} role="dialog" aria-modal="true" aria-labelledby="offcanvas-title">
        <form className="drawer-form" onSubmit={onSubmit}>
          <div className="drawer-head">
            <h2 id="offcanvas-title">{title}</h2>
            <button type="button" className="icon-btn drawer-close" onClick={onClose} aria-label="Close">
              <span className="material-symbols-outlined">close</span>
            </button>
          </div>
          <div className="drawer-body">{children}</div>
          <div className="drawer-foot">
            {footer ?? (
              <>
                <button type="button" className="btn btn-ghost" onClick={onClose}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={submitDisabled}>
                  {submitLabel}
                </button>
              </>
            )}
          </div>
        </form>
      </aside>
    </div>
  );
}
