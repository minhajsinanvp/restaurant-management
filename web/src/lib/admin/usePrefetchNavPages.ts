"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/** Wait this long for an idle moment before fetching (browsers without requestIdleCallback). */
const FALLBACK_DELAY_MS = 1_500;

/**
 * Once the sidebar is up, fetch every menu page's code in a quiet moment, so the first click on
 * any of them opens at once (also the links below the fold, and the phone menu while closed).
 * Page code only: lists still come from each page's own API reads when it opens, so the
 * 1-CPU server does no extra work (docs/v2/types/admin-speed.md). `next dev` ignores prefetch.
 */
export function usePrefetchNavPages(hrefs: string[], enabled: boolean) {
  const router = useRouter();
  const key = hrefs.join(" ");
  useEffect(() => {
    if (!enabled || !key) return;
    const run = () => {
      for (const href of key.split(" ")) router.prefetch(href);
    };
    if (typeof window.requestIdleCallback === "function") {
      const id = window.requestIdleCallback(run, { timeout: 4_000 });
      return () => window.cancelIdleCallback(id);
    }
    const timer = window.setTimeout(run, FALLBACK_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [enabled, key, router]);
}
