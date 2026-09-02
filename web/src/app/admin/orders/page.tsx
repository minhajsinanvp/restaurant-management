"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AdminGuard } from "@/components/admin/AdminGuard";
import { OrderComposer } from "@/components/admin/OrderComposer";
import { apiFetch, unwrapList, type Paginated } from "@/lib/api";
import {
  formatElapsed,
  formatTime12h,
  followUpLabel,
  isLiveKitchenStatus,
  isLiveTakenStatus,
  isLiveTableStatus,
  isWaitingPickup,
  kitchenElapsedEndMs,
  needsFollowUp,
  tableElapsedEndMs,
} from "@/lib/orderTime";
import { newlyPickupIds } from "@/lib/statusWatch";
import { useIntervalPoll } from "@/lib/useIntervalPoll";

type DrinkSuggestion = {
  id: string;
  name: string;
  price: number;
  category_name?: string;
};

type Order = {
  id: string;
  table_id: string;
  table_name: string;
  status: string;
  placed_at: string;
  served_at?: string | null;
  follow_up_at?: string | null;
  closed_at?: string | null;
  needs_follow_up?: boolean;
  drink_suggestions?: DrinkSuggestion[];
  staff_name: string | null;
  items: { name: string; qty: number; unit_price: number }[];
};

function formatMoney(n: number) {
  return `₹${n.toLocaleString("en-IN")}`;
}

function orderTotal(items: Order["items"]) {
  return items.reduce((sum, i) => sum + i.unit_price * i.qty, 0);
}

function OrdersPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const focusOrderId = searchParams.get("order");
  const scrolledRef = useRef<string | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [composing, setComposing] = useState(false);
  const [composeTableId, setComposeTableId] = useState<string | null>(null);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [busyId, setBusyId] = useState<string | null>(null);
  const [shakeIds, setShakeIds] = useState<Record<string, true>>({});
  const prevStatusRef = useRef<Record<string, string>>({});

  const load = useCallback(async () => {
    const list = unwrapList(await apiFetch<Paginated<Order> | Order[]>("/orders/"));
    const { nextMap, pickupIds } = newlyPickupIds(prevStatusRef.current, list);
    prevStatusRef.current = nextMap;
    setOrders(list);
    if (pickupIds.length) {
      setShakeIds((prev) => {
        const next = { ...prev };
        for (const id of pickupIds) next[id] = true;
        return next;
      });
      window.setTimeout(() => {
        setShakeIds((prev) => {
          const next = { ...prev };
          for (const id of pickupIds) delete next[id];
          return next;
        });
      }, 2800);
    }
  }, []);

  useIntervalPoll(load, 4000);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    if (!focusOrderId || !orders.length) return;
    if (scrolledRef.current === focusOrderId) return;
    if (!orders.some((o) => o.id === focusOrderId)) return;
    scrolledRef.current = focusOrderId;
    setHighlightId(focusOrderId);
    requestAnimationFrame(() => {
      document.getElementById(`order-${focusOrderId}`)?.scrollIntoView({
        behavior: "smooth",
        block: "center",
      });
    });
    router.replace("/admin/orders", { scroll: false });
    const t = setTimeout(() => setHighlightId(null), 2800);
    return () => clearTimeout(t);
  }, [focusOrderId, orders, router]);

  async function updateStatus(id: string, status: string) {
    await apiFetch(`/orders/${id}/`, { method: "PATCH", body: JSON.stringify({ status }) });
    load();
  }

  async function markFollowUp(id: string) {
    setBusyId(id);
    try {
      await apiFetch(`/orders/${id}/`, {
        method: "PATCH",
        body: JSON.stringify({ follow_up_done: true }),
      });
      await load();
    } finally {
      setBusyId(null);
    }
  }

  async function sendDrink(order: Order, drink: DrinkSuggestion) {
    setBusyId(order.id);
    try {
      await apiFetch("/orders/", {
        method: "POST",
        body: JSON.stringify({
          table_id: order.table_id,
          note: "Guest check — beverage",
          items: [{
            menu_item_id: drink.id,
            name: drink.name,
            unit_price: drink.price,
            qty: 1,
          }],
        }),
      });
      await load();
    } finally {
      setBusyId(null);
    }
  }

  function offerMore(order: Order) {
    setComposeTableId(order.table_id);
    setComposing(true);
  }

  const activeCount = orders.filter((o) => !["PAID", "CANCELLED"].includes(o.status)).length;
  const dueCount = orders.filter((o) => needsFollowUp(o, now) || o.needs_follow_up).length;

  const sorted = [...orders].sort((a, b) => {
    const rank = (o: Order) => {
      if (needsFollowUp(o, now) || o.needs_follow_up) return 0;
      if (isWaitingPickup(o.status)) return 1;
      if (o.status === "TAKEN") return 2;
      if (o.status === "SERVED") return 3;
      return 4;
    };
    return rank(a) - rank(b);
  });

  return (
    <AdminGuard searchPlaceholder="Search orders…">
      <div className="page-head">
        <div>
          <h1>Serve board</h1>
          <p>
            {composing
              ? "Adding items — pick from the menu"
              : dueCount > 0
                ? `Serve · ${activeCount} active · ${dueCount} guest check due`
                : `Served / Unserved · ${activeCount} active`}
          </p>
        </div>
      </div>

      <OrderComposer
        open={composing}
        initialTableId={composeTableId}
        onClose={() => {
          setComposing(false);
          setComposeTableId(null);
        }}
        onCreated={load}
      />

      {!composing ? (
        <>
          {orders.length === 0 ? (
            <div className="empty-state">
              <span className="material-symbols-outlined empty-state-icon" aria-hidden>
                receipt_long
              </span>
              <strong>No orders yet</strong>
              <p>Staff place orders from the floor app.</p>
            </div>
          ) : (
            <div className="orders-board">
              {sorted.map((o) => {
                const kitchenLive = isLiveKitchenStatus(o.status) || isLiveTakenStatus(o.status);
                const tableLive = isLiveTableStatus(o.status);
                const kitchenEnd = kitchenElapsedEndMs(o, now);
                const tableEnd = tableElapsedEndMs(o, now);
                const showTableOpen = o.status === "SERVED" || o.status === "PAID";
                const due = needsFollowUp(o, now) || !!o.needs_follow_up;
                const checkLabel = followUpLabel(o, now);
                const drinks = o.drink_suggestions || [];
                const waiting = isWaitingPickup(o.status);
                const taken = o.status === "TAKEN";
                const shaking = !!shakeIds[o.id];
                return (
                <article
                  key={o.id}
                  id={`order-${o.id}`}
                  className={`order-card${highlightId === o.id ? " is-search-hit" : ""}${due ? " is-follow-up-due" : ""}${waiting ? " is-ready" : ""}${taken ? " is-taken" : ""}${shaking ? " is-ready-shake" : ""}`}
                >
                  <header>
                    <strong>{o.table_name}</strong>
                    <span className="badge">
                      {waiting || taken ? "Unserved" : o.status === "SERVED" ? "Served" : o.status}
                    </span>
                  </header>
                  <p className="meta order-time-meta">
                    <span>Placed {formatTime12h(o.placed_at)}</span>
                    <span className={`order-elapsed${kitchenLive ? " is-live" : ""}`}>
                      {kitchenLive ? "⏱ " : ""}
                      Kitchen {formatElapsed(o.placed_at, kitchenEnd)}
                    </span>
                  </p>
                  {showTableOpen ? (
                    <p className="meta order-time-meta">
                      <span>
                        {o.served_at ? `Served ${formatTime12h(o.served_at)}` : "Served"}
                      </span>
                      <span className={`order-elapsed${tableLive ? " is-live" : ""}`}>
                        {tableLive ? "⏱ " : ""}
                        Table {formatElapsed(o.placed_at, tableEnd)}
                      </span>
                    </p>
                  ) : null}
                  <p className="meta">
                    {o.staff_name ? o.staff_name : "Admin"}
                  </p>
                  <ul>
                    {o.items.map((i, idx) => (
                      <li key={`${o.id}-${idx}`}>
                        {i.qty}× {i.name}
                        <em>{formatMoney(i.unit_price * i.qty)}</em>
                      </li>
                    ))}
                  </ul>

                  {o.status === "SERVED" && !o.follow_up_at && checkLabel ? (
                    <div className={`order-follow-up${due ? " is-due" : ""}`}>
                      <strong>{due ? "Guest check" : "Upcoming check"}</strong>
                      <p>
                        {due
                          ? "Confirm food is OK. Offer a cold drink or beverage."
                          : checkLabel}
                      </p>
                      {due && drinks.length > 0 ? (
                        <div className="order-drink-chips">
                          {drinks.slice(0, 4).map((d) => (
                            <button
                              key={d.id}
                              type="button"
                              className="btn btn-ghost btn-sm"
                              disabled={busyId === o.id}
                              onClick={() => sendDrink(o, d)}
                            >
                              + {d.name} · {formatMoney(d.price)}
                            </button>
                          ))}
                        </div>
                      ) : null}
                      {due ? (
                        <div className="order-actions">
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            disabled={busyId === o.id}
                            onClick={() => markFollowUp(o.id)}
                          >
                            All OK
                          </button>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() => offerMore(o)}
                          >
                            More items
                          </button>
                        </div>
                      ) : (
                        <p className="meta">{checkLabel}</p>
                      )}
                    </div>
                  ) : null}

                  {o.status === "SERVED" && o.follow_up_at ? (
                    <p className="meta">Checked {formatTime12h(o.follow_up_at)}</p>
                  ) : null}

                  <footer>
                    <strong>{formatMoney(orderTotal(o.items))}</strong>
                    <div className="order-actions">
                      {waiting || taken ? (
                        <button className="btn btn-primary btn-sm" type="button" onClick={() => updateStatus(o.id, "SERVED")}>
                          Served
                        </button>
                      ) : null}
                      {o.status === "SERVED" ? (
                        <button className="btn btn-ghost btn-sm" type="button" onClick={() => updateStatus(o.id, "SENT")}>
                          Unserved
                        </button>
                      ) : null}
                    </div>
                  </footer>
                </article>
                );
              })}
            </div>
          )}
        </>
      ) : null}
    </AdminGuard>
  );
}

export default function OrdersPage() {
  return (
    <Suspense fallback={<AdminGuard><p className="meta-line">Loading orders…</p></AdminGuard>}>
      <OrdersPageInner />
    </Suspense>
  );
}
