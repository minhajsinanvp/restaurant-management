"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/admin/api";
import type { ModuleKey } from "@/lib/admin/planModules";
import { hasPlanFeature } from "@/lib/planGates";
import { rememberTenantLocale } from "@/lib/tenantLocale";

type TenantMe = { features?: string[]; slug?: string; timezone?: string; currency_code?: string };

/**
 * Load enabled PlanFeature keys for the current shop admin session.
 * `features === null` means not loaded yet (or fetch failed) — callers should
 * not hide nav until ready with a real list.
 */
export function useTenantFeatures(enabled: boolean) {
  const [features, setFeatures] = useState<string[] | null>(null);
  const [ready, setReady] = useState(!enabled);

  useEffect(() => {
    if (!enabled) {
      setFeatures(null);
      setReady(true);
      return;
    }
    let cancelled = false;
    setReady(false);
    setFeatures(null);
    void api<TenantMe>("/tenant/me/")
      .then((data) => {
        if (cancelled) return;
        rememberTenantLocale(data);
        setFeatures(data.features || []);
        setReady(true);
      })
      .catch(() => {
        if (cancelled) return;
        // Fail open: keep nav visible if features cannot be loaded.
        setFeatures(null);
        setReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, [enabled]);

  return {
    features,
    ready,
    has: (key: ModuleKey) =>
      features == null ? true : hasPlanFeature(features, key),
  };
}
