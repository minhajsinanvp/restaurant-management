"use client";

import { useEffect, useId, useRef } from "react";

import type { MenuItem } from "@/lib/pos/types";
import { useBackdropDismiss } from "@/lib/ui/useBackdropDismiss";
import { useDialog } from "@/lib/useDialog";

/** Quantity key for a plain / one-size item (multi-size items key by variant id). */
export const SINGLE_QTY_KEY = "_";

/**
 * Add-item sheet: qty stepper (+ quick 1–6 chips) for plain items, or a stepper per size.
 * Keyboard: Enter adds, Esc cancels, 1–9 set the quantity and +/− change it (plain items).
 */
export function AddItemSheet({
  item,
  qtys,
  busy,
  money,
  onSetQty,
  onConfirm,
  onCancel,
}: {
  item: MenuItem;
  qtys: Record<string, number>;
  busy: boolean;
  money: (v: string | number | null | undefined) => string;
  onSetQty: (key: string, qty: number) => void;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const titleId = useId();
  const sheetRef = useRef<HTMLDivElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const firstPlusRef = useRef<HTMLButtonElement>(null);
  const multi = item.variants.length > 1;
  useDialog(sheetRef, onCancel, { initialFocus: multi ? firstPlusRef : addRef, canClose: !busy });
  const backdrop = useBackdropDismiss(onCancel, !busy);

  const single = qtys[SINGLE_QTY_KEY] ?? 1;
  const total = multi
    ? item.variants.reduce((sum, v) => sum + (qtys[v.id] ?? 0), 0)
    : qtys[SINGLE_QTY_KEY] ?? 0;

  // Number keys for fast counter entry (plain items only; no text fields in this sheet).
  const keyState = useRef({ multi, single, busy, onSetQty });
  useEffect(() => {
    keyState.current = { multi, single, busy, onSetQty };
  });
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const st = keyState.current;
      if (st.multi || st.busy || e.defaultPrevented) return;
      if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
      const root = sheetRef.current;
      const target = e.target as Node | null;
      if (root && target && target !== document.body && !root.contains(target)) return;
      if (/^[1-9]$/.test(e.key)) {
        e.preventDefault();
        st.onSetQty(SINGLE_QTY_KEY, Number(e.key));
      } else if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        st.onSetQty(SINGLE_QTY_KEY, Math.min(99, st.single + 1));
      } else if (e.key === "-" || e.key === "_") {
        e.preventDefault();
        st.onSetQty(SINGLE_QTY_KEY, Math.max(1, st.single - 1));
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="variant-sheet-backdrop" role="presentation" {...backdrop}>
      <div
        ref={sheetRef}
        className="variant-sheet panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <h2 id={titleId} style={{ marginTop: 0 }}>
          {item.name}
        </h2>
        <p className="muted" style={{ marginTop: "-0.35rem" }}>
          {multi ? "Set qty per size (Half and Full are separate)" : "Set quantity, then add"}
        </p>
        {multi ? (
          <div className="variant-choices">
            {item.variants.map((v, idx) => {
              const qty = qtys[v.id] ?? 0;
              return (
                <div key={v.id} className="variant-qty-row">
                  <div className="variant-qty-meta">
                    <span>{v.name}</span>
                    <strong>{money(v.price)}</strong>
                  </div>
                  <div className="qty-row qty-row--inline" role="group" aria-label={`${v.name} quantity`}>
                    <button
                      type="button"
                      className="qty-step"
                      disabled={busy || qty <= 0}
                      aria-label={`Decrease ${v.name} quantity`}
                      onClick={() => onSetQty(v.id, qty - 1)}
                    >
                      −
                    </button>
                    <span className="qty-value" aria-live="polite">
                      {qty}
                    </span>
                    <button
                      ref={idx === 0 ? firstPlusRef : undefined}
                      type="button"
                      className="qty-step"
                      disabled={busy || qty >= 99}
                      aria-label={`Increase ${v.name} quantity`}
                      onClick={() => onSetQty(v.id, qty + 1)}
                    >
                      +
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <>
            <p className="muted" style={{ marginTop: "0.65rem" }}>
              {item.variants.length === 1
                ? `${item.variants[0].name} · ${money(item.variants[0].price)}`
                : money(item.base_price)}
            </p>
            <div className="qty-row" role="group" aria-label="Quantity">
              <button
                type="button"
                className="qty-step"
                disabled={busy || single <= 1}
                aria-label="Decrease quantity"
                onClick={() => onSetQty(SINGLE_QTY_KEY, Math.max(1, single - 1))}
              >
                −
              </button>
              <span className="qty-value" aria-live="polite">
                {single}
              </span>
              <button
                type="button"
                className="qty-step"
                disabled={busy || single >= 99}
                aria-label="Increase quantity"
                onClick={() => onSetQty(SINGLE_QTY_KEY, Math.min(99, single + 1))}
              >
                +
              </button>
            </div>
            <div className="qty-chips" role="group" aria-label="Quick quantity">
              {[1, 2, 3, 4, 5, 6].map((n) => (
                <button
                  key={n}
                  type="button"
                  className={`qty-chip${single === n ? " is-active" : ""}`}
                  aria-pressed={single === n}
                  disabled={busy}
                  onClick={() => onSetQty(SINGLE_QTY_KEY, n)}
                >
                  {n}
                </button>
              ))}
            </div>
          </>
        )}
        <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.85rem" }}>
          <button type="button" className="btn btn-ghost" style={{ flex: 1 }} disabled={busy} onClick={onCancel}>
            Cancel
          </button>
          <button
            ref={addRef}
            type="button"
            className="btn btn-primary"
            style={{ flex: 1 }}
            disabled={busy || total < 1}
            onClick={onConfirm}
            data-dialog-primary
          >
            Add{total > 0 ? ` ${total}×` : ""}
            <span className="kbd-hint" aria-hidden="true">
              Enter
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
