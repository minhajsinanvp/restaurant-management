"use client";

import { api } from "@/lib/kds/api";
import { useKdsSession } from "@/lib/kds/useKdsSession";
import {
  featuresScope,
  useShopFeatures,
  type ShopFeatures,
  type TenantMeFeatures,
} from "@/lib/shopFeatures";
import { tenantSlugFromHost } from "@/lib/tenantHost";

/** KDS `GET /tenant/me/` (stable: the shared store keeps it per sign-in). */
export const fetchKdsTenantMe = (): Promise<TenantMeFeatures> => api<TenantMeFeatures>("/tenant/me/");

/** The kitchen screen's switches from the shared features store (lib/shopFeatures.ts). */
export function useKdsFeatures(): ShopFeatures {
  const session = useKdsSession();
  const slug = session.slug || tenantSlugFromHost();
  const scope = session.ready ? featuresScope("kds", slug, session.token) : null;
  return useShopFeatures({ scope, slug, fetchMe: fetchKdsTenantMe });
}
