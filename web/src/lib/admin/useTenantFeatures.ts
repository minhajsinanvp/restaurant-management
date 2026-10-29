"use client";

import { api } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import {
  ADMIN_FEATURES_TTL_MS,
  featuresScope,
  useShopFeatures,
  type ShopFeatures,
  type TenantMeFeatures,
} from "@/lib/shopFeatures";
import { tenantSlugFromHost } from "@/lib/tenantHost";

/** Admin's `GET /tenant/me/` (stable: the shared store keeps it per sign-in). */
export const fetchAdminTenantMe = (): Promise<TenantMeFeatures> => api<TenantMeFeatures>("/tenant/me/");

export type TenantFeatures = ShopFeatures & {
  /** Something is known (server answer, device copy, or the check failed): the shell can draw. */
  ready: boolean;
};

/**
 * The admin shop's switches, from the shared features store (lib/shopFeatures.ts): one cached
 * `GET /tenant/me/` for every admin component. `has()` is false until the set is known (no
 * flash of switched-off menus); a failed check keeps the last known set.
 *
 * A new `refreshKey` (the pathname, from the persistent shell) re-checks through the cache
 * (`ADMIN_FEATURES_TTL_MS`); the last list stays on screen meanwhile.
 */
export function useTenantFeatures(enabled: boolean, refreshKey?: string): TenantFeatures {
  const session = useAdminSession();
  const slug = session.slug || tenantSlugFromHost();
  const scope = enabled && session.ready ? featuresScope("admin", slug, session.token) : null;
  const shop = useShopFeatures({
    scope,
    slug,
    fetchMe: fetchAdminTenantMe,
    refreshKey,
    maxAgeMs: ADMIN_FEATURES_TTL_MS,
  });
  return { ...shop, ready: !enabled || shop.status !== "loading" };
}
