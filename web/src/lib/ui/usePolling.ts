"use client";

import { useEffect, useRef } from "react";

export type PollingOptions = {
  /** Interval while the tab is visible. */
  intervalMs: number;
  /**
   * Interval while the tab is hidden. `null` (default) pauses polling until the tab is
   * visible again. KDS keeps a slow poll so its chime still works in a background tab.
   */
  hiddenIntervalMs?: number | null;
  /** When false nothing runs (e.g. not signed in yet). */
  enabled?: boolean;
  /** Run once immediately when (re)enabled. Default true. */
  immediate?: boolean;
};

export function isDocumentHidden(): boolean {
  return typeof document !== "undefined" && document.visibilityState === "hidden";
}

/** Delay until the next poll for the current visibility, or null to pause. */
export function pollDelay(
  hidden: boolean,
  intervalMs: number,
  hiddenIntervalMs: number | null = null,
): number | null {
  if (!hidden) return intervalMs;
  return hiddenIntervalMs && hiddenIntervalMs > 0 ? hiddenIntervalMs : null;
}

/**
 * Visibility-aware polling (floor, ticket, KDS). Calls `run` every `intervalMs` while the
 * tab is visible, pauses (or slows to `hiddenIntervalMs`) while hidden, and runs at once
 * when the tab becomes visible again. Polls never overlap: the next one is scheduled
 * after the previous promise settles. `run` is read through a ref, so an inline arrow
 * doesn't restart the timer on every render.
 */
export function usePolling(run: () => unknown | Promise<unknown>, opts: PollingOptions) {
  const { intervalMs, hiddenIntervalMs = null, enabled = true, immediate = true } = opts;
  const runRef = useRef(run);

  useEffect(() => {
    runRef.current = run;
  });

  useEffect(() => {
    if (!enabled) return;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let inFlight = false;
    let stopped = false;

    const clear = () => {
      if (timer !== null) clearTimeout(timer);
      timer = null;
    };

    const schedule = () => {
      clear();
      if (stopped) return;
      const delay = pollDelay(isDocumentHidden(), intervalMs, hiddenIntervalMs);
      if (delay === null) return;
      timer = setTimeout(() => void tick(), delay);
    };

    const tick = async () => {
      if (stopped) return;
      if (inFlight) {
        schedule();
        return;
      }
      inFlight = true;
      try {
        await runRef.current();
      } catch {
        /* the caller shows its own error state */
      } finally {
        inFlight = false;
        schedule();
      }
    };

    const onVisibility = () => {
      if (isDocumentHidden()) {
        schedule(); // pause, or slow down
      } else {
        clear();
        void tick(); // fresh data the moment staff look at the screen again
      }
    };

    // The first load always runs, even in a background tab; only the repeats pause.
    if (immediate) void tick();
    else schedule();

    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      stopped = true;
      clear();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [enabled, intervalMs, hiddenIntervalMs, immediate]);
}
