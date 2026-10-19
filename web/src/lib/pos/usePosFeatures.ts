"use client";

import { useEffect, useState } from "react";

import type { ModuleKey } from "@/lib/admin/planModules";
import { api } from "@/lib/pos/api";
import { hasPlanFeature } from "@/lib/planGates";

/**
 * Enabled PlanFeature keys for the signed-in POS user's shop (`GET /tenant/me/`).
 * `has()` fails open until loaded or when the request fails, like the admin nav.
 */
export function usePosFeatures(enabled: boolean) {
  const [features, setFeatures] = useState<string[] | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    void api<{ features?: string[] }>("/tenant/me/")
      .then((me) => {
        if (!cancelled) setFeatures(me.features ?? null);
      })
      .catch(() => {
        if (!cancelled) setFeatures(null);
      });
    return () => {
      cancelled = true;
    };
  }, [enabled]);

  return {
    features,
    has: (key: ModuleKey) => features == null || hasPlanFeature(features, key),
  };
}

/** Shown on a POS page whose admin page module is off (plan-modules.md § Admin page modules). */
export function pageModuleOffMessage(label: string): string {
  return `${label} is not switched on for this shop. Ask MeelMate support to turn it on.`;
}
