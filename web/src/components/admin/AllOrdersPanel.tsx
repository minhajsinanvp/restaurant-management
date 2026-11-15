"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";

import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { AdminIcon, type AdminIconName } from "@/components/admin/AdminIcon";
import { AdminListSkeleton } from "@/components/admin/AdminListSkeleton";
import { DateRangePicker } from "@/components/DateRangePicker";
import { api, apiEnvelope, ApiError } from "@/lib/admin/api";
import { formatMoney } from "@/lib/admin/dayReport";
import { openOrderPlace } from "@/lib/admin/openOrdersList";
import {
  cardItems,
  hasNarrowingFilter,
  itemCountText,
  itemText,
  KIND_CHIPS,
  moreItemsText,
  noBillText,
  orderBillHref,
  orderPill,
  ORDERS_PAGE,
  ordersCountText,
  ordersQuery,
  ordersWaiterOptions,
  orderSubLine,
  orderTags,
  readOrdersMeta,
  STATE_CHIPS,
  summaryTiles,
  type OrderHistoryRow,
  type OrderKind,
  type OrdersFilters,
  type OrdersMeta,
  type OrdersStaffOption,
  type OrderState,
} from "@/lib/admin/ordersHistory";
import type { DateRange, RangePresetKey } from "@/lib/dateRange";
import { businessTodayDate, businessTodayYmd } from "@/lib/datetime";
import { NOT_RECORDED_LABEL } from "@/lib/staffRef";
import { useOnline } from "@/lib/ui/useOnline";

/** Quick ranges: a list of orders always has dates (no "All dates"). */
const ORDER_RANGES: RangePresetKey[] = ["today", "yesterday", "this_week", "last_7", "this_month", "last_month"];

const SUMMARY_ICONS: Record<string, AdminIconName> = {
  paid: "cash",
  average: "reports",
  "to-pay": "activity",
  kitchen: "restaurant",
};

/** `.admin-status` pill colours per state tone (workspace.css). */
const PILL_STATUS: Record<string, string | undefined> = {
  ok: undefined,
  warn: "low",
  bad: "off",
  neutral: "neutral",
};

function todayRange(): DateRange {
  const t = businessTodayYmd(); // business-day.md: at 00:30 "today" is still last night
  return { from: t, to: t };
}

/**
 * Admin → Orders → All orders (reporting.md § Orders history): every order of the period as a
 * card — what was ordered, how it was paid, how long it took and what went wrong. Filters: dates
 * (today first), waiter, state chips with counts, kind chips; a summary strip; Load more.
 * A card with a bill opens it in Bills & refunds (`billLinks`).
 */
export function AllOrdersPanel({ enabled, billLinks = true }: { enabled: boolean; billLinks?: boolean }) {
  const router = useRouter();
  const online = useOnline();
  const datesId = useId();
  const waiterId = useId();
  const [range, setRange] = useState<DateRange>(todayRange);
  const [state, setState] = useState<OrderState | "">("");
  const [kind, setKind] = useState<OrderKind | "">("");
  const [takenBy, setTakenBy] = useState("");
  const [staff, setStaff] = useState<OrdersStaffOption[] | null>(null);
  const [rows, setRows] = useState<OrderHistoryRow[]>([]);
  const [meta, setMeta] = useState<OrdersMeta | null>(null);
  const [hasMore, setHasMore] = useState(false);
  /** The page being fetched (0 = first page, after a filter change), or null. */
  const [loadingAt, setLoadingAt] = useState<number | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [now, setNow] = useState(() => new Date());
  const reqId = useRef(0);
  /** Offset of the last request, so Try again repeats it (first page or Load more). */
  const lastOffset = useRef(0);

  const filters: OrdersFilters = useMemo(
    () => ({ from: range.from, to: range.to, state, kind, takenBy }),
    [range.from, range.to, state, kind, takenBy],
  );

  const load = useCallback(
    async (offset: number) => {
      const my = ++reqId.current;
      lastOffset.current = offset;
      setLoadingAt(offset);
      setError(null);
      try {
        const res = await apiEnvelope<OrderHistoryRow[]>(`/reporting/orders/?${ordersQuery(filters, offset)}`);
        if (my !== reqId.current) return;
        const data = Array.isArray(res.data) ? res.data : [];
        const next = readOrdersMeta(res.meta);
        const total = offset + data.length;
        setRows((prev) => (offset === 0 ? data : [...prev, ...data]));
        if (next) setMeta(next);
        else if (offset === 0) setMeta(null);
        setHasMore(next ? total < next.count : data.length >= ORDERS_PAGE);
        setNow(new Date());
        setOffline(false);
      } catch (err) {
        if (my !== reqId.current) return;
        if (err instanceof ApiError && err.status === 401) {
          router.replace("/admin/login");
          return;
        }
        if (err instanceof ApiError && err.status === 0) setOffline(true);
        // A failed first page clears the old cards: they belonged to other filters.
        if (offset === 0) {
          setRows([]);
          setMeta(null);
          setHasMore(false);
        }
        setError(err instanceof Error ? err.message : "Could not load orders");
      } finally {
        if (my === reqId.current) {
          setLoadingAt(null);
          setLoaded(true);
        }
      }
    },
    [filters, router],
  );

  // Any filter change loads the first page again.
  useEffect(() => {
    if (enabled) void load(0);
  }, [enabled, load]);

  // The Waiter select: hidden when the staff list can't be read.
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    api<OrdersStaffOption[]>("/staff/")
      .then((list) => {
        if (!cancelled) setStaff(Array.isArray(list) ? ordersWaiterOptions(list) : null);
      })
      .catch(() => {
        if (!cancelled) setStaff(null);
      });
    return () => {
      cancelled = true;
    };
  }, [enabled]);

  // "Unpaid · 2 h" keeps moving without a reload.
  useEffect(() => {
    const t = window.setInterval(() => setNow(new Date()), 60000);
    return () => window.clearInterval(t);
  }, []);

  const multiDay = (meta?.date_from || range.from) !== (meta?.date_to || range.to);
  const tiles = summaryTiles(meta?.summary ?? null, rows[0]?.currency_code);
  const loading = loadingAt !== null;
  // Grey rows until the first answer (no "No orders" flash before it).
  const firstLoad = rows.length === 0 && !error && (loading || !loaded);
  // A filter change keeps the old cards (dimmed) until the new ones arrive; Load more doesn't dim.
  const reloading = loadingAt === 0 && rows.length > 0;
  const narrowed = hasNarrowingFilter(filters);

  return (
    <section className="orders-history" aria-label="All orders" aria-busy={loading}>
      <div className="orders-toolbar">
        <div className="orders-field orders-field--dates">
          <span className="orders-field-label" id={datesId}>
            Dates
          </span>
          <DateRangePicker
            value={range}
            presets={ORDER_RANGES}
            labelledBy={datesId}
            getToday={businessTodayDate}
            onChange={(r) => setRange(r.from ? { from: r.from, to: r.to || r.from } : todayRange())}
          />
        </div>
        {staff ? (
          <div className="orders-field orders-field--waiter">
            <label className="orders-field-label" htmlFor={waiterId}>
              Waiter
            </label>
            <select id={waiterId} value={takenBy} onChange={(e) => setTakenBy(e.target.value)}>
              <option value="">All</option>
              {staff.map((u) => (
                <option key={u.id} value={u.id}>
                  {`${u.username}${u.is_active === false ? " (inactive)" : ""}`}
                </option>
              ))}
              <option value="none">{NOT_RECORDED_LABEL}</option>
            </select>
          </div>
        ) : null}
      </div>

      <div className="orders-chips">
        <div className="orders-chip-group" role="group" aria-label="Order state">
          {STATE_CHIPS.map((c) => {
            const on = state === c.value;
            return (
              <button
                key={c.value || "all"}
                type="button"
                className={`orders-chip${on ? " is-on" : ""}`}
                aria-pressed={on}
                onClick={() => setState(c.value)}
              >
                <span>{c.label}</span>
                {meta ? <span className="orders-chip-count">{meta.counts[c.count]}</span> : null}
              </button>
            );
          })}
        </div>
        <div className="orders-chip-group" role="group" aria-label="Order type">
          {KIND_CHIPS.map((c) => {
            const on = kind === c.value;
            return (
              <button
                key={c.value}
                type="button"
                className={`orders-chip${on ? " is-on" : ""}`}
                aria-pressed={on}
                onClick={() => setKind((k) => (k === c.value ? "" : c.value))}
              >
                {c.label}
              </button>
            );
          })}
        </div>
      </div>

      {offline || !online ? (
        <p className="orders-banner" role="status">
          You&rsquo;re offline. Orders need a connection{rows.length ? "; these are the last ones loaded." : "."}
        </p>
      ) : null}
      {error ? (
        <div className="error orders-error" role="alert">
          <span>{error}</span>
          <button type="button" className="btn btn-ghost" disabled={loading} onClick={() => void load(lastOffset.current)}>
            Try again
          </button>
        </div>
      ) : null}

      <ul className="dash-metric-grid orders-summary" aria-label="Summary">
        {tiles.map((t) => (
          <li key={t.key} className="dash-metric-card" data-tile={t.key}>
            <div className="dash-metric-top">
              <span className="dash-metric-icon" aria-hidden="true">
                <AdminIcon name={SUMMARY_ICONS[t.key] ?? "reports"} />
              </span>
              <span className="dash-metric-label">{t.label}</span>
            </div>
            <strong className="dash-metric-value">{t.value}</strong>
            {t.hint ? <span className="dash-metric-hint">{t.hint}</span> : null}
          </li>
        ))}
      </ul>

      <p className="orders-count" role="status">
        {loaded && meta && !error ? ordersCountText(rows.length, meta.count) : ""}
      </p>

      {firstLoad ? (
        <AdminListSkeleton rows={4} label="Loading orders…" />
      ) : loaded && !loading && !error && rows.length === 0 ? (
        <AdminEmptyState
          icon="menu"
          title={narrowed ? "No orders match these filters" : "No orders on these dates"}
          description={
            narrowed
              ? "Try another state, type or waiter, or pick other dates."
              : "Orders taken on the POS show here. Pick other dates to see earlier days."
          }
        />
      ) : rows.length ? (
        <ul className={`orders-grid${reloading ? " is-loading" : ""}`}>
          {rows.map((row) => (
            <li key={row.id}>
              <OrderCard row={row} now={now} multiDay={multiDay} billLinks={billLinks} />
            </li>
          ))}
        </ul>
      ) : null}

      {hasMore && rows.length ? (
        <div className="orders-more">
          <button type="button" className="btn btn-ghost" disabled={loading} onClick={() => void load(rows.length)}>
            {loadingAt !== null && loadingAt > 0 ? "Loading…" : "Load more"}
          </button>
        </div>
      ) : null}
    </section>
  );
}

function OrderCard({
  row,
  now,
  multiDay,
  billLinks,
}: {
  row: OrderHistoryRow;
  now: Date;
  multiDay: boolean;
  billLinks: boolean;
}) {
  const detailsId = useId();
  const place = openOrderPlace(row);
  const pill = orderPill(row, now);
  const tags = orderTags(row);
  const { items, more } = cardItems(row);
  const noBill = noBillText(row);
  const href = billLinks ? orderBillHref(row) : null;
  const cancelled = row.state === "cancelled";

  const body = (
    <>
      <div className="orders-card-top">
        <strong className="orders-card-place">{place}</strong>
        <span className="admin-status orders-pill" data-status={PILL_STATUS[pill.tone]}>
          {pill.text}
        </span>
      </div>
      <div id={detailsId} className="orders-card-body">
        <p className="orders-card-sub">{orderSubLine(row, place, multiDay)}</p>
        {items.length || more ? (
          <p className="orders-card-items">
            {items.map((i, idx) => (
              <span key={idx}>
                {idx ? ", " : ""}
                {itemText(i)}
                {i.modifiers?.length ? <span className="orders-card-mods"> ({i.modifiers.join(", ")})</span> : null}
              </span>
            ))}
            {more > 0 ? <span className="orders-card-more">{`${items.length ? ", " : ""}${moreItemsText(more)}`}</span> : null}
          </p>
        ) : null}
        <p className="orders-card-total">
          <span>{itemCountText(row.quantity)}</span>
          {cancelled ? (
            <s className="orders-card-lost">
              <span className="orders-sr">Not collected: </span>
              {formatMoney(row.currency_code, row.total)}
            </s>
          ) : (
            <strong>{formatMoney(row.currency_code, row.total)}</strong>
          )}
        </p>
        {tags.length ? (
          <ul className="orders-tags">
            {tags.map((t) => (
              <li key={t.key} className="orders-tag" data-tone={t.tone}>
                {t.text}
              </li>
            ))}
          </ul>
        ) : null}
        {noBill ? <p className="orders-card-nobill">{noBill}</p> : null}
      </div>
    </>
  );

  if (href) {
    return (
      <Link
        href={href}
        className="orders-card is-link"
        data-state={row.state}
        aria-label={`${place}, ${pill.text}`}
        aria-describedby={detailsId}
      >
        {body}
      </Link>
    );
  }
  return (
    <article className="orders-card" data-state={row.state} aria-label={`${place}, ${pill.text}`}>
      {body}
    </article>
  );
}
