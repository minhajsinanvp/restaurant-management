"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { ConfirmModal } from "@/components/superadmin/ConfirmModal";
import { SuperAdminGuard } from "@/components/superadmin/SuperAdminGuard";
import { SuperadminPrintersPanel } from "@/components/superadmin/SuperadminPrintersPanel";
import {
  Restaurant,
  RestaurantOverview,
  superadminFetch,
} from "@/lib/superadmin-api";
import "@/styles/inspect-view.css";

type PrinterOption = {
  id: string;
  name: string;
  purpose: string;
  host: string;
};

type ShopPrintSettings = {
  kot_printer: string | null;
  bill_printer: string | null;
  staff_bill_printer: string | null;
  print_fallback_enabled: boolean;
  print_fallback_to_cashier: boolean;
  staff_can_print_bill: boolean;
  idle_lock_minutes: number;
  paper_width_mm: number;
  printer_heartbeat_seconds: number;
  invoice_prefix: string;
  fy_start_month: number;
  cash_rounding: string;
  kitchen_alert_minutes: number;
  available_printers?: PrinterOption[];
};

function fmtMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

function fmtMins(m: number | null) {
  if (m == null) return "—";
  if (m < 60) return `${m}m`;
  return `${Math.floor(m / 60)}h ${Math.round(m % 60)}m`;
}

function fmtWhen(iso: string) {
  return new Date(iso).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}

function fmtDate(iso: string) {
  return new Date(iso).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function revenueTrend(today: number, yesterday: number) {
  if (today === 0 && yesterday === 0) {
    return { direction: "flat" as const, text: "No revenue yet", detail: "" };
  }
  if (yesterday === 0) {
    return { direction: "up" as const, text: "First revenue today", detail: "" };
  }
  const pct = ((today - yesterday) / yesterday) * 100;
  const diff = today - yesterday;
  if (Math.abs(pct) < 1) {
    return {
      direction: "flat" as const,
      text: "Same as yesterday",
      detail: fmtMoney(today),
    };
  }
  const arrow = pct > 0 ? "↑" : "↓";
  const detail =
    diff >= 0
      ? `${fmtMoney(diff)} more than yesterday`
      : `${fmtMoney(Math.abs(diff))} less than yesterday`;
  return {
    direction: pct > 0 ? ("up" as const) : ("down" as const),
    text: `${arrow} ${Math.abs(Math.round(pct))}% vs yesterday`,
    detail,
  };
}

function orderStatusClass(status: string) {
  if (status === "PAID") return "iv-status iv-status-paid";
  if (["OPEN", "SENT", "READY", "TAKEN", "SERVED"].includes(status)) return "iv-status iv-status-open";
  return "iv-status iv-status-other";
}

export default function RestaurantInspectPage() {
  const params = useParams();
  const id = params.id as string;
  const [restaurant, setRestaurant] = useState<Restaurant | null>(null);
  const [overview, setOverview] = useState<RestaurantOverview | null>(null);
  const [printSettings, setPrintSettings] = useState<ShopPrintSettings | null>(null);
  const [printSaving, setPrintSaving] = useState(false);
  const [printMsg, setPrintMsg] = useState("");
  const [editMode, setEditMode] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirmEnable, setConfirmEnable] = useState(false);
  const [pendingActive, setPendingActive] = useState<boolean | null>(null);
  const [error, setError] = useState("");

  async function load() {
    const [r, o, s] = await Promise.all([
      superadminFetch<Restaurant>(`/superadmin/restaurants/${id}/`),
      superadminFetch<RestaurantOverview>(`/superadmin/restaurants/${id}/overview/`),
      superadminFetch<ShopPrintSettings>(`/superadmin/restaurants/${id}/settings/`).catch(
        () => null,
      ),
    ]);
    setRestaurant(r);
    setOverview(o);
    if (s) {
      setPrintSettings({
        kot_printer: s.kot_printer ?? null,
        bill_printer: s.bill_printer ?? null,
        staff_bill_printer: s.staff_bill_printer ?? null,
        print_fallback_enabled: s.print_fallback_enabled ?? true,
        print_fallback_to_cashier: s.print_fallback_to_cashier ?? true,
        staff_can_print_bill: Boolean(s.staff_can_print_bill),
        idle_lock_minutes: s.idle_lock_minutes ?? 10,
        paper_width_mm: s.paper_width_mm ?? 80,
        printer_heartbeat_seconds: s.printer_heartbeat_seconds ?? 30,
        invoice_prefix: s.invoice_prefix || "",
        fy_start_month: s.fy_start_month ?? 4,
        cash_rounding: s.cash_rounding || "nearest_1",
        kitchen_alert_minutes: s.kitchen_alert_minutes ?? 15,
        available_printers: s.available_printers || [],
      });
    }
  }

  useEffect(() => {
    load();
  }, [id]);

  async function savePrintSettings(e: FormEvent) {
    e.preventDefault();
    if (!printSettings || !editMode) return;
    setPrintSaving(true);
    setPrintMsg("");
    setError("");
    try {
      const updated = await superadminFetch<ShopPrintSettings>(
        `/superadmin/restaurants/${id}/settings/`,
        {
          method: "PATCH",
          body: JSON.stringify({
            kot_printer: printSettings.kot_printer || null,
            bill_printer: printSettings.bill_printer || null,
            staff_bill_printer: printSettings.staff_bill_printer || null,
            print_fallback_enabled: printSettings.print_fallback_enabled,
            print_fallback_to_cashier: printSettings.print_fallback_to_cashier,
            staff_can_print_bill: printSettings.staff_can_print_bill,
            idle_lock_minutes: printSettings.idle_lock_minutes,
            paper_width_mm: printSettings.paper_width_mm,
            printer_heartbeat_seconds: printSettings.printer_heartbeat_seconds,
            invoice_prefix: printSettings.invoice_prefix,
            fy_start_month: printSettings.fy_start_month,
            cash_rounding: printSettings.cash_rounding,
            kitchen_alert_minutes: printSettings.kitchen_alert_minutes,
          }),
        },
      );
      setPrintSettings({
        kot_printer: updated.kot_printer ?? null,
        bill_printer: updated.bill_printer ?? null,
        staff_bill_printer: updated.staff_bill_printer ?? null,
        print_fallback_enabled: updated.print_fallback_enabled ?? true,
        print_fallback_to_cashier: updated.print_fallback_to_cashier ?? true,
        staff_can_print_bill: Boolean(updated.staff_can_print_bill),
        idle_lock_minutes: updated.idle_lock_minutes ?? 10,
        paper_width_mm: updated.paper_width_mm ?? 80,
        printer_heartbeat_seconds: updated.printer_heartbeat_seconds ?? 30,
        invoice_prefix: updated.invoice_prefix || "",
        fy_start_month: updated.fy_start_month ?? 4,
        cash_rounding: updated.cash_rounding || "nearest_1",
        kitchen_alert_minutes: updated.kitchen_alert_minutes ?? 15,
        available_printers: updated.available_printers || printSettings.available_printers,
      });
      setPrintMsg("Shop tech settings saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save print settings");
    } finally {
      setPrintSaving(false);
    }
  }
  function requestStatusChange(active: boolean) {
    if (!editMode) return;
    setPendingActive(active);
    setConfirmOpen(true);
  }

  async function applyStatusChange() {
    if (pendingActive == null) return;
    setError("");
    try {
      await superadminFetch(`/superadmin/restaurants/${id}/`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: pendingActive }),
      });
      setConfirmOpen(false);
      setPendingActive(null);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update restaurant");
      setConfirmOpen(false);
    }
  }

  const maxDayOrders = Math.max(...(overview?.orders_by_day.map((d) => d.orders) ?? [1]), 1);
  const trend = overview
    ? revenueTrend(overview.revenue.today, overview.revenue.yesterday)
    : null;

  return (
    <SuperAdminGuard>
      <div className="inspect-view">
        <header className="iv-header">
          <Link className="iv-back" href="/superadmin">
            <span className="material-symbols-outlined">arrow_back</span>
            All accounts
          </Link>
          <div className="iv-header-main">
            <div className="iv-title-block">
              <h1>{restaurant?.name ?? "Loading…"}</h1>
              {restaurant && <span className="iv-slug">{restaurant.slug}</span>}
              {restaurant && (
                <div className="iv-meta">
                  <span className="iv-meta-item">
                    <span className="material-symbols-outlined" aria-hidden="true">calendar_today</span>
                    Joined {fmtDate(restaurant.created_at)}
                  </span>
                  {restaurant.admin_username ? (
                    <span className="iv-meta-item">
                      <span className="material-symbols-outlined" aria-hidden="true">person</span>
                      {restaurant.admin_username}
                    </span>
                  ) : null}
                  {restaurant.phone ? (
                    <span className="iv-meta-item">
                      <span className="material-symbols-outlined" aria-hidden="true">call</span>
                      {restaurant.phone}
                    </span>
                  ) : null}
                  {restaurant.address ? (
                    <span className="iv-meta-item">
                      <span className="material-symbols-outlined" aria-hidden="true">location_on</span>
                      {restaurant.address}
                    </span>
                  ) : null}
                  <span className="iv-meta-item">
                    <span className="material-symbols-outlined" aria-hidden="true">receipt_long</span>
                    {restaurant.order_count.toLocaleString("en-IN")} orders all time
                  </span>
                </div>
              )}
            </div>
            <div className="iv-header-actions">
              <span className="iv-pill iv-pill-readonly">Read-only inspect</span>
              {restaurant && (
                <span className={`iv-pill ${restaurant.is_active ? "iv-pill-active" : "iv-pill-suspended"}`}>
                  {restaurant.is_active ? "Active" : "Suspended"}
                </span>
              )}
              <Link className="iv-btn iv-btn-ghost" href={`/superadmin/restaurants/${id}/logs`}>
                <span className="material-symbols-outlined" aria-hidden="true">history</span>
                Audit logs
              </Link>
              {editMode && restaurant && (
                <button
                  type="button"
                  className={`iv-btn ${restaurant.is_active ? "iv-btn-danger" : "iv-btn-accent"}`}
                  onClick={() => requestStatusChange(!restaurant.is_active)}
                >
                  {restaurant.is_active ? "Suspend" : "Activate"}
                </button>
              )}
            </div>
          </div>
        </header>

        <div className={`iv-notice${editMode ? " is-editing" : ""}`}>
          <span>
            {editMode ? (
              <><strong>Actions enabled.</strong> Confirm before changing restaurant status.</>
            ) : (
              <>Inspect how this account uses MeelMate — revenue, orders, menu, and staff. You cannot edit their data from here.</>
            )}
          </span>
          <label className="iv-toggle">
            <input
              type="checkbox"
              checked={editMode}
              onChange={(e) => {
                if (e.target.checked) setConfirmEnable(true);
                else setEditMode(false);
              }}
            />
            Enable actions
          </label>
        </div>

        {error ? <p className="iv-error">{error}</p> : null}

        {!overview ? (
          <p className="iv-loading">Loading restaurant overview…</p>
        ) : (
          <>
            <div className="iv-kpi-main">
              <div className="iv-card iv-card-hero">
                <div className="iv-card-label">Revenue today</div>
                <div className="iv-card-value">{fmtMoney(overview.revenue.today)}</div>
                <div className={`iv-trend iv-trend-${trend!.direction}`}>
                  {trend!.text}
                  {trend!.detail ? <span className="iv-trend-detail">{trend!.detail}</span> : null}
                </div>
                <div className="iv-card-sub">
                  <strong>{overview.orders_paid.today}</strong> paid today ·{" "}
                  {fmtMoney(overview.revenue.yesterday)} yesterday
                </div>
              </div>
              <div className="iv-card">
                <div className="iv-card-label">Orders today</div>
                <div className="iv-card-value">{overview.counts.orders_today}</div>
                <div className="iv-card-sub">
                  <strong>{overview.counts.orders_open}</strong> open now ·{" "}
                  <strong>{overview.counts.orders_total}</strong> all time
                </div>
              </div>
              <div className="iv-card">
                <div className="iv-card-label">Last 7 days</div>
                <div className="iv-card-value">{fmtMoney(overview.revenue.last_7_days)}</div>
                <div className="iv-card-sub">
                  <strong>{overview.orders_paid.last_7_days}</strong> paid orders
                </div>
              </div>
              <div className="iv-card">
                <div className="iv-card-label">Avg order time</div>
                <div className="iv-card-value">{fmtMins(overview.avg_order_minutes)}</div>
                <div className="iv-card-sub">Paid orders, last 30 days</div>
              </div>
              <div className="iv-card iv-card-setup">
                <div className="iv-card-label">Setup</div>
                <ul className="iv-setup-list">
                  <li>
                    <span>Menu</span>
                    <strong>
                      {overview.counts.menu_items_available}/{overview.counts.menu_items} available
                    </strong>
                  </li>
                  <li>
                    <span>Categories</span>
                    <strong>{overview.counts.categories}</strong>
                  </li>
                  <li>
                    <span>Staff</span>
                    <strong>
                      {overview.counts.staff_active}/{overview.counts.staff} active
                    </strong>
                  </li>
                  <li>
                    <span>Tables</span>
                    <strong>{overview.counts.tables}</strong>
                  </li>
                </ul>
              </div>
            </div>

            <div className="iv-grid">
              <section className="iv-section">
                <div className="iv-section-head">
                  <span className="iv-section-title">Activity — last 7 days</span>
                  <span className="iv-section-count">orders / day</span>
                </div>
                <div className="iv-activity">
                  <div className="iv-activity-head">
                    <span>Day</span>
                    <span>Volume</span>
                    <span>Orders</span>
                    <span>Revenue</span>
                  </div>
                  {overview.orders_by_day.map((d) => (
                    <div key={d.date} className="iv-activity-row">
                      <span className="iv-activity-day">
                        {new Date(d.date).toLocaleDateString("en-IN", { weekday: "short" })}
                      </span>
                      <div className="iv-activity-bar">
                        <div
                          className="iv-activity-fill"
                          style={{ width: `${Math.max(6, (d.orders / maxDayOrders) * 100)}%` }}
                        />
                      </div>
                      <span className="iv-activity-count">{d.orders}</span>
                      <span className="iv-activity-rev">{fmtMoney(d.revenue)}</span>
                    </div>
                  ))}
                </div>
              </section>

              <section className="iv-section">
                <div className="iv-section-head">
                  <span className="iv-section-title">Recent orders</span>
                  <span className="iv-section-count">{overview.recent_orders.length} shown</span>
                </div>
                {overview.recent_orders.length === 0 ? (
                  <div className="iv-empty">
                    <strong>No orders yet</strong>
                    This restaurant has not placed any orders through MeelMate.
                  </div>
                ) : (
                  <div className="iv-table-wrap">
                    <table className="iv-table">
                      <thead>
                        <tr>
                          <th>Table</th>
                          <th>Status</th>
                          <th>Total</th>
                          <th>Time</th>
                        </tr>
                      </thead>
                      <tbody>
                        {overview.recent_orders.map((o) => (
                          <tr key={o.id}>
                            <td className="iv-td-strong">{o.table}</td>
                            <td><span className={orderStatusClass(o.status)}>{o.status}</span></td>
                            <td className="iv-mono iv-amount">{fmtMoney(o.total)}</td>
                            <td>{fmtWhen(o.placed_at)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </div>

            <div className="iv-grid">
              <section className="iv-section" style={{ gridColumn: "1 / -1" }}>
                <div className="iv-section-head">
                  <span className="iv-section-title">Platform / tech setup</span>
                  <span className="iv-section-count">
                    {editMode ? "editable" : "enable actions to edit"}
                  </span>
                </div>
                {!printSettings ? (
                  <div className="iv-empty">
                    <strong>No settings</strong>
                    Could not load restaurant settings.
                  </div>
                ) : (
                  <form onSubmit={savePrintSettings} className="iv-tech-form">
                    <p className="iv-card-sub">
                      Technical defaults for this shop. Shop admin does not edit these.
                    </p>

                    <div className="iv-tech-grid">
                      <label className="iv-tech-field iv-tech-sm">
                        <span>Idle lock (min)</span>
                        <input
                          type="number"
                          min={1}
                          disabled={!editMode}
                          value={printSettings.idle_lock_minutes}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              idle_lock_minutes: Math.max(1, Number(e.target.value) || 10),
                            })
                          }
                        />
                      </label>
                      <label className="iv-tech-field iv-tech-sm">
                        <span>Paper (mm)</span>
                        <select
                          disabled={!editMode}
                          value={printSettings.paper_width_mm}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              paper_width_mm: Number(e.target.value),
                            })
                          }
                        >
                          <option value={58}>58</option>
                          <option value={80}>80</option>
                        </select>
                      </label>
                      <label className="iv-tech-field iv-tech-sm">
                        <span>Heartbeat (sec)</span>
                        <input
                          type="number"
                          min={5}
                          disabled={!editMode}
                          value={printSettings.printer_heartbeat_seconds}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              printer_heartbeat_seconds: Math.max(
                                5,
                                Number(e.target.value) || 30,
                              ),
                            })
                          }
                        />
                      </label>
                      <label className="iv-tech-field iv-tech-sm">
                        <span>Invoice prefix</span>
                        <input
                          disabled={!editMode}
                          value={printSettings.invoice_prefix}
                          maxLength={16}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              invoice_prefix: e.target.value,
                            })
                          }
                          placeholder="BDC"
                        />
                      </label>
                      <label className="iv-tech-field iv-tech-sm">
                        <span>FY start month</span>
                        <input
                          type="number"
                          min={1}
                          max={12}
                          disabled={!editMode}
                          value={printSettings.fy_start_month}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              fy_start_month: Math.min(
                                12,
                                Math.max(1, Number(e.target.value) || 4),
                              ),
                            })
                          }
                        />
                      </label>
                      <label className="iv-tech-field iv-tech-sm">
                        <span>Cash rounding</span>
                        <select
                          disabled={!editMode}
                          value={printSettings.cash_rounding}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              cash_rounding: e.target.value,
                            })
                          }
                        >
                          <option value="none">None</option>
                          <option value="nearest_0_5">₹0.50</option>
                          <option value="nearest_1">₹1</option>
                        </select>
                      </label>
                      <label className="iv-tech-field iv-tech-sm">
                        <span>Kitchen alert (min)</span>
                        <input
                          type="number"
                          min={1}
                          disabled={!editMode}
                          value={printSettings.kitchen_alert_minutes}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              kitchen_alert_minutes: Math.max(
                                1,
                                Number(e.target.value) || 15,
                              ),
                            })
                          }
                        />
                      </label>
                    </div>

                    <div className="iv-tech-grid iv-tech-grid-print">
                      <label className="iv-tech-field">
                        <span>Staff / KOT printer</span>
                        <select
                          disabled={!editMode}
                          value={printSettings.kot_printer || ""}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              kot_printer: e.target.value || null,
                            })
                          }
                        >
                          <option value="">Auto (station / kitchen)</option>
                          {(printSettings.available_printers || []).map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="iv-tech-field">
                        <span>Cashier / bill printer</span>
                        <select
                          disabled={!editMode}
                          value={printSettings.bill_printer || ""}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              bill_printer: e.target.value || null,
                            })
                          }
                        >
                          <option value="">Auto (CASHIER purpose)</option>
                          {(printSettings.available_printers || []).map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="iv-tech-field">
                        <span>Staff bill printer</span>
                        <select
                          disabled={!editMode || !printSettings.staff_can_print_bill}
                          value={printSettings.staff_bill_printer || ""}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              staff_bill_printer: e.target.value || null,
                            })
                          }
                        >
                          <option value="">Same as cashier / bill</option>
                          {(printSettings.available_printers || []).map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>

                    <div className="iv-tech-toggles">
                      <label className="iv-check">
                        <input
                          type="checkbox"
                          disabled={!editMode}
                          checked={printSettings.print_fallback_enabled}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              print_fallback_enabled: e.target.checked,
                            })
                          }
                        />
                        <span>Fallback if primary offline</span>
                      </label>
                      <label className="iv-check">
                        <input
                          type="checkbox"
                          disabled={!editMode || !printSettings.print_fallback_enabled}
                          checked={printSettings.print_fallback_to_cashier}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              print_fallback_to_cashier: e.target.checked,
                            })
                          }
                        />
                        <span>KOT may use cashier printer</span>
                      </label>
                      <label className="iv-check">
                        <input
                          type="checkbox"
                          disabled={!editMode}
                          checked={printSettings.staff_can_print_bill}
                          onChange={(e) =>
                            setPrintSettings({
                              ...printSettings,
                              staff_can_print_bill: e.target.checked,
                            })
                          }
                        />
                        <span>Staff can print bill</span>
                      </label>
                    </div>

                    {printMsg ? <p className="iv-card-sub">{printMsg}</p> : null}
                    {editMode ? (
                      <button
                        type="submit"
                        className="iv-btn iv-btn-accent"
                        disabled={printSaving}
                      >
                        {printSaving ? "Saving…" : "Save tech settings"}
                      </button>
                    ) : null}
                  </form>
                )}
              </section>
            </div>

            <div className="iv-grid">
              <SuperadminPrintersPanel
                restaurantId={id}
                editMode={editMode}
                onChanged={() => load()}
              />
            </div>

            <div className="iv-grid">
              <section className="iv-section">
                <div className="iv-section-head">
                  <span className="iv-section-title">Menu</span>
                  <span className="iv-section-count">{overview.menu_items.length} recent</span>
                </div>
                {overview.menu_items.length === 0 ? (
                  <div className="iv-empty">
                    <strong>No menu items</strong>
                    They have not added anything to their menu yet.
                  </div>
                ) : (
                  <div className="iv-table-wrap">
                    <table className="iv-table">
                      <thead>
                        <tr>
                          <th>Item</th>
                          <th>Category</th>
                          <th>Price</th>
                          <th>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {overview.menu_items.map((m) => (
                          <tr key={m.id}>
                            <td className="iv-td-strong">{m.name}</td>
                            <td>{m.category_name}</td>
                            <td className="iv-mono iv-price">{fmtMoney(m.price)}</td>
                            <td>
                              <span className={m.available ? "iv-status iv-status-paid" : "iv-status iv-status-off"}>
                                {m.available ? "On" : "Off"}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="iv-section">
                <div className="iv-section-head">
                  <span className="iv-section-title">Staff</span>
                  <span className="iv-section-count">{overview.staff.length} members</span>
                </div>
                {overview.staff.length === 0 ? (
                  <div className="iv-empty">
                    <strong>No staff added</strong>
                    Floor staff accounts have not been created yet.
                  </div>
                ) : (
                  <div className="iv-table-wrap">
                    <table className="iv-table">
                      <thead>
                        <tr>
                          <th>Name</th>
                          <th>Username</th>
                          <th>Status</th>
                          <th>Last login</th>
                        </tr>
                      </thead>
                      <tbody>
                        {overview.staff.map((s) => (
                          <tr key={s.id}>
                            <td className="iv-td-strong">{s.name}</td>
                            <td className="iv-mono iv-mono-muted">{s.username}</td>
                            <td>
                              <span className={s.is_active ? "iv-status iv-status-paid" : "iv-status iv-status-off"}>
                                {s.is_active ? "Active" : "Inactive"}
                              </span>
                            </td>
                            <td>{s.last_login_at ? fmtWhen(s.last_login_at) : "Never"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
            </div>
          </>
        )}

        <ConfirmModal
          open={confirmEnable}
          title="Enable actions?"
          message="Superadmin is inspect-only by default. Enabling actions lets you suspend/activate this restaurant and edit platform tech setup (paper, heartbeat, invoice, print routing). Menu, staff, and orders cannot be edited from here."
          confirmLabel="Enable actions"
          onCancel={() => setConfirmEnable(false)}
          onConfirm={() => { setEditMode(true); setConfirmEnable(false); }}
        />

        <ConfirmModal
          open={confirmOpen}
          title={pendingActive ? "Activate restaurant?" : "Suspend restaurant?"}
          message={
            pendingActive
              ? `Allow "${restaurant?.name}" to log in and use MeelMate again?`
              : `Suspend "${restaurant?.name}"? They will not be able to log in until reactivated.`
          }
          confirmLabel={pendingActive ? "Activate" : "Suspend"}
          danger={!pendingActive}
          onCancel={() => { setConfirmOpen(false); setPendingActive(null); }}
          onConfirm={applyStatusChange}
        />
      </div>
    </SuperAdminGuard>
  );
}
