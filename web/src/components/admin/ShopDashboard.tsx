"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction, AdminActionLink } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon, type AdminIconName } from "@/components/admin/AdminIcon";
import { api, ApiError } from "@/lib/admin/api";
import {
  formatMoney,
  reportPeriodLabel,
  type DayReport,
} from "@/lib/admin/dayReport";
import { addDaysYmd, formatDateTime } from "@/lib/datetime";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import { APP_MODULE } from "@/lib/planGates";

type RecentInvoice = {
  id: string;
  number: string;
  status: string;
  total: string;
  currency_code: string;
  closed_at: string | null;
  created_at: string;
};

type TrialBits = {
  trial_status?: string;
  days_left?: number | null;
};

function MetricCard({
  icon,
  label,
  value,
  hint,
  tone = "default",
  href,
}: {
  icon: AdminIconName;
  label: string;
  value: string;
  hint?: string;
  tone?: "default" | "sales" | "warn" | "ok";
  href?: string;
}) {
  const body = (
    <>
      <div className="dash-metric-top">
        <span className="dash-metric-icon" aria-hidden="true">
          <AdminIcon name={icon} />
        </span>
        <span className="dash-metric-label">{label}</span>
      </div>
      <strong className="dash-metric-value">{value}</strong>
      {hint ? <span className="dash-metric-hint">{hint}</span> : null}
    </>
  );
  if (href) {
    return (
      <Link
        href={href}
        className={`dash-metric-card is-link tone-${tone}`}
        data-tone={tone}
      >
        {body}
      </Link>
    );
  }
  return (
    <article className={`dash-metric-card tone-${tone}`} data-tone={tone}>
      {body}
    </article>
  );
}

export function ShopDashboard({ trial }: { trial?: TrialBits }) {
  const router = useRouter();
  const tenantFeatures = useTenantFeatures(true);
  const [today, setToday] = useState<DayReport | null>(null);
  const [week, setWeek] = useState<DayReport | null>(null);
  const [recent, setRecent] = useState<RecentInvoice[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Every tile, panel and link tied to a module follows its switch (plan-modules.md § UI
  // gating); hidden until the switches are known.
  const tablesEnabled = tenantFeatures.has("tables.floor");
  const inventoryEnabled = tenantFeatures.has("inventory.stock");
  const shiftsEnabled = tenantFeatures.has("staff.shifts");
  const posEnabled = tenantFeatures.has(APP_MODULE.pos);
  const kdsEnabled = tenantFeatures.has(APP_MODULE.kds);
  const reportsEnabled = tenantFeatures.has("reports.sales");
  const billsEnabled = tenantFeatures.has("billing.bills");
  const menuEnabled = tenantFeatures.has("catalog.menu");
  const staffEnabled = tenantFeatures.has("core.staff");
  const taxEnabled = tenantFeatures.has("settings.tax");

  const load = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      // The dashboard summary stays open with Reports off (plan-modules.md § shared reads).
      const day = await api<DayReport>("/reporting/day/");
      setToday(day);

      // Last 7 days ending today (inclusive); the tile waits if it can't be read.
      const weekFrom = addDaysYmd(day.date_to, -6);
      setWeek(
        await api<DayReport>(`/reporting/day/?from=${weekFrom}&to=${day.date_to}`).catch(() => null),
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not load dashboard");
    } finally {
      setBusy(false);
    }
  }, [router]);

  /** Recent closed bills: bill history, so only with Bills and refunds on. */
  const loadRecent = useCallback(async () => {
    try {
      const invoices = await api<RecentInvoice[]>("/billing/invoices/?status=closed");
      const sorted = [...invoices].sort((a, b) => {
        const ta = a.closed_at || a.created_at;
        const tb = b.closed_at || b.created_at;
        return tb.localeCompare(ta);
      });
      setRecent(sorted.slice(0, 8));
    } catch {
      setRecent([]);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (billsEnabled) void loadRecent();
  }, [billsEnabled, loadRecent]);

  const cur = today?.currency_code || "INR";

  return (
    <div className="shop-dashboard">
      <section className="panel dash-toolbar">
        <div className="admin-panel-head">
          <div>
            <h2>Shop dashboard</h2>
            <p className="muted" style={{ margin: 0 }}>
              {today
                ? `${reportPeriodLabel(today)} · ${today.timezone}`
                : "Today’s sales, floor, and recent bills"}
              {trial?.trial_status
                ? ` · ${trial.trial_status}${
                    trial.days_left != null
                      ? ` · ${trial.days_left}d trial left`
                      : ""
                  }`
                : ""}
            </p>
          </div>
          <div className="admin-panel-actions">
            <AdminAction
              type="button"
              className="btn btn-ghost"
              icon="refresh"
              label={busy ? "Refreshing…" : "Refresh"}
              showLabel
              disabled={busy}
              onClick={() => {
                void load();
                if (billsEnabled) void loadRecent();
              }}
            />
            {reportsEnabled ? (
              <AdminActionLink
                href="/admin/reports"
                className="btn btn-primary"
                icon="reports"
                label="Full reports"
                showLabel
              />
            ) : null}
            {posEnabled ? (
              <AdminActionLink
                href="/pos/login"
                className="btn btn-secondary"
                icon="menu"
                label="Open POS"
                showLabel
              />
            ) : null}
            {kdsEnabled ? (
              <AdminActionLink
                href="/kds/login"
                className="btn btn-ghost"
                icon="overview"
                label="KDS"
                showLabel
              />
            ) : null}
          </div>
        </div>
      </section>

      {error ? <div className="error">{error}</div> : null}

      {!today && !error ? (
        <p className="muted">Loading dashboard…</p>
      ) : null}

      {today ? (
        <>
          <div className="dash-metric-grid" role="list" aria-label="Today’s KPIs">
            <MetricCard
              icon="reports"
              label="Sales today"
              value={formatMoney(cur, today.sales_total)}
              hint={`${today.closed_invoices} closed bill${today.closed_invoices === 1 ? "" : "s"}`}
              tone="sales"
              href={reportsEnabled ? "/admin/reports" : undefined}
            />
            <MetricCard
              icon="calendar"
              label="Sales (7 days)"
              value={formatMoney(cur, week?.sales_total || "0.00")}
              hint={
                week
                  ? `${week.closed_invoices} bills · ${week.date_from} → ${week.date_to}`
                  : "Loading…"
              }
              href={reportsEnabled ? "/admin/reports" : undefined}
            />
            {taxEnabled ? (
              <MetricCard
                icon="reports"
                label="Tax today"
                value={formatMoney(cur, today.tax_total)}
                hint={`Subtotal ${formatMoney(cur, today.subtotal)}`}
              />
            ) : null}
            <MetricCard
              icon="star"
              label="Tips today"
              value={formatMoney(cur, today.tips_total)}
              hint={`Payments ${formatMoney(cur, today.payments_total)}`}
            />
            <MetricCard
              icon="cash"
              label="Cash"
              value={formatMoney(cur, today.payments_by_method.cash)}
              hint="Today"
            />
            <MetricCard
              icon="upi"
              label="UPI"
              value={formatMoney(cur, today.payments_by_method.upi)}
              hint="Today"
            />
            <MetricCard
              icon="card"
              label="Card"
              value={formatMoney(cur, today.payments_by_method.card)}
              hint="Today"
            />
            <MetricCard
              icon="menu"
              label="Open orders"
              value={String(today.open_orders)}
              hint="Live now"
              tone={today.open_orders > 0 ? "ok" : "default"}
              href={posEnabled ? "/pos/login" : undefined}
            />
            {tablesEnabled ? (
              <MetricCard
                icon="restaurant"
                label="Occupied tables"
                value={String(today.occupied_tables ?? 0)}
                hint="Live now"
                tone={(today.occupied_tables ?? 0) > 0 ? "ok" : "default"}
                href="/admin/tables"
              />
            ) : null}
            {inventoryEnabled ? (
              <MetricCard
                icon="inventory"
                label="Low stock"
                value={String(today.low_stock_count ?? 0)}
                hint={
                  today.low_stock_sample?.length
                    ? today.low_stock_sample.slice(0, 2).join(" · ")
                    : "All ok"
                }
                tone={(today.low_stock_count ?? 0) > 0 ? "warn" : "default"}
                href="/admin/inventory"
              />
            ) : null}
            {shiftsEnabled ? (
              <MetricCard
                icon="team"
                label="Shifts open"
                value={String(today.shifts_open_now ?? 0)}
                hint={`${today.shifts_started ?? 0} started today · ${today.shift_hours ?? "0"}h closed`}
                href="/admin/shifts"
              />
            ) : null}
            <MetricCard
              icon="warning"
              label="Voids today"
              value={String(today.voids_count)}
              hint={`Qty ${today.voids_qty}`}
              tone={today.voids_count > 0 ? "warn" : "default"}
            />
          </div>

          <div className="dash-panels">
            <section className="panel">
              <div className="admin-panel-head">
                <h2>Top items today</h2>
                {reportsEnabled ? (
                  <AdminActionLink
                    href="/admin/reports"
                    className="btn btn-ghost"
                    icon="arrow"
                    label="See all"
                    showLabel
                  />
                ) : null}
              </div>
              {today.top_items.length === 0 ? (
                <AdminEmptyState
                  icon="menu"
                  title="No sales yet today"
                  description="Close bills on POS to see top-selling items here."
                />
              ) : (
                <div className="admin-card-grid dash-item-grid" role="list">
                  {today.top_items.slice(0, 6).map((item, i) => (
                    <article
                      key={item.name}
                      className="admin-entity-card"
                      role="listitem"
                    >
                      <div className="admin-entity-card-top">
                        <span className="admin-entity-card-icon" aria-hidden="true">
                          {i + 1}
                        </span>
                      </div>
                      <div className="admin-entity-card-body">
                        <strong className="admin-entity-card-title">
                          {item.name}
                        </strong>
                        <span className="admin-entity-card-subtitle">
                          Qty {item.quantity}
                        </span>
                        <span className="admin-entity-card-meta">
                          {formatMoney(cur, item.revenue)}
                        </span>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>

            {billsEnabled ? (
              <section className="panel">
                <div className="admin-panel-head">
                  <h2>Recent bills</h2>
                  {reportsEnabled ? (
                    <AdminActionLink
                      href="/admin/reports"
                      className="btn btn-ghost"
                      icon="reports"
                      label="Reports"
                      showLabel
                    />
                  ) : null}
                </div>
                {recent.length === 0 ? (
                  <AdminEmptyState
                    icon="reports"
                    title="No closed bills yet"
                    description="Recent closed invoices will show up here."
                  />
                ) : (
                  <ul className="dash-recent-list">
                    {recent.map((inv) => (
                      <li key={inv.id}>
                        <div>
                          <strong>{inv.number}</strong>
                          <span className="muted">
                            {" · "}
                            {formatDateTime(inv.closed_at || inv.created_at)}
                          </span>
                        </div>
                        <strong>
                          {formatMoney(inv.currency_code || cur, inv.total)}
                        </strong>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            ) : null}
          </div>

          {inventoryEnabled && (today.low_stock_count ?? 0) > 0 ? (
            <section className="panel" style={{ marginTop: "1rem" }}>
              <div className="admin-panel-head">
                <h2>Low stock watch</h2>
                <AdminActionLink
                  href="/admin/inventory"
                  className="btn btn-secondary"
                  icon="inventory"
                  label="Inventory"
                  showLabel
                />
              </div>
              <p className="muted" style={{ margin: 0 }}>
                {(today.low_stock_sample ?? []).join(" · ")}
                {(today.low_stock_count ?? 0) > (today.low_stock_sample?.length ?? 0)
                  ? ` · +${(today.low_stock_count ?? 0) - (today.low_stock_sample?.length ?? 0)} more`
                  : ""}
              </p>
            </section>
          ) : null}

          <section className="panel" style={{ marginTop: "1rem" }}>
            <h2>Quick links</h2>
            <div className="dash-quick-links">
              {menuEnabled ? (
                <AdminActionLink
                  href="/admin/menu"
                  className="btn btn-ghost"
                  icon="menu"
                  label="Menu"
                  showLabel
                />
              ) : null}
              {staffEnabled ? (
                <AdminActionLink
                  href="/admin/staff"
                  className="btn btn-ghost"
                  icon="team"
                  label="Staff"
                  showLabel
                />
              ) : null}
              {inventoryEnabled ? (
                <AdminActionLink
                  href="/admin/inventory"
                  className="btn btn-ghost"
                  icon="inventory"
                  label="Inventory"
                  showLabel
                />
              ) : null}
              {tablesEnabled ? (
                <AdminActionLink
                  href="/admin/tables"
                  className="btn btn-ghost"
                  icon="restaurant"
                  label="Tables"
                  showLabel
                />
              ) : null}
              {reportsEnabled ? (
                <AdminActionLink
                  href="/admin/reports"
                  className="btn btn-ghost"
                  icon="reports"
                  label="Reports"
                  showLabel
                />
              ) : null}
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
