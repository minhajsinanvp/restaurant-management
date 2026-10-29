"use client";

import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { opsApi } from "@/lib/admin/opsShops";
import {
  normalizeCatalog,
  normalizePreview,
  type ModuleCatalog,
  type ModulePreview,
} from "@/lib/admin/planModules";

// One fetch per page session: the catalog only changes with a deploy.
let cached: ModuleCatalog | null = null;
let inflight: Promise<ModuleCatalog> | null = null;

/** `GET /ops/modules/` (cached). `force` refetches, e.g. after an error. */
export function loadModuleCatalog(force = false): Promise<ModuleCatalog> {
  if (cached && !force) return Promise.resolve(cached);
  if (inflight && !force) return inflight;
  const request = api<unknown>("/ops/modules/", opsApi)
    .then(normalizeCatalog)
    .then((cat) => {
      cached = cat;
      return cat;
    })
    .finally(() => {
      if (inflight === request) inflight = null;
    });
  inflight = request;
  return request;
}

/** Test hook: forget the cached catalog. */
export function resetModuleCatalogCache() {
  cached = null;
  inflight = null;
}

export type ModuleCatalogState = {
  catalog: ModuleCatalog | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
};

/** The ops module catalog for superadmin screens (loading / error / retry). */
export function useModuleCatalog(): ModuleCatalogState {
  const [catalog, setCatalog] = useState<ModuleCatalog | null>(cached);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    loadModuleCatalog(attempt > 0)
      .then((cat) => {
        if (!live) return;
        setCatalog(cat);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!live) return;
        setError(err instanceof ApiError ? err.message : "Could not load the module list");
      });
    return () => {
      live = false;
    };
  }, [attempt]);

  const reload = useCallback(() => {
    setError(null);
    setAttempt((n) => n + 1);
  }, []);

  return { catalog, loading: !catalog && !error, error, reload };
}

/** `POST /ops/tenants/<id>/features/preview/` with the would-be full set. Saves nothing. */
export async function previewShopModules(
  shopId: string,
  features: Iterable<string>,
): Promise<ModulePreview> {
  const raw = await api<unknown>(`/ops/tenants/${shopId}/features/preview/`, {
    method: "POST",
    ...opsApi,
    body: { features: [...features] },
  });
  return normalizePreview(raw);
}
