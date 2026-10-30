"use client";

import "@/styles/activity.css";

import { useEffect, useRef, useState } from "react";

import { DateRangePicker } from "@/components/DateRangePicker";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminHeadingTools } from "@/components/admin/AdminHeadingTools";
import { AuditPager, AuditRow, NeedsLookCard } from "@/components/admin/AuditRow";
import { apiEnvelope, ApiError } from "@/lib/admin/api";
import {
  AUDIT_KINDS,
  isSingleDay,
  kindLabel,
  type AuditPlainRow,
  type AuditTabKind,
  type OpsActivityRow,
} from "@/lib/admin/auditRows";
import {
  ACTIVITY_PAGE_SIZE,
  rowTimeZone,
  activityApiQuery,
  activityFiltersFromSearch,
  activityMeta,
  activitySearch,
  needsLookHeading,
  type ActivityFilters,
  type ActivityMeta,
  type ActivityShopOption,
} from "@/lib/admin/opsActivity";
import { opsApi } from "@/lib/admin/opsShops";
import { isoDate, type RangePresetKey } from "@/lib/dateRange";

/** "No dates" means today on this API, so there is no "All dates" choice. */
const DATE_PRESETS: RangePresetKey[] = [
  "today",
  "yesterday",
  "this_week",
  "last_week",
  "last_7",
  "this_month",
  "last_month",
  "last_30",
];

type TabId = "" | AuditTabKind;

const TABS: { id: TabId; label: string }[] = [
  { id: "", label: "All" },
  ...AUDIT_KINDS.map((k) => ({ id: k as TabId, label: kindLabel(k) })),
];

const tabDomId = (id: TabId) => `act-tab-${id || "all"}`;

function today(): string {
  return isoDate(new Date());
}

export default function SuperadminActivityPage() {
  const [filters, setFilters] = useState<ActivityFilters | null>(null);
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState<OpsActivityRow[]>([]);
  const [meta, setMeta] = useState<ActivityMeta | null>(null);
  /** The shop the current `meta.staff` belongs to. */
  const [metaShop, setMetaShop] = useState("");
  const [shops, setShops] = useState<ActivityShopOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const seq = useRef(0);

  // Filters come from the link (Shops → a shop → Activity, a shared link, a refresh).
  useEffect(() => {
    setFilters(activityFiltersFromSearch(window.location.search, today()));
  }, []);

  useEffect(() => {
    if (!filters) return;
    const id = ++seq.current;
    setLoading(true);
    setError(null);
    apiEnvelope<OpsActivityRow[]>(`/ops/activity/?${activityApiQuery(filters, page)}`, opsApi)
      .then((res) => {
        if (id !== seq.current) return;
        const m = activityMeta(res.meta);
        setRows(Array.isArray(res.data) ? res.data : []);
        setMeta(m);
        setMetaShop(filters.shop);
        if (m.shops.length) setShops(m.shops);
      })
      .catch((err: unknown) => {
        if (id !== seq.current) return;
        setError(err instanceof ApiError ? err.message : "Something went wrong. Try again.");
      })
      .finally(() => {
        if (id === seq.current) setLoading(false);
      });
  }, [filters, page, retry]);

  function applyFilters(next: ActivityFilters) {
    setFilters(next);
    setPage(1);
    setOpenId(null);
    const url = new URL(window.location.href);
    url.search = activitySearch(next, today());
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }

  function goToPage(next: number) {
    setPage(next);
    setOpenId(null);
  }

  if (!filters) return null;

  const todayIso = today();
  const isToday = filters.from === todayIso && filters.to === todayIso;
  const showDay = !isSingleDay(filters.from, filters.to);
  const counts = meta?.counts ?? {};
  const staff = metaShop === filters.shop ? (meta?.staff ?? []) : [];
  const needs = meta?.needsLook ?? { count: 0, rows: [] };
  const shopOptions =
    filters.shop && !shops.some((s) => s.id === filters.shop)
      ? [...shops, { id: filters.shop, name: "This shop", slug: "", audit_visible: true }]
      : shops;
  const staffOptions =
    filters.actor && !staff.some((s) => s.id === filters.actor)
      ? [...staff, { id: filters.actor, name: "This person", role: "" }]
      : staff;

  function whoActivity(row: AuditPlainRow) {
    const shop = (row as OpsActivityRow).shop;
    if (!filters || !shop?.id || !row.actor) return;
    applyFilters({ ...filters, shop: shop.id, actor: row.actor.id });
  }

  const firstLoad = loading && !meta;

  return (
    <div className="act-page">
      <AdminHeadingTools>
        <div className="act-filters" role="group" aria-label="Filters">
          <label className="act-sel">
            <span>Shop:</span>
            <select
              value={filters.shop}
              onChange={(e) => applyFilters({ ...filters, shop: e.target.value, actor: "" })}
            >
              <option value="">All shops</option>
              {shopOptions.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                  {s.audit_visible ? "" : " (log off)"}
                </option>
              ))}
            </select>
          </label>
          <div className="act-dates">
            <DateRangePicker
              value={{ from: filters.from, to: filters.to }}
              presets={DATE_PRESETS}
              ariaLabel="Dates"
              onChange={(r) => {
                const from = r.from || r.to || today();
                applyFilters({ ...filters, from, to: r.to || from });
              }}
            />
          </div>
          {filters.shop ? (
            <label className="act-sel">
              <span>Staff:</span>
              <select
                value={filters.actor}
                onChange={(e) => applyFilters({ ...filters, actor: e.target.value })}
              >
                <option value="">Everyone</option>
                {staffOptions.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                    {s.role ? ` (${s.role})` : ""}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
        </div>
      </AdminHeadingTools>

      {error && !meta ? null : (
        <section className="act-look" aria-labelledby="act-look-head" aria-busy={firstLoad}>
          <h2 id="act-look-head" className="act-look-head">
            {needsLookHeading(needs.count, isToday)}
          </h2>
          {firstLoad ? (
            <ul className="act-alerts" aria-hidden="true">
              {[0, 1, 2, 3].map((i) => (
                <li key={i} className="act-alert is-placeholder" />
              ))}
            </ul>
          ) : needs.rows.length === 0 ? (
            <p className="act-look-none">
              Nothing to check {isToday ? "today" : "for these dates"}.
            </p>
          ) : (
            <>
              <ul className="act-alerts">
                {needs.rows.map((r) => (
                  <NeedsLookCard
                    key={r.id}
                    row={r}
                    currency={r.shop?.currency_code ?? ""}
                    timeZone={rowTimeZone(r)}
                    showDay={showDay}
                    shopName={r.shop?.name ?? "MeelMate"}
                  />
                ))}
              </ul>
              {needs.count > needs.rows.length ? (
                <p className="act-look-more">
                  Showing the newest {needs.rows.length} of {needs.count}.
                </p>
              ) : null}
            </>
          )}
        </section>
      )}

      <section className="act-box" aria-label="Activity list">
        <div className="act-tabs" role="tablist" aria-label="Kinds">
          {TABS.map((t) => {
            const selected = filters.kind === t.id;
            const count = t.id ? counts[t.id] : counts.all;
            return (
              <button
                key={t.id || "all"}
                type="button"
                role="tab"
                id={tabDomId(t.id)}
                aria-selected={selected}
                aria-controls="act-list"
                className={`act-tab${selected ? " is-on" : ""}`}
                onClick={() => {
                  if (!selected) applyFilters({ ...filters, kind: t.id });
                }}
              >
                {t.label}
                {typeof count === "number" ? <small>{count}</small> : null}
              </button>
            );
          })}
        </div>
        <div
          id="act-list"
          role="tabpanel"
          aria-labelledby={tabDomId(filters.kind)}
          aria-busy={loading}
        >
          {error ? (
            <div className="act-error" role="alert">
              <p>
                <strong>Could not load the activity.</strong> {error}
              </p>
              <button type="button" className="btn btn-ghost" onClick={() => setRetry((n) => n + 1)}>
                Try again
              </button>
            </div>
          ) : loading ? (
            <div className="act-skeleton" role="status">
              <span className="act-sr">Loading activity…</span>
              {Array.from({ length: 6 }, (_, i) => (
                <span key={i} className="act-skeleton-row" aria-hidden="true" />
              ))}
            </div>
          ) : rows.length === 0 ? (
            <AdminEmptyState
              icon="eye"
              title="Nothing here"
              description={
                filters.kind === "orders"
                  ? "No orders or KOTs for these filters."
                  : filters.kind
                    ? `No ${kindLabel(filters.kind).toLowerCase()} entries for these filters.`
                    : "No activity for these filters. Orders and KOTs are under their own tab."
              }
            />
          ) : (
            <ul className="act-rows">
              {rows.map((r) => (
                <AuditRow
                  key={r.id}
                  row={r}
                  currency={r.shop?.currency_code ?? ""}
                  timeZone={rowTimeZone(r)}
                  showDay={showDay}
                  open={openId === r.id}
                  onToggle={(id) => setOpenId((cur) => (cur === id ? null : id))}
                  shop={r.shop}
                  technical={r.technical}
                  onWhoActivity={r.shop ? whoActivity : undefined}
                />
              ))}
            </ul>
          )}
        </div>
      </section>

      {meta && !error ? (
        <AuditPager
          page={page}
          pageSize={meta.pageSize || ACTIVITY_PAGE_SIZE}
          total={meta.total}
          disabled={loading}
          onPage={goToPage}
        />
      ) : null}
    </div>
  );
}
