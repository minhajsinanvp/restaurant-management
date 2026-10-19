"use client";

import { useEffect, useRef, useState } from "react";

import { api } from "@/lib/admin/api";
import type { ModuleKey } from "@/lib/admin/planModules";
import { hasPlanFeature } from "@/lib/planGates";
import { rememberTenantLocale } from "@/lib/tenantLocale";

type TenantMe = { features?: string[]; slug?: string; timezone?: string; currency_code?: string };

/**
 * Load enabled PlanFeature keys for the current shop admin session.
 * `features === null` means not loaded yet (or fetch failed) — callers should
 * not hide nav until ready with a real list.
 *
 * A new `refreshKey` (the pathname, from the persistent shell) refetches in the
 * background: the last list stays in place, so the nav doesn't drop to "Loading…".
 */
export function useTenantFeatures(enabled: boolean, refreshKey?: string) {
  const [features, setFeatures] = useState<string[] | null>(null);
  const [ready, setReady] = useState(!enabled);
  const loaded = useRef(false);

  useEffect(() => {
    if (!enabled) {
      loaded.current = false;
      setFeatures(null);
      setReady(true);
      return;
    }
    let cancelled = false;
    if (!loaded.current) {
      setReady(false);
      setFeatures(null);
    }
    void api<TenantMe>("/tenant/me/")
      .then((data) => {
        if (cancelled) return;
        rememberTenantLocale(data);
        loaded.current = true;
        setFeatures(data.features || []);
        setReady(true);
      })
      .catch(() => {
        if (cancelled) return;
        // Fail open: keep nav visible if features cannot be loaded (a refresh keeps the last list).
        if (!loaded.current) setFeatures(null);
        setReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, [enabled, refreshKey]);

  return {
    features,
    ready,
    has: (key: ModuleKey) =>
      features == null ? true : hasPlanFeature(features, key),
  };
}
