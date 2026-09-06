"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { OfflineBanner } from "@/components/OfflineBanner";
import { api, ApiError } from "@/lib/api";
import { brand } from "@/lib/brand";
import { loadCache, saveCache } from "@/lib/offline/cache";
import { mutateOrQueue } from "@/lib/offline/mutate";
import { clearSession } from "@/lib/session";
import { usePosSession } from "@/lib/usePosSession";
import type { FloorRow, MenuItem, Order } from "@/lib/types";

export default function FloorPage() {
  const router = useRouter();
  const [rows, setRows] = useState<FloorRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const session = usePosSession();

  const load = useCallback(async () => {
    try {
      const [floor, menu] = await Promise.all([
        api<FloorRow[]>("/tables/floor/"),
        api<MenuItem[]>("/catalog/items/"),
      ]);
      setRows(floor);
      await saveCache(menu, floor);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      const cached = await loadCache();
      if (cached?.floor?.length) {
        setRows(cached.floor);
        setError("Offline — showing cached floor");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not load floor");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/login");
      return;
    }
    void load();
    const t = window.setInterval(() => void load(), 8000);
    return () => window.clearInterval(t);
  }, [load, router, session.ready, session.token]);

  async function openTable(row: FloorRow) {
    if (row.table.status === "blocked") return;
    setBusyId(row.table.id);
    setError(null);
    setNote(null);
    try {
      if (row.current_order_id) {
        if (typeof navigator !== "undefined" && !navigator.onLine) {
          setError("Reconnect to open an existing ticket");
          return;
        }
        router.push(`/table/${row.table.id}?order=${row.current_order_id}`);
        return;
      }
      const result = await mutateOrQueue<Order>({
        path: "/orders/",
        method: "POST",
        body: { table_id: row.table.id },
        kind: "order.create",
      });
      if ("queued" in result && result.queued) {
        setNote("Offline — new ticket queued. Will create when back online.");
        return;
      }
      router.push(`/table/${row.table.id}?order=${result.data.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not open table");
    } finally {
      setBusyId(null);
    }
  }

  async function logout() {
    try {
      await api("/auth/logout/", { method: "POST" });
    } catch {
      /* ignore */
    }
    clearSession();
    router.replace("/login");
  }

  return (
    <div className="app-shell">
      <OfflineBanner />
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>{brand.name}</strong>
            <span>
              {session.ready ? `${session.slug || "—"} · ${session.user?.email || "staff"}` : "…"}
            </span>
          </div>
        </div>
        <div style={{ display: "flex", gap: "0.5rem" }}>
          <button type="button" className="btn btn-ghost" onClick={() => void load()}>
            Refresh
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      </header>
      <main className="main">
        <h1
          style={{
            fontFamily: "var(--font-display), sans-serif",
            letterSpacing: "0.04em",
            marginTop: 0,
          }}
        >
          Floor
        </h1>
        <p className="muted" style={{ marginTop: "-0.4rem" }}>
          Tap a free table to open a ticket. Occupied tables reopen the live order.
        </p>
        {error ? (
          <div className="error" style={{ marginTop: "1rem" }}>
            {error}
          </div>
        ) : null}
        {note ? (
          <div
            className="panel"
            style={{ marginTop: "1rem", background: "#dff3ec", color: "var(--mint)" }}
          >
            {note}
          </div>
        ) : null}
        <div className="floor-grid" style={{ marginTop: "1.1rem" }}>
          {rows.map((row) => (
            <button
              key={row.table.id}
              type="button"
              className="table-tile"
              data-status={row.table.status}
              disabled={row.table.status === "blocked" || busyId === row.table.id}
              onClick={() => void openTable(row)}
            >
              <div className="code">{row.table.code}</div>
              <div className="muted">{row.table.display_name}</div>
              <div className="muted">{row.table.capacity} seats</div>
              {row.current_order_number ? (
                <div style={{ fontWeight: 600 }}>{row.current_order_number}</div>
              ) : null}
              <div className="status">{row.table.status}</div>
            </button>
          ))}
        </div>
      </main>
    </div>
  );
}
