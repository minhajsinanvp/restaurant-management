"use client";

import Image from "next/image";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { brand } from "@/lib/brand";
import { getSession } from "@/lib/session";
import type { Invoice, MenuItem, Order } from "@/lib/types";

function TicketInner() {
  const params = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const tableId = params.id;
  const orderId = search.get("order");

  const [order, setOrder] = useState<Order | null>(null);
  const [menu, setMenu] = useState<MenuItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!orderId) return;
    try {
      const [o, items] = await Promise.all([
        api<Order>(`/orders/${orderId}/`),
        api<MenuItem[]>("/catalog/items/"),
      ]);
      setOrder(o);
      setMenu(items.filter((i) => i));
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [orderId, router]);

  useEffect(() => {
    if (!getSession().token) {
      router.replace("/login");
      return;
    }
    if (!orderId) {
      router.replace("/floor");
      return;
    }
    void load();
  }, [load, orderId, router]);

  const lineTotal = useMemo(() => {
    if (!order) return "0.00";
    return order.lines
      .reduce((sum, line) => sum + Number(line.quantity) * Number(line.unit_price), 0)
      .toFixed(2);
  }, [order]);

  async function addItem(item: MenuItem) {
    if (!order) return;
    setBusy(true);
    setError(null);
    try {
      const variant = item.variants[0];
      const updated = await api<Order>(`/orders/${order.id}/lines/`, {
        method: "POST",
        body: {
          menu_item_id: item.id,
          variant_id: variant?.id ?? null,
          quantity: "1",
        },
      });
      setOrder(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Add failed");
    } finally {
      setBusy(false);
    }
  }

  async function sendKitchen() {
    if (!order) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api<Order>(`/orders/${order.id}/send-kitchen/`, {
        method: "POST",
        body: {},
      });
      setOrder(updated);
      setNote("Sent to kitchen");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Send failed");
    } finally {
      setBusy(false);
    }
  }

  async function billAndPay() {
    if (!order) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      let current = order;
      if (!current.invoice) {
        current = await api<Order>(`/orders/${current.id}/bill/`, {
          method: "POST",
          body: {},
        });
        setOrder(current);
      }
      if (!current.invoice) {
        throw new Error("No invoice on order");
      }
      const invoice = await api<Invoice>(`/billing/invoices/${current.invoice}/`);
      const due = invoice.total;
      await api(`/billing/invoices/${invoice.id}/payments/`, {
        method: "POST",
        body: { method: "cash", amount: due },
      });
      await api(`/billing/invoices/${invoice.id}/close/`, {
        method: "POST",
        body: {},
      });
      setNote(`Closed ${invoice.number} · cash ${due}`);
      window.setTimeout(() => router.push("/floor"), 900);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  const session = getSession();

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name}</strong>
            <span>
              Table · {order?.table_label || tableId.slice(0, 8)} · {session.slug}
            </span>
          </div>
        </div>
        <Link className="btn btn-ghost" href="/floor">
          Back to floor
        </Link>
      </header>
      <main className="main">
        {error ? <div className="error">{error}</div> : null}
        {note ? (
          <div
            className="panel"
            style={{ marginBottom: "1rem", background: "#dff3ec", color: "var(--mint)" }}
          >
            {note}
          </div>
        ) : null}
        <div className="ticket-layout">
          <section className="panel">
            <h2>Menu</h2>
            <p className="muted">Tap to add one. Stock rules apply.</p>
            <div className="menu-list" style={{ marginTop: "0.75rem" }}>
              {menu.map((item) => {
                const price = item.variants[0]?.price ?? item.base_price;
                return (
                  <div key={item.id} className="menu-row">
                    <div>
                      <div style={{ fontWeight: 600 }}>{item.name}</div>
                      <div className="muted">
                        {item.category_name} · ₹{price}
                        {item.variants[0] ? ` · ${item.variants[0].name}` : ""}
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={busy || order?.status === "billed"}
                      onClick={() => void addItem(item)}
                    >
                      Add
                    </button>
                  </div>
                );
              })}
            </div>
          </section>
          <section className="panel">
            <h2>{order?.number || "Ticket"}</h2>
            <p className="muted">Status: {order?.status || "…"}</p>
            <ul className="lines">
              {(order?.lines || []).map((line) => (
                <li key={line.id}>
                  <span>
                    {line.quantity}× {line.name_snapshot}
                    <span className="muted"> · {line.status}</span>
                  </span>
                  <strong>₹{(Number(line.quantity) * Number(line.unit_price)).toFixed(2)}</strong>
                </li>
              ))}
            </ul>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                marginTop: "0.85rem",
                fontFamily: "var(--font-display), sans-serif",
                fontSize: "1.25rem",
              }}
            >
              <span>Subtotal</span>
              <span>₹{lineTotal}</span>
            </div>
            <div className="actions">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy || !order || order.status !== "open"}
                onClick={() => void sendKitchen()}
              >
                Send kitchen
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !order || order.status === "billed" || order.lines.length === 0}
                onClick={() => void billAndPay()}
              >
                Bill · cash close
              </button>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}

export default function TableTicketPage() {
  return (
    <Suspense fallback={<main className="main muted">Loading ticket…</main>}>
      <TicketInner />
    </Suspense>
  );
}
