"use client";

import { useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { OrderComposer } from "@/components/admin/OrderComposer";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Order = {
  id: string;
  table_name: string;
  status: string;
  placed_at: string;
  staff_name: string | null;
  items: { name: string; qty: number; unit_price: number }[];
};

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

function orderTotal(items: Order["items"]) {
  return items.reduce((sum, i) => sum + i.unit_price * i.qty, 0);
}

export default function OrdersPage() {
  const [orders, setOrders] = useState<Order[]>([]);

  async function load() {
    setOrders(unwrapList(await apiFetch<Paginated<Order> | Order[]>("/orders/")));
  }

  useEffect(() => {
    load();
  }, []);

  async function updateStatus(id: string, status: string) {
    await apiFetch(`/orders/${id}/`, { method: "PATCH", body: JSON.stringify({ status }) });
    load();
  }

  const activeCount = orders.filter((o) => !["PAID", "CANCELLED"].includes(o.status)).length;

  return (
    <AdminGuard searchPlaceholder="Search orders…">
      <div className="page-head">
        <div>
          <h1>Orders</h1>
          <p>Take orders from the floor or manage the live kitchen board · {activeCount} active</p>
        </div>
      </div>

      <OrderComposer onCreated={load} />

      <div className="page-head" style={{ marginTop: 24 }}>
        <div>
          <h2 className="section-title" style={{ fontSize: 18, margin: 0 }}>Live board</h2>
          <p className="meta-line">Mark orders ready or served as they move through the kitchen.</p>
        </div>
      </div>

      {orders.length === 0 ? (
        <p className="empty-hint">No orders yet. Create one above.</p>
      ) : (
        <div className="orders-board">
          {orders.map((o) => (
            <article key={o.id} className="order-card">
              <header>
                <strong>{o.table_name}</strong>
                <span className="badge">{o.status}</span>
              </header>
              <p className="meta">
                {new Date(o.placed_at).toLocaleString("en-IN", {
                  day: "numeric",
                  month: "short",
                  hour: "numeric",
                  minute: "2-digit",
                })}
                {o.staff_name ? ` · ${o.staff_name}` : " · Admin"}
              </p>
              <ul>
                {o.items.map((i, idx) => (
                  <li key={`${o.id}-${idx}`}>
                    {i.qty}× {i.name}
                    <em>{formatMoney(i.unit_price * i.qty)}</em>
                  </li>
                ))}
              </ul>
              <footer>
                <strong>{formatMoney(orderTotal(o.items))}</strong>
                <div className="order-actions">
                  {o.status === "SENT" && (
                    <button className="btn btn-ghost btn-sm" type="button" onClick={() => updateStatus(o.id, "READY")}>
                      Ready
                    </button>
                  )}
                  {o.status === "READY" && (
                    <button className="btn btn-ghost btn-sm" type="button" onClick={() => updateStatus(o.id, "SERVED")}>
                      Served
                    </button>
                  )}
                </div>
              </footer>
            </article>
          ))}
        </div>
      )}
    </AdminGuard>
  );
}
