import { useCallback, useEffect, useRef } from "react";
import { Vibration } from "react-native";

/** Tap once; after hold delay, repeat action while pressed. */
export function useHoldRepeat(action: () => void, intervalMs = 180) {
  const actionRef = useRef(action);
  actionRef.current = action;
  const delayRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const holding = useRef(false);

  const clear = useCallback(() => {
    holding.current = false;
    if (delayRef.current) {
      clearTimeout(delayRef.current);
      delayRef.current = null;
    }
    if (intervalRef.current) {
      clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
  }, []);

  useEffect(() => clear, [clear]);

  const onPressIn = useCallback(() => {
    holding.current = true;
    actionRef.current();
    try {
      Vibration.vibrate(8);
    } catch {
      /* ignore */
    }
    delayRef.current = setTimeout(() => {
      if (!holding.current) return;
      intervalRef.current = setInterval(() => {
        actionRef.current();
        try {
          Vibration.vibrate(4);
        } catch {
          /* ignore */
        }
      }, intervalMs);
    }, 320);
  }, [intervalMs]);

  return { onPressIn, onPressOut: clear };
}
