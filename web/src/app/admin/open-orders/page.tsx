"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminEmptyState } from "@/components/admin/AdminEmptyState";
import { apiEnvelope, ApiError } from "@/lib/admin/api";
import { formatMoney } from "@/lib/admin/dayReport";
import {
  isLongOpen,
  openFor,
  openOrderItems,
  openOrderPlace,
  openOrderStatusLabel,
  type OpenOrderRow,
} from "@/lib/admin/openOrdersList";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { formatTime } from "@/lib/datetime";

/** `.admin-status` capitalises every word ("Bill Printed", "2 D 3 H"): keep the text as written. */
const NO_CAPS = { textTransform: "none" } as const;

/**
 * Admin → Open orders (reporting.md § Open orders list): every order on the floor now, the
 * same set the dashboard's "Open orders" tile counts. Read-only — billing stays on the POS.
 */
export default function OpenOrdersPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<OpenOrderRow[]>([]);
  const [count, setCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date());

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiEnvelope<OpenOrderRow[]>("/reporting/open-orders/");
      setRows(res.data);
      setCount(Number(res.meta.count ?? res.data.length));
      setNow(new Date());
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not load open orders");
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  // "Open for" keeps ticking without a reload.
  useEffect(() => {
    const t = window.setInterval(() => setNow(new Date()), 60000);
    return () => window.clearInterval(t);
  }, []);

  return (
    <section className="panel">
      <div className="admin-panel-head">
        <h2>Open orders ({count})</h2>
        <AdminAction
          icon="refresh"
          label={loading ? "Refreshing…" : "Refresh"}
          className="btn btn-ghost"
          disabled={loading}
          onClick={() => void load()}
          showLabel
        />
      </div>
      <p className="muted">
        Orders on the floor now, oldest first. Amount = still to collect. To bill or change an order, use the POS.
      </p>
      {error ? (
        <div className="error" role="alert">
          {error}
        </div>
      ) : null}

      {loading && rows.length === 0 ? (
        <p className="muted">Loading…</p>
      ) : rows.length === 0 && !error ? (
        <AdminEmptyState icon="check" title="No open orders" description="Every order is billed and paid." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table className="table" style={{ width: "100%" }}>
            <thead>
              <tr>
                <th scope="col">Order</th>
                <th scope="col">Items</th>
                <th scope="col">Status</th>
                <th scope="col">Waiter</th>
                <th scope="col">Open for</th>
                <th scope="col" style={{ textAlign: "right" }}>
                  Amount
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td style={{ minWidth: "7rem" }}>
                    <strong>{openOrderPlace(r)}</strong>
                    {openOrderPlace(r) !== r.number ? <div className="muted">{r.number}</div> : null}
                  </td>
                  <td style={{ minWidth: "12rem" }}>{openOrderItems(r.items)}</td>
                  <td>
                    {openOrderStatusLabel(r.status)}
                    {r.bill_printed ? (
                      <div>
                        <span className="admin-status" style={NO_CAPS}>
                          Bill printed
                        </span>
                      </div>
                    ) : null}
                  </td>
                  <td>{r.taken_by?.username || "—"}</td>
                  <td style={{ minWidth: "6rem" }}>
                    {isLongOpen(r.created_at, now) ? (
                      <span className="admin-status" data-status="low" style={NO_CAPS} title="Open 2 hours or more">
                        {openFor(r.created_at, now)}
                      </span>
                    ) : (
                      openFor(r.created_at, now)
                    )}
                    <div className="muted">since {formatTime(r.created_at)}</div>
                  </td>
                  <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                    {formatMoney(r.currency_code, r.amount_due)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {count > rows.length ? (
        <p className="muted" style={{ marginTop: "0.75rem" }}>
          Showing the oldest {rows.length} of {count}.
        </p>
      ) : null}
    </section>
  );
}
