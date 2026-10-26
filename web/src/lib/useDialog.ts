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

/** Mark the sheet's main action with this attribute; Enter in the sheet clicks it. */
export const DIALOG_PRIMARY_ATTR = "data-dialog-primary";

/**
 * Should Enter (pressed on `target`) trigger the sheet's primary action? Not when the
 * target already gives Enter a meaning: buttons/links (activate themselves), textareas
 * (new line), selects, summaries, or an input inside a <form> (native submit).
 */
export function enterTriggersPrimary(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return true;
  if (target.closest("[data-dialog-keep-enter]")) return false;
  if (target.isContentEditable) return false;
  const tag = target.tagName;
  if (tag === "TEXTAREA" || tag === "BUTTON" || tag === "A" || tag === "SELECT" || tag === "SUMMARY") {
    return false;
  }
  if (tag === "INPUT") {
    const type = (target as HTMLInputElement).type;
    if (["button", "submit", "reset", "checkbox", "radio", "file"].includes(type)) return false;
    if ((target as HTMLInputElement).form) return false;
  }
  return true;
}

/** Open dialogs, oldest first. Only the top one reacts to Escape / Enter / Tab. */
const dialogStack: symbol[] = [];

/**
 * True while a sheet / dialog using {@link useDialog} is open. A drawer underneath (e.g. a
 * confirm opened from an AdminDrawer) leaves Escape to it.
 */
export function hasOpenDialog(): boolean {
  return dialogStack.length > 0;
}

/**
 * Modal behaviour for in-app sheets/dialogs: initial focus, Tab trap, Escape closes,
 * Enter clicks the `[data-dialog-primary]` button, focus goes back to the opener on
 * unmount. `onClose` may be an inline arrow — it is read through a ref, so parent
 * re-renders never steal focus mid-typing.
 *
 * Stacked sheets: only the top-most one handles keys. A dialog opened on top in the
 * capture phase (the manager PIN pad) stops its keys, so the sheet underneath never sees
 * its Escape / Enter.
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
    const id = Symbol("dialog");
    dialogStack.push(id);
    const opener = document.activeElement as HTMLElement | null;
    const root = rootRef.current;
    const target = initialRef.current?.current ?? (root ? focusables(root)[0] : null) ?? root;
    target?.focus();

    function onKey(e: KeyboardEvent) {
      const el = rootRef.current;
      if (!el || e.defaultPrevented) return;
      if (dialogStack[dialogStack.length - 1] !== id) return;
      if (e.key === "Escape") {
        if (!canCloseRef.current) return;
        e.preventDefault();
        closeRef.current();
        return;
      }
      if (e.key === "Enter") {
        if (e.repeat || e.isComposing || e.shiftKey || e.altKey || e.ctrlKey || e.metaKey) return;
        if (!enterTriggersPrimary(e.target)) return;
        const primary = el.querySelector<HTMLButtonElement>(`[${DIALOG_PRIMARY_ATTR}]`);
        if (!primary || primary.disabled) return;
        e.preventDefault();
        primary.click();
        return;
      }
      trapTab(e, el);
    }
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      const at = dialogStack.lastIndexOf(id);
      if (at >= 0) dialogStack.splice(at, 1);
      if (opener && opener.isConnected) opener.focus();
    };
  }, [rootRef]);
}

/** True while any in-app modal sheet is open (global shortcuts stand down). */
export function anyDialogOpen(): boolean {
  if (dialogStack.length > 0) return true;
  return typeof document !== "undefined" && !!document.querySelector('[aria-modal="true"]');
}
