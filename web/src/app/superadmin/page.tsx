"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AdminActionLink } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { OpsPrinterTrouble, OpsSetupChip } from "@/components/admin/OpsPrinterTrouble";
import { api, ApiError } from "@/lib/admin/api";
import { shopModulesLabel } from "@/lib/admin/planModules";
import { useRememberedRefresh } from "@/lib/admin/rememberedGets";
import {
  opsApi,
  opsTermLine,
  paymentDueSoon,
  PAYMENT_SOON_DAYS,
  type OpsEnquiry,
  type OpsShop,
} from "@/lib/admin/opsShops";

export default function OpsOverviewPage() {
  const router = useRouter();
  const [shops, setShops] = useState<OpsShop[]>([]);
  const [enquiries, setEnquiries] = useState<OpsEnquiry[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [rows, leads] = await Promise.all([
        api<OpsShop[]>("/ops/tenants/", { ...opsApi, remember: true }),
        api<OpsEnquiry[]>("/ops/enquiries/", { ...opsApi, remember: true }),
      ]);
      setShops(rows);
      setEnquiries(leads);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load overview");
    }
    setLoaded(true);
  }, []);

  useRememberedRefresh(load);

  useEffect(() => {
    void load();
  }, [load]);

  const newLeads = enquiries.filter((e) => e.status === "new").length;
  const trialSoon = shops.filter(
    (s) => s.status === "trial" && s.days_left != null && s.days_left <= 3,
  ).length;
  const paymentsDue = shops.filter(paymentDueSoon).length;

  return (
    <>
      <p className="muted">
        Create shops, set plan modules, and keep trials and print tokens in one place.
      </p>
      {error ? <div className="error">{error}</div> : null}

      <section className="panel" style={{ marginTop: "1rem" }}>
        <div className="admin-panel-head">
          <h2>At a glance</h2>
          <p className="muted">Live counts across the platform.</p>
        </div>
        <div className="admin-card-grid" role="list" aria-label="Ops summary">
          <article className="admin-entity-card" role="listitem">
            <div className="admin-entity-card-top">
              <span className="admin-entity-card-icon" aria-hidden="true">
                S
              </span>
            </div>
            <div className="admin-entity-card-body">
              <strong className="admin-entity-card-title">{loaded ? shops.length : "—"}</strong>
              <span className="admin-entity-card-subtitle">Shops</span>
            </div>
          </article>
          <article className="admin-entity-card" role="listitem">
            <div className="admin-entity-card-top">
              <span className="admin-entity-card-icon" aria-hidden="true">
                E
              </span>
            </div>
            <div className="admin-entity-card-body">
              <strong className="admin-entity-card-title">{loaded ? newLeads : "—"}</strong>
              <span className="admin-entity-card-subtitle">New enquiries</span>
            </div>
          </article>
          <article className="admin-entity-card" role="listitem">
            <div className="admin-entity-card-top">
              <span className="admin-entity-card-icon" aria-hidden="true">
                T
              </span>
            </div>
            <div className="admin-entity-card-body">
              <strong className="admin-entity-card-title">{loaded ? trialSoon : "—"}</strong>
              <span className="admin-entity-card-subtitle">Trials ≤ 3 days</span>
            </div>
          </article>
          <article className="admin-entity-card" role="listitem">
            <div className="admin-entity-card-top">
              <span className="admin-entity-card-icon" aria-hidden="true">
                P
              </span>
            </div>
            <div className="admin-entity-card-body">
              <strong className="admin-entity-card-title">{loaded ? paymentsDue : "—"}</strong>
              <span className="admin-entity-card-subtitle">
                Payments due ≤ {PAYMENT_SOON_DAYS} days
              </span>
            </div>
          </article>
        </div>
        <div
          style={{
            marginTop: "1.25rem",
            display: "flex",
            flexWrap: "wrap",
            gap: "0.5rem",
          }}
        >
          <AdminActionLink
            href="/superadmin/shops/new"
            icon="plus"
            label="New shop"
            showLabel
            className="btn btn-primary"
          />
          <AdminActionLink
            href="/superadmin/shops"
            icon="restaurant"
            label="All shops"
            showLabel
            className="btn btn-ghost"
          />
          <AdminActionLink
            href="/superadmin/enquiries"
            icon="mail"
            label="Enquiries"
            showLabel
            className="btn btn-ghost"
          />
          <AdminActionLink
            href="/superadmin/printer"
            icon="power"
            label="Printer"
            showLabel
            className="btn btn-ghost"
          />
        </div>
      </section>

      <section className="panel" style={{ marginTop: "1rem" }}>
        <div className="admin-panel-head">
          <h2>Recent shops</h2>
          <p className="muted">Open a shop to manage modules, trial, and access.</p>
        </div>
        {!loaded ? (
          <AdminListSkeleton />
        ) : shops.length === 0 ? (
          <AdminEmptyState
            icon="restaurant"
            title="No shops yet"
            description="Create a trial shop to get a cafe live on MeelMate."
            actionLabel="New shop"
            onAction={() => router.push("/superadmin/shops/new")}
          />
        ) : (
          <div className="admin-card-grid" role="list" aria-label="Recent shops">
            {shops.slice(0, 8).map((shop) => {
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
                  <span className="admin-status" data-status={shop.status === "active" || shop.status === "trial" ? "active" : "off"}>
                    {shop.status}
                  </span>
                </div>
                <div className="admin-entity-card-body">
                  <strong className="admin-entity-card-title">{shop.name}</strong>
                  <span className="admin-entity-card-subtitle">{shop.slug}</span>
                  <span className="admin-entity-card-meta">{shopModulesLabel(shop)}</span>
                  <span className="admin-entity-card-meta" data-tone={term.tone}>
                    {term.text}
                  </span>
                  <OpsPrinterTrouble summary={shop.print_agents_summary} />
                  <OpsSetupChip summary={shop.print_agents_summary} />
                </div>
                <div className="admin-entity-card-actions">
                  <AdminActionLink
                    href={`/superadmin/shops/${shop.id}`}
                    icon="arrow"
                    label={`Open ${shop.name}`}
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
