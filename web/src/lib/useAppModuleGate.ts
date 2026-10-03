"use client";

import { useEffect, useState } from "react";

import type { ModuleKey } from "@/lib/admin/planModules";
import { hasPlanFeature } from "@/lib/planGates";
import { resolveShop } from "@/lib/shopEnquiry";
import { tenantSlugFromHost } from "@/lib/tenantHost";

export type AppModuleGate =
  | { status: "checking" }
  | { status: "allowed" }
  | { status: "denied"; feature: ModuleKey };

/**
 * Gate POS/KDS by PlanFeature using cafe-host public features.
 * Apex (no tenant host): allows the login form; callers must check after login.
 */
export function useHostAppModuleGate(feature: ModuleKey): AppModuleGate {
  const [gate, setGate] = useState<AppModuleGate>({ status: "checking" });

  useEffect(() => {
    const hostSlug = tenantSlugFromHost();
    if (!hostSlug) {
      setGate({ status: "allowed" });
      return;
    }
    let cancelled = false;
    setGate({ status: "checking" });
    void resolveShop(hostSlug)
      .then((shop) => {
        if (cancelled) return;
        setGate(
          hasPlanFeature(shop.features, feature)
            ? { status: "allowed" }
            : { status: "denied", feature },
        );
      })
      .catch(() => {
        if (cancelled) return;
        setGate({ status: "allowed" });
      });
    return () => {
      cancelled = true;
    };
  }, [feature]);

  return gate;
}
