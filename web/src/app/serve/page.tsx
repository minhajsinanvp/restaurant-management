"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ServeGuard } from "@/components/serve/ServeGuard";
import { BrandMark } from "@/components/BrandMark";
import {
  apiFetch,
  getSessionUser,
  logout,
  unwrapList,
  type Paginated,
} from "@/lib/api";
import {
  DEFAULT_KITCHEN_ALERT_MINUTES,
  formatElapsed,
  formatTime12h,
  isKitchenOverdue,
  isLiveKitchenStatus,
  isLiveTakenStatus,
  isLiveTableStatus,
  isWaitingPickup,
  kitchenElapsedEndMs,
  tableElapsedEndMs,
} from "@/lib/orderTime";
import { useIntervalPoll } from "@/lib/useIntervalPoll";

type Order = {
  id: string;
  table_id: string;
  table_name: string;
  status: string;
  placed_at: string;
  served_at?: string | null;
  staff_name: string | null;
  note?: string | null;
  items: { name: string; qty: number; note?: string | null }[];
};

function ServeBoardInner() {
  const [orders, setOrders] = useState<Order[]>([]);
  const [now, setNow] = useState(() => Date.now());
  const [busyId, setBusyId] = useState<string | null>(null);
  const [alertMinutes, setAlertMinutes] = useState(DEFAULT_KITCHEN_ALERT_MINUTES);
  const user = getSessionUser();

  const load = useCallback(async () => {
    const [list, settings] = await Promise.all([
      apiFetch<Paginated<Order> | Order[]>("/orders/").then(unwrapList),
      apiFetch<{ kitchen_alert_minutes?: number }>("/settings").catch(() => ({
        kitchen_alert_minutes: DEFAULT_KITCHEN_ALERT_MINUTES,
      })),
    ]);
    setOrders(list);
    if (typeof settings.kitchen_alert_minutes === "number" && settings.kitchen_alert_minutes >= 1) {
      setAlertMinutes(settings.kitchen_alert_minutes);
    }
  }, []);

  useIntervalPoll(load, 4000);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  async function updateStatus(id: string, status: string) {
    setBusyId(id);
    try {
      await apiFetch(`/orders/${id}/`, { method: "PATCH", body: JSON.stringify({ status }) });
      await load();
    } finally {
      setBusyId(null);
    }
  }

  const board = useMemo(() => {
    return orders
      .filter((o) => ["SENT", "READY", "TAKEN", "SERVED"].includes(o.status))
      .sort((a, b) => {
        const rank = (o: Order) => {
          if (isWaitingPickup(o.status) || o.status === "TAKEN") return 0;
          if (o.status === "SERVED") return 1;
          return 2;
        };
        return rank(a) - rank(b);
      });
  }, [orders]);

  const unservedCount = board.filter(
    (o) => isWaitingPickup(o.status) || o.status === "TAKEN",
  ).length;
  const servedCount = board.filter((o) => o.status === "SERVED").length;

  return (
    <div className="serve-app">
      <header className="serve-top">
        <div className="serve-top-brand">
          <BrandMark size={40} subtitle="Serve board" />
          <p>
            {user?.name || "Server"} · {unservedCount} unserved · {servedCount} served
          </p>
        </div>
        <button type="button" className="btn btn-ghost" onClick={() => logout("/serve/login")}>
          Log out
        </button>
      </header>

      {board.length === 0 ? (
        <div className="empty-state serve-empty-state">
          <span className="material-symbols-outlined empty-state-icon" aria-hidden>
            room_service
          </span>
          <strong>No tickets right now</strong>
          <p>New kitchen orders show here.</p>
        </div>
      ) : (
        <div className="serve-board">
          {board.map((o) => {
            const kitchenLive = isLiveKitchenStatus(o.status) || isLiveTakenStatus(o.status);
            const tableLive = isLiveTableStatus(o.status);
            const waiting = isWaitingPickup(o.status) || o.status === "TAKEN";
            const isServed = o.status === "SERVED";
            const overdue = isKitchenOverdue(o, now, alertMinutes);
            return (
              <article
                key={o.id}
                className={`serve-card${waiting ? " is-unserved" : ""}${isServed ? " is-served" : ""}${overdue ? " is-kitchen-overdue" : ""}`}
              >
                <header>
                  <strong>{o.table_name}</strong>
                  <span className="badge">{waiting ? "Unserved" : "Served"}</span>
                </header>
                <p className="meta order-time-meta">
                  <span>Placed {formatTime12h(o.placed_at)}</span>
                  <span
                    className={`order-elapsed${kitchenLive ? " is-live" : ""}${overdue ? " is-overdue" : ""}`}
                  >
                    {kitchenLive ? "⏱ " : ""}
                    Kitchen {formatElapsed(o.placed_at, kitchenElapsedEndMs(o, now))}
                  </span>
                </p>
                {isServed ? (
                  <p className="meta order-time-meta">
                    <span>
                      {o.served_at ? `Served ${formatTime12h(o.served_at)}` : "Served"}
                    </span>
                    <span className={`order-elapsed${tableLive ? " is-live" : ""}`}>
                      {tableLive ? "⏱ " : ""}
                      Table {formatElapsed(o.placed_at, tableElapsedEndMs(o, now))}
                    </span>
                  </p>
                ) : null}
                <ul>
                  {o.items.map((i, idx) => (
                    <li key={`${o.id}-${idx}`}>
                      {i.qty}× {i.name}
                      {i.note ? <span className="serve-item-note"> — {i.note}</span> : null}
                    </li>
                  ))}
                </ul>
                {o.note ? (
                  <p className="serve-table-note">
                    <strong>Table note:</strong> {o.note}
                  </p>
                ) : null}
                <footer>
                  {waiting ? (
                    <button
                      type="button"
                      className="btn btn-served"
                      disabled={busyId === o.id}
                      onClick={() => updateStatus(o.id, "SERVED")}
                    >
                      Served
                    </button>
                  ) : null}
                  {isServed ? (
                    <button
                      type="button"
                      className="btn btn-unserved"
                      disabled={busyId === o.id}
                      onClick={() => updateStatus(o.id, "SENT")}
                    >
                      Unserved
                    </button>
                  ) : null}
                </footer>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default function ServePage() {
  return (
    <ServeGuard>
      <ServeBoardInner />
    </ServeGuard>
  );
}
