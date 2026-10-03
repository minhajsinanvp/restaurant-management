"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { OpsShell } from "@/components/admin/OpsShell";
import { api, ApiError } from "@/lib/admin/api";
import { presetLabel } from "@/lib/admin/planModules";
import { opsApi, shopHost, type OpsShop } from "@/lib/admin/opsShops";

export default function OpsShopsPage() {
  const router = useRouter();
  const [shops, setShops] = useState<OpsShop[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await api<OpsShop[]>("/ops/tenants/", opsApi);
      setShops(rows);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load shops");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <OpsShell>
      <section className="panel">
        <div className="admin-panel-head">
          <h2>Shop directory</h2>
          {shops.length > 0 ? (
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
        {shops.length === 0 ? (
          <AdminEmptyState
            icon="restaurant"
            title="No shops yet"
            description="Create a trial shop with Small or Big modules and a custom trial length."
            actionLabel="New shop"
            onAction={() => router.push("/superadmin/shops/new")}
          />
        ) : (
          <div className="admin-card-grid" role="list" aria-label="Shops">
            {shops.map((shop) => {
              const host = shopHost(shop.slug, shop);
              return (
                <article
                  key={shop.id}
                  className="admin-entity-card is-clickable"
                  role="listitem"
                  onClick={() => router.push(`/superadmin/shops/${shop.id}`)}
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
                      {presetLabel(shop.preset)}
                      {shop.features?.length
                        ? ` · ${shop.features.length} modules`
                        : ""}
                    </span>
                    <span className="admin-entity-card-meta">
                      {shop.days_left != null
                        ? `${shop.days_left}d trial left`
                        : "No trial end"}
                    </span>
                    <span className="admin-entity-card-meta">{host.url}</span>
                  </div>
                  <div className="admin-entity-card-actions">
                    <AdminActionLink
                      href={`/superadmin/shops/${shop.id}`}
                      icon="arrow"
                      label="Detail"
                      showLabel
                      className="btn btn-primary"
                      onClick={(e) => e.stopPropagation()}
                    />
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>
    </OpsShell>
  );
}
