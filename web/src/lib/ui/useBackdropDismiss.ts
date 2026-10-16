"use client";

import { useRef, type MouseEvent, type PointerEvent } from "react";

/**
 * Close a modal when the user taps the dimmed backdrop itself — not when a tap starts
 * inside the sheet and ends outside (e.g. selecting text in an input). Spread the result
 * on the `role="presentation"` backdrop; the sheet needs no click handler of its own.
 */
export function useBackdropDismiss(onDismiss: () => void, enabled = true) {
  const downOnBackdrop = useRef(false);
  return {
    onPointerDown(e: PointerEvent<HTMLElement>) {
      downOnBackdrop.current = e.target === e.currentTarget;
    },
    onClick(e: MouseEvent<HTMLElement>) {
      const hit = downOnBackdrop.current && e.target === e.currentTarget;
      downOnBackdrop.current = false;
      if (hit && enabled) onDismiss();
    },
  };
}
