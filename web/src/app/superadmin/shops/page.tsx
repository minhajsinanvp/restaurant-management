"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { OpsPrinterTrouble, OpsSetupChip } from "@/components/admin/OpsPrinterTrouble";
import { api, ApiError } from "@/lib/admin/api";
import { shopModulesLabel } from "@/lib/admin/planModules";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import { opsApi, opsTermLine, shopHost, type OpsShop } from "@/lib/admin/opsShops";

export default function OpsShopsPage() {
  const router = useRouter();
  const [shops, setShops] = useState<OpsShop[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await api<OpsShop[]>("/ops/tenants/", { ...opsApi, remember: true });
      setShops(rows);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load shops");
    }
    setLoaded(true);
  }, []);

  useRememberedRefresh(load);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <>
      <section className="panel">
        <div className="admin-panel-head">
          <h2>Shop directory</h2>
          {!loaded || shops.length > 0 ? (
            <AdminAction
              type="button"
              className="btn btn-primary"
              icon="plus"
              label="New shop"
              showLabel
              onClick={() => router.push("/superadmin/shops/new")}
            />
          ) : null}
          <p className="muted">
            Every cafe on MeelMate. Open a shop for modules, trial, and owner access.
          </p>
        </div>
        {error ? <div className="error">{error}</div> : null}
        {!loaded ? (
          <AdminListSkeleton />
        ) : shops.length === 0 ? (
          <AdminEmptyState
            icon="store"
            title="No shops yet"
            description="Create a trial shop: pick a module preset (Basic by default) and a trial length."
            actionLabel="New shop"
            onAction={() => router.push("/superadmin/shops/new")}
          />
        ) : (
          <div className="admin-card-grid" role="list" aria-label="Shops">
            {shops.map((shop) => {
              const host = shopHost(shop.slug, shop);
              const term = opsTermLine(shop);
              return (
                <article
                  key={shop.id}
                  className="admin-entity-card is-clickable"
                  role="listitem"
                >
                  <div className="admin-entity-card-top">
                    <span className="admin-entity-card-icon" aria-hidden="true">
                      {shop.name.slice(0, 1).toUpperCase()}
                    </span>
                    <span
                      className="admin-status"
                      data-status={
                        shop.status === "active" || shop.status === "trial"
                          ? "active"
                          : "off"
                      }
                    >
                      {shop.status}
                    </span>
                  </div>
                  <div className="admin-entity-card-body">
                    <strong className="admin-entity-card-title">{shop.name}</strong>
                    <span className="admin-entity-card-subtitle">{shop.slug}</span>
                    <span className="admin-entity-card-meta">
                      {shopModulesLabel(shop)}
                    </span>
                    <span className="admin-entity-card-meta" data-tone={term.tone}>
                      {term.text}
                    </span>
                    <OpsPrinterTrouble summary={shop.print_agents_summary} />
                    <OpsSetupChip summary={shop.print_agents_summary} />
                    <span className="admin-entity-card-meta">{host.url}</span>
                  </div>
                  <div className="admin-entity-card-actions">
                    <AdminActionLink
                      href={`/superadmin/shops/${shop.id}`}
                      icon="arrow"
                      label="Detail"
                      showLabel
                      className="btn btn-primary admin-card-stretch"
                    />
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>
    </>
  );
}
