"use client";

import { useEffect, useRef } from "react";

import { anyDialogOpen } from "@/lib/useDialog";

/** One row of the `?` help overlay (and docs/v2/types/pos.md "Keyboard shortcuts"). */
export type ShortcutHelpRow = { keys: string[]; description: string; where?: string };

/**
 * POS keyboard map for desktop cashiers. F-keys avoid the browser's own (F1 help is
 * taken over, F3/F5/F6/F7/F11/F12 are left alone) and never type characters, so they also
 * work while the cursor is in a field. Plain keys (`/`, `?`) only work outside fields.
 */
export const POS_KEYS = {
  search: "/",
  help: "?",
  helpAlt: "F1",
  sendKot: "F2",
  bill: "F4",
  pay: "F8",
  newTakeaway: "F9",
} as const;

export const POS_SHORTCUT_HELP: ShortcutHelpRow[] = [
  { keys: ["/"], description: "Search menu items", where: "Ticket" },
  { keys: ["Enter"], description: "In search: add the first matching item", where: "Ticket" },
  { keys: ["F2"], description: "Send to kitchen (the new items)", where: "Ticket" },
  { keys: ["F4"], description: "Print bill now, pay later (Bill selected while ticking items)", where: "Ticket" },
  { keys: ["F8"], description: "Cash — bill, pay and close (Close bill when paid in full)", where: "Ticket" },
  { keys: ["F9"], description: "UPI — bill, pay and close", where: "Ticket" },
  { keys: ["F6"], description: "Discount / service charge on this bill", where: "Ticket" },
  { keys: ["F7"], description: "Split pay — part payments in cash, UPI or card", where: "Ticket" },
  { keys: ["F9"], description: "New takeaway", where: "Floor" },
  { keys: ["1–9", "+", "−"], description: "Set / change quantity in the add-item sheet", where: "Sheet" },
  { keys: ["Enter"], description: "Confirm the main action of an open sheet", where: "Sheet" },
  { keys: ["Esc"], description: "Close the open sheet / cancel", where: "Sheet" },
  { keys: ["?", "F1"], description: "Show this list", where: "Anywhere" },
];

/** Quick bill (`/pos/counter`, quick-bill.md): F8 keeps "pay", F9 = UPI, F4 = print bill. */
export const QUICK_KEYS = {
  search: "/",
  help: "?",
  helpAlt: "F1",
  printBill: "F4",
  cash: "F8",
  upi: "F9",
  /** After Print bill: leave it in Unpaid bills and start the next bill (Edit items: cancel). */
  keepUnpaid: "Escape",
  /** Eat here ⇄ Takeaway for the bill being made. */
  takeaway: "F2",
  /** Bill discount sheet (quick-bill.md § Discount and split pay). */
  discount: "F6",
  /** Split pay sheet: cash part + the rest on UPI / card. */
  split: "F7",
} as const;

export const QUICK_SHORTCUT_HELP: ShortcutHelpRow[] = [
  { keys: ["/"], description: "Search menu items", where: "Quick bill" },
  { keys: ["Enter"], description: "In search: add the first match, then type the next item", where: "Quick bill" },
  { keys: ["F8"], description: "Cash — bill, pay and print", where: "Quick bill" },
  { keys: ["F9"], description: "UPI — bill, pay and print", where: "Quick bill" },
  { keys: ["F4"], description: "Print bill now, take payment later", where: "Quick bill" },
  { keys: ["F2"], description: "Eat here ⇄ Takeaway (back to Eat here after each bill)", where: "Quick bill" },
  { keys: ["F6"], description: "Discount on this bill (% or amount, with a reason)", where: "Quick bill" },
  { keys: ["F7"], description: "Split pay — part cash, the rest on UPI or card", where: "Quick bill" },
  { keys: ["F8", "F9"], description: "After Print bill: take that bill's payment (Cash / UPI)", where: "Quick bill" },
  { keys: ["Esc"], description: "After Print bill: keep it unpaid and start the next bill", where: "Quick bill" },
  { keys: ["Enter"], description: "Confirm the main action of an open sheet", where: "Sheet" },
  { keys: ["Esc"], description: "Close the open sheet / clear the search", where: "Sheet" },
  { keys: ["?", "F1"], description: "Show this list", where: "Anywhere" },
];

export function isFunctionKey(key: string): boolean {
  return /^F([1-9]|1[0-2])$/.test(key);
}

/** Typing context: text inputs, textareas, selects and contenteditable regions. */
export function isEditableTarget(target: EventTarget | null): boolean {
  if (!target || !(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  if (tag === "TEXTAREA" || tag === "SELECT") return true;
  if (tag === "INPUT") {
    const type = (target as HTMLInputElement).type;
    return !["button", "submit", "reset", "checkbox", "radio", "range", "color", "file"].includes(type);
  }
  return false;
}

/**
 * Should a page-level shortcut handle this keydown? Never with Ctrl/Cmd/Alt (browser and
 * OS shortcuts), never during IME composition, never while an in-app sheet is open (the
 * sheet owns Esc/Enter), and plain character keys never while typing in a field.
 */
export function shortcutAllowed(
  e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "isComposing" | "defaultPrevented" | "target">,
  opts: { dialogOpen?: boolean } = {},
): boolean {
  if (e.defaultPrevented || e.isComposing) return false;
  if (e.ctrlKey || e.metaKey || e.altKey) return false;
  if (opts.dialogOpen ?? anyDialogOpen()) return false;
  if (!isFunctionKey(e.key) && isEditableTarget(e.target)) return false;
  return true;
}

export type ShortcutHandlers = Partial<Record<string, (e: KeyboardEvent) => void>>;

/**
 * Page-level keyboard shortcuts keyed by `KeyboardEvent.key` (e.g. "F2", "/", "?").
 * Handlers are read through a ref (inline arrows are fine). A handled key's default is
 * prevented (so F1 doesn't open browser help and `/` isn't typed into the search box it
 * focuses). Auto-repeat of a held key is swallowed so F2 held down sends one KOT.
 */
export function useShortcuts(handlers: ShortcutHandlers, enabled = true) {
  const ref = useRef(handlers);
  useEffect(() => {
    ref.current = handlers;
  });

  useEffect(() => {
    if (!enabled) return;
    function onKey(e: KeyboardEvent) {
      const handler = ref.current[e.key];
      if (!handler) return;
      if (!shortcutAllowed(e)) return;
      e.preventDefault();
      if (e.repeat) return;
      handler(e);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [enabled]);
}
