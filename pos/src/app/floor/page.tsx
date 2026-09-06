"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { OfflineBanner } from "@/components/OfflineBanner";
import { api, ApiError } from "@/lib/api";
import { brand } from "@/lib/brand";
import { loadCache, saveCache } from "@/lib/offline/cache";
import { mutateOrQueue } from "@/lib/offline/mutate";
import { getPendingTable, listPendingTableIds } from "@/lib/offline/pendingTables";
import { clearSession } from "@/lib/session";
import { usePosSession } from "@/lib/usePosSession";
import type { FloorRow, MenuItem, Order } from "@/lib/types";

export default function FloorPage() {
  const router = useRouter();
  const [rows, setRows] = useState<FloorRow[]>([]);
  const [pendingIds, setPendingIds] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const session = usePosSession();

  const refreshPending = useCallback(async () => {
    const ids = await listPendingTableIds();
    setPendingIds(new Set(ids));
  }, []);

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
      } else {
        setError(err instanceof ApiError ? err.message : "Could not load floor");
      }
    } finally {
      await refreshPending();
    }
  }, [refreshPending, router]);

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
      const localPending = await getPendingTable(row.table.id);
      if (localPending) {
        setNote(
          `Table ${row.table.code} already queued offline. Wait for sync — no second ticket.`,
        );
        await refreshPending();
        return;
      }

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
        table_id: row.table.id,
      });

      if ("queued" in result && result.queued) {
        await refreshPending();
        setNote(
          result.alreadyQueued
            ? `Table ${row.table.code} already queued — second tap ignored.`
            : `Offline — ${row.table.code} held pending. Syncs when online.`,
        );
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

  function displayStatus(row: FloorRow): string {
    if (pendingIds.has(row.table.id)) return "pending";
    return row.table.status;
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
          Tap free table for ticket. Offline pending tables ignore a second tap.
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
          {rows.map((row) => {
            const status = displayStatus(row);
            const isPending = status === "pending";
            return (
              <button
                key={row.table.id}
                type="button"
                className="table-tile"
                data-status={status}
                disabled={row.table.status === "blocked" || busyId === row.table.id}
                onClick={() => void openTable(row)}
              >
                <div className="code">{row.table.code}</div>
                <div className="muted">{row.table.display_name}</div>
                <div className="muted">{row.table.capacity} seats</div>
                {row.current_order_number ? (
                  <div style={{ fontWeight: 600 }}>{row.current_order_number}</div>
                ) : null}
                {isPending ? (
                  <div style={{ fontWeight: 600 }}>Queued offline</div>
                ) : null}
                <div className="status">{status}</div>
              </button>
            );
          })}
        </div>
      </main>
    </div>
  );
}
