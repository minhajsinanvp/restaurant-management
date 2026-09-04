"use client";

import { useCallback, useEffect, useRef, type PointerEvent } from "react";

/** Tap once; hold ~320ms then repeat every `intervalMs` until release. */
export function useHoldRepeat(action: () => void, intervalMs = 180) {
  const actionRef = useRef(action);
  actionRef.current = action;
  const delayRef = useRef<number | null>(null);
  const intervalRef = useRef<number | null>(null);
  const holding = useRef(false);

  const clear = useCallback(() => {
    holding.current = false;
    if (delayRef.current != null) {
      window.clearTimeout(delayRef.current);
      delayRef.current = null;
    }
    if (intervalRef.current != null) {
      window.clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
  }, []);

  useEffect(() => clear, [clear]);

  const onPointerDown = useCallback(
    (e: PointerEvent) => {
      if (e.button !== 0 && e.pointerType === "mouse") return;
      e.preventDefault();
      holding.current = true;
      actionRef.current();
      delayRef.current = window.setTimeout(() => {
        if (!holding.current) return;
        intervalRef.current = window.setInterval(() => {
          actionRef.current();
        }, intervalMs);
      }, 320);
    },
    [intervalMs],
  );

  return {
    onPointerDown,
    onPointerUp: clear,
    onPointerLeave: clear,
    onPointerCancel: clear,
  };
}
