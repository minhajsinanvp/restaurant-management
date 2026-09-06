"use client";

import Image from "next/image";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";

import { OfflineBanner } from "@/components/OfflineBanner";
import { api, ApiError } from "@/lib/api";
import { brand } from "@/lib/brand";
import { loadCache, saveCache } from "@/lib/offline/cache";
import { mutateOrQueue } from "@/lib/offline/mutate";
import { usePosSession } from "@/lib/usePosSession";
import type { Invoice, MenuItem, Order } from "@/lib/types";

type PayMethod = "cash" | "upi" | "card";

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
  const [payMethod, setPayMethod] = useState<PayMethod>("cash");
  const [upiRef, setUpiRef] = useState("");
  const session = usePosSession();

  const load = useCallback(async () => {
    if (!orderId) return;
    try {
      const [o, items] = await Promise.all([
        api<Order>(`/orders/${orderId}/`),
        api<MenuItem[]>("/catalog/items/"),
      ]);
      setOrder(o);
      setMenu(items.filter((i) => i));
      const cached = await loadCache();
      await saveCache(items, cached?.floor || []);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      const cached = await loadCache();
      if (cached?.menu_items?.length) {
        setMenu(cached.menu_items);
        setError("Offline — menu from cache; ticket needs reconnect to refresh");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [orderId, router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/login");
      return;
    }
    if (!orderId) {
      router.replace("/floor");
      return;
    }
    void load();
  }, [load, orderId, router, session.ready, session.token]);

  const lineTotal = useMemo(() => {
    if (!order) return "0.00";
    return order.lines
      .filter((line) => line.status !== "void")
      .reduce((sum, line) => sum + Number(line.quantity) * Number(line.unit_price), 0)
      .toFixed(2);
  }, [order]);

  const pendingCount = useMemo(
    () => order?.lines.filter((l) => l.status === "pending").length ?? 0,
    [order],
  );

  const closed =
    order?.status === "billed" || order?.status === "cancelled";
  const canSendKitchen = !!order && !closed && pendingCount > 0;
  const canAdd = !!order && !closed;
  const canBill =
    !!order &&
    !closed &&
    order.lines.some((l) => l.status !== "void");
  const canCancel = !!order && !closed;

  async function addItem(item: MenuItem) {
    if (!order) return;
    setBusy(true);
    setError(null);
    try {
      const variant = item.variants[0];
      const result = await mutateOrQueue<Order>({
        path: `/orders/${order.id}/lines/`,
        method: "POST",
        body: {
          menu_item_id: item.id,
          variant_id: variant?.id ?? null,
          quantity: "1",
        },
        kind: "order.add_line",
      });
      if ("queued" in result && result.queued) {
        setNote("Offline — line queued. Syncs when online.");
        return;
      }
      setOrder(result.data);
      setNote(null);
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
      const result = await mutateOrQueue<Order>({
        path: `/orders/${order.id}/send-kitchen/`,
        method: "POST",
        body: {},
        kind: "order.send_kitchen",
      });
      if ("queued" in result && result.queued) {
        setNote("Offline — send-kitchen queued.");
        return;
      }
      setOrder(result.data);
      setNote(
        order.status === "open"
          ? "Sent to kitchen"
          : `Fired ${pendingCount} new line(s) to kitchen`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Send failed");
    } finally {
      setBusy(false);
    }
  }

  async function cancelTicket() {
    if (!order) return;
    if (!window.confirm(`Cancel ${order.number}? Table will free.`)) return;
    setBusy(true);
    setError(null);
    try {
      await api<Order>(`/orders/${order.id}/cancel/`, {
        method: "POST",
        body: {},
      });
      setNote("Order cancelled");
      window.setTimeout(() => router.push("/floor"), 700);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Cancel failed");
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
        body: {
          method: payMethod,
          amount: due,
          reference: payMethod === "upi" ? upiRef.trim() : "",
        },
      });
      await api(`/billing/invoices/${invoice.id}/close/`, {
        method: "POST",
        body: {},
      });
      router.push(`/receipt/${invoice.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bill failed");
    } finally {
      setBusy(false);
    }
  }

  const sendLabel =
    order?.status === "open" || !order
      ? "Send kitchen"
      : `Fire new (${pendingCount})`;

  return (
    <div className="app-shell">
      <OfflineBanner />
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name}</strong>
            <span>
              Table · {order?.table_label || tableId.slice(0, 8)} ·{" "}
              {session.ready ? session.slug || "—" : "…"}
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
            <p className="muted">Tap to add. After kitchen send, add more then Fire new.</p>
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
                      disabled={busy || !canAdd}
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
                  <strong>
                    ₹{(Number(line.quantity) * Number(line.unit_price)).toFixed(2)}
                  </strong>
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

            <div className="pay-methods" role="group" aria-label="Payment method">
              {(["cash", "upi", "card"] as PayMethod[]).map((m) => (
                <button
                  key={m}
                  type="button"
                  className={`pay-chip${payMethod === m ? " is-active" : ""}`}
                  disabled={busy || closed}
                  onClick={() => setPayMethod(m)}
                >
                  {m.toUpperCase()}
                </button>
              ))}
            </div>
            {payMethod === "upi" ? (
              <div className="field" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                <label htmlFor="upi-ref">UPI reference (optional)</label>
                <input
                  id="upi-ref"
                  value={upiRef}
                  onChange={(e) => setUpiRef(e.target.value)}
                  placeholder="Txn id / last 4"
                  disabled={busy || closed}
                />
              </div>
            ) : null}

            <div className="actions">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy || !canSendKitchen}
                onClick={() => void sendKitchen()}
              >
                {sendLabel}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !canBill}
                onClick={() => void billAndPay()}
              >
                Bill · {payMethod} close
              </button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy || !canCancel}
                onClick={() => void cancelTicket()}
              >
                Cancel ticket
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
