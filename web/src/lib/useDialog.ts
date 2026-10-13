"use client";

import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function focusables(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) => el.getClientRects().length > 0,
  );
}

/**
 * Keep Tab / Shift+Tab inside `root`. Returns true when it moved focus (caller should
 * stop the event). Shared by `useDialog` and the manager PIN pad.
 */
export function trapTab(e: KeyboardEvent, root: HTMLElement): boolean {
  if (e.key !== "Tab") return false;
  const items = focusables(root);
  if (items.length === 0) {
    e.preventDefault();
    root.focus();
    return true;
  }
  const first = items[0];
  const last = items[items.length - 1];
  const active = document.activeElement as HTMLElement | null;
  const inside = !!active && root.contains(active);
  if (!inside || (e.shiftKey && active === first) || (!e.shiftKey && active === last)) {
    e.preventDefault();
    (e.shiftKey ? last : first).focus();
    return true;
  }
  return false;
}

/**
 * Modal behaviour for in-app sheets/dialogs: initial focus, Tab trap, Escape closes,
 * focus goes back to the opener on unmount. `onClose` may be an inline arrow — it is
 * read through a ref, so parent re-renders never steal focus mid-typing.
 *
 * A dialog opened on top (the manager PIN pad) handles keys in the capture phase and
 * stops them, so the sheet underneath never sees its Escape.
 */
export function useDialog(
  rootRef: RefObject<HTMLElement | null>,
  onClose: () => void,
  opts: { initialFocus?: RefObject<HTMLElement | null>; canClose?: boolean } = {},
) {
  const closeRef = useRef(onClose);
  const canCloseRef = useRef(opts.canClose ?? true);
  const initialRef = useRef(opts.initialFocus);

  useEffect(() => {
    closeRef.current = onClose;
    canCloseRef.current = opts.canClose ?? true;
  });

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const root = rootRef.current;
    const target = initialRef.current?.current ?? (root ? focusables(root)[0] : null) ?? root;
    target?.focus();

    function onKey(e: KeyboardEvent) {
      const el = rootRef.current;
      if (!el || e.defaultPrevented) return;
      if (e.key === "Escape") {
        if (!canCloseRef.current) return;
        e.preventDefault();
        closeRef.current();
        return;
      }
      trapTab(e, el);
    }
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (opener && opener.isConnected) opener.focus();
    };
  }, [rootRef]);
}
