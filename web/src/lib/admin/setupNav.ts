"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/admin/api";

/** Admin home is the setup checklist until setup is finished or skipped (onboarding.md). */
export const SETUP_HREF = "/admin";

type SetupStatus = { all_required_done: boolean; dismissed: boolean };

export function isSetupFinished(status: SetupStatus): boolean {
  return Boolean(status.all_required_done || status.dismissed);
}

/** Sidebar without the "Setup" link (and without a group it leaves empty). */
export function withoutSetupLink<T extends { links: { href: string }[] }>(groups: T[]): T[] {
  return groups
    .map((group) => ({
      ...group,
      links: group.links.filter((link) => link.href !== SETUP_HREF),
    }))
    .filter((group) => group.links.length > 0);
}

// Finished stays finished for this page load, so later pages skip the request.
const finishedShops = new Set<string>();

/**
 * `null` until known (or when the request fails); callers hide "Setup" unless `false`.
 * A new `refreshKey` (the pathname, from the persistent shell) re-checks until finished.
 */
export function useSetupFinished(
  enabled: boolean,
  slug: string | null,
  refreshKey?: string,
): boolean | null {
  const cacheKey = slug || "";
  const [finished, setFinished] = useState<boolean | null>(() =>
    finishedShops.has(cacheKey) ? true : null,
  );

  useEffect(() => {
    if (!enabled) return;
    if (finishedShops.has(cacheKey)) {
      setFinished(true);
      return;
    }
    let cancelled = false;
    void api<SetupStatus>("/onboarding/")
      .then((status) => {
        if (cancelled) return;
        const done = isSetupFinished(status);
        if (done) finishedShops.add(cacheKey);
        setFinished(done);
      })
      .catch(() => {
        if (!cancelled) setFinished(null);
      });
    return () => {
      cancelled = true;
    };
  }, [enabled, cacheKey, refreshKey]);

  return finished;
}

/** Test hook: forget cached shops. */
export function resetSetupFinishedCache() {
  finishedShops.clear();
}
