import { useCallback, useRef } from "react";
import { useFocusEffect } from "@react-navigation/native";

/** Poll while screen focused. First tick immediate. */
export function useFocusPoll(fn: () => void | Promise<void>, intervalMs = 4000) {
  const fnRef = useRef(fn);
  fnRef.current = fn;

  useFocusEffect(
    useCallback(() => {
      let cancelled = false;
      let inFlight = false;

      const tick = async () => {
        if (cancelled || inFlight) return;
        inFlight = true;
        try {
          await fnRef.current();
        } finally {
          inFlight = false;
        }
      };

      void tick();
      const id = setInterval(() => {
        void tick();
      }, intervalMs);

      return () => {
        cancelled = true;
        clearInterval(id);
      };
    }, [intervalMs]),
  );
}
