"use client";

import { api } from "@/lib/pos/api";
import { usePosSession } from "@/lib/pos/usePosSession";
import {
  featuresScope,
  useShopFeatures,
  type ShopFeatures,
  type TenantMeFeatures,
} from "@/lib/shopFeatures";
import { tenantSlugFromHost } from "@/lib/tenantHost";

/** POS `GET /tenant/me/` (stable: the shared store keeps it per sign-in). */
export const fetchPosTenantMe = (): Promise<TenantMeFeatures> => api<TenantMeFeatures>("/tenant/me/");

/** The shared store's key for the signed-in POS user, or null while signed out. */
export function usePosFeaturesScope(): { scope: string | null; slug: string | null } {
  const session = usePosSession();
  const slug = session.slug || tenantSlugFromHost();
  return { scope: session.ready ? featuresScope("pos", slug, session.token) : null, slug };
}

/**
 * The POS shop's switches from the shared features store (lib/shopFeatures.ts): one cached
 * `GET /tenant/me/` for the top bar, the bill strip, the print gate and every page, with a
 * device copy so an offline reload draws the same tabs. `has()` is false until known.
 */
export function usePosFeatures(enabled = true): ShopFeatures {
  const { scope, slug } = usePosFeaturesScope();
  return useShopFeatures({ scope: enabled ? scope : null, slug, fetchMe: fetchPosTenantMe });
}
