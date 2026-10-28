"use client";

import { useEffect, useId, useRef, useState } from "react";

/**
 * Pieces shared by the two bill panels — Quick bill (`/pos/counter`) and the table bill
 * (`/pos/ticket/<id>`), quick-bill.md § Table bill panel — so they look and behave the same.
 */

/**
 * **More ▾** under the tiles (quick-bill.md § Discount and split pay): rare actions one tap
 * deeper. Opens upwards; Esc or a tap outside closes it.
 */
export function MoreMenu({
  disabled,
  items,
}: {
  disabled: boolean;
  items: { label: string; hint: string; disabled?: boolean; onSelect: () => void }[];
}) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const listId = useId();

  useEffect(() => {
    if (!open) return;
    function onDown(e: globalThis.PointerEvent) {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false);
    }
    // Document listeners run before the page's window shortcuts, so Esc closes only the menu.
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
      }
    }
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  return (
    <div className="qr-more" ref={wrapRef}>
      <button
        type="button"
        className={`btn btn-ghost qr-more__btn${open ? " is-active" : ""}`}
        aria-expanded={open}
        aria-controls={listId}
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
      >
        More <span aria-hidden="true">▾</span>
      </button>
      {open ? (
        <div className="qr-more__pop" id={listId} role="region" aria-label="More actions">
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              className="qr-more__item"
              disabled={item.disabled}
              onClick={() => {
                setOpen(false);
                item.onSelect();
              }}
            >
              <strong>{item.label}</strong>
              <small>{item.hint}</small>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** Line icons for the Print / Cash / UPI tiles (decorative). */
export function TileIcon({ name }: { name: "print" | "cash" | "upi" }) {
  return (
    <svg className="qr-tile__icon" viewBox="0 0 24 24" aria-hidden="true">
      {name === "print" ? (
        <path d="M6 9V3h12v6M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2M6 14h12v7H6z" />
      ) : name === "cash" ? (
        <>
          <rect x="2" y="6" width="20" height="12" rx="2" />
          <circle cx="12" cy="12" r="3" />
          <path d="M6 10v4M18 10v4" />
        </>
      ) : (
        <>
          <rect x="3" y="3" width="7" height="7" rx="1" />
          <rect x="14" y="3" width="7" height="7" rx="1" />
          <rect x="3" y="14" width="7" height="7" rx="1" />
          <path d="M14 14h3v3h-3zM21 14v.01M14 21h.01M17 21h4v-4" />
        </>
      )}
    </svg>
  );
}
