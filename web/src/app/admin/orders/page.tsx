"use client";

import { useEffect, useState } from "react";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";

type Order = {
  id: string; table_name: string; status: string; placed_at: string;
  items: { name: string; qty: number; unit_price: number }[];
};

export default function OrdersPage() {
  const [orders, setOrders] = useState<Order[]>([]);

  async function load() {
    setOrders(unwrapList(await apiFetch<Paginated<Order> | Order[]>("/orders/")));
  }

  useEffect(() => { load(); }, []);

  async function updateStatus(id: string, status: string) {
    await apiFetch(`/orders/${id}/`, { method: "PATCH", body: JSON.stringify({ status }) });
    load();
  }

  return (
    <AdminGuard>
      <div className="page-head"><div><h1>Orders</h1><p>Live order board</p></div></div>
      <div className="table-wrap">
        <table className="data-table">
          <thead><tr><th>Table</th><th>Items</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>
            {orders.map((o) => (
              <tr key={o.id}>
                <td>{o.table_name}</td>
                <td>{o.items.map((i) => `${i.qty}x ${i.name}`).join(", ")}</td>
                <td><span className="badge">{o.status}</span></td>
                <td>
                  {o.status === "SENT" && <button className="btn btn-ghost" onClick={() => updateStatus(o.id, "READY")}>Ready</button>}
                  {o.status === "READY" && <button className="btn btn-ghost" onClick={() => updateStatus(o.id, "SERVED")}>Served</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </AdminGuard>
  );
}
