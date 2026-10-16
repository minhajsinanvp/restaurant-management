"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import { api, ApiError } from "@/lib/kds/api";
import { brand } from "@/lib/kds/brand";
import { APP_MODULE, hasPlanFeature } from "@/lib/planGates";
import { staffLabel } from "@/lib/staffLabel";
import { rememberTenantLocale } from "@/lib/tenantLocale";
import { clearSession } from "@/lib/kds/session";
import { useKdsSession } from "@/lib/kds/useKdsSession";
import type { Order, OrderLine } from "@/lib/kds/types";

function nextStatus(status: string): string | null {
  if (status === "preparing" || status === "pending") return "ready";
  if (status === "ready") return "served";
  return null;
}

function bumpLabel(status: string): string {
  if (status === "preparing" || status === "pending") return "Mark ready";
  if (status === "ready") return "Mark served";
  return status;
}

export default function BoardPage() {
  const router = useRouter();
  const session = useKdsSession();
  const [orders, setOrders] = useState<Order[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyLine, setBusyLine] = useState<string | null>(null);
  const [moduleDenied, setModuleDenied] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await api<Order[]>("/orders/kds/");
      setOrders(data);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/kds/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not load KDS");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready || !session.token) return;
    let cancelled = false;
    void api<{ features?: string[]; slug?: string; timezone?: string; currency_code?: string }>(
      "/tenant/me/",
    )
      .then((me) => {
        if (cancelled) return;
        rememberTenantLocale(me);
        if (!hasPlanFeature(me.features, APP_MODULE.kds)) {
          clearSession();
          setModuleDenied(true);
        }
      })
      .catch(() => {
        /* board load still runs */
      });
    return () => {
      cancelled = true;
    };
  }, [session.ready, session.token]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/kds/login");
      return;
    }
    if (moduleDenied) return;
    void load();
    const t = window.setInterval(() => void load(), 4000);
    return () => window.clearInterval(t);
  }, [load, moduleDenied, router, session.ready, session.token]);

  async function bump(line: OrderLine) {
    const status = nextStatus(line.status);
    if (!status) return;
    setBusyLine(line.id);
    setError(null);
    try {
      await api(`/orders/lines/${line.id}/status/`, {
        method: "POST",
        body: { status },
      });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Bump failed");
    } finally {
      setBusyLine(null);
    }
  }

  async function logout() {
    try {
      await api("/auth/logout/", { method: "POST" });
    } catch {
      /* ignore */
    }
    clearSession();
    router.replace("/kds/login");
  }

  if (moduleDenied) {
    return (
      <PlanModuleUnavailable product="kds" feature={APP_MODULE.kds} />
    );
  }

  // Tickets stay until every line is served/voided — even after the bill is paid (kds.md).
  const visibleOrders = orders
    .map((order) => ({
      order,
      lines: order.lines.filter((l) => l.status !== "void" && l.status !== "served"),
    }))
    .filter((t) => t.lines.length > 0);

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <Image src={brand.logoSrc} alt="" width={34} height={34} />
          <div>
            <strong>KDS</strong>
            <span>
              {session.ready ? `${session.slug || "—"} · ${staffLabel(session.user)}` : "…"}
            </span>
          </div>
        </div>
        <div style={{ display: "flex", gap: "0.5rem" }}>
          <button type="button" className="btn-ghost btn" onClick={() => void load()}>
            Refresh
          </button>
          <Link className="btn-ghost btn" href="/kds/account">
            Account
          </Link>
          <button type="button" className="btn-ghost btn" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      </header>
      <main className="main">
        {error ? <div className="error">{error}</div> : null}
        <div className="board">
          {visibleOrders.length === 0 ? (
            <div className="empty">No tickets in kitchen. Waiting for fire…</div>
          ) : (
            visibleOrders.map(({ order, lines }) => {
              return (
                <article key={order.id} className="ticket">
                  <div className="ticket-head">
                    <span className="num">{order.number}</span>
                    <span className="table">{order.table_label || "—"}</span>
                  </div>
                  <div className="muted" style={{ fontSize: "0.8rem" }}>
                    {/* A pay-first bill can close before the food is ready; keep the ticket. */}
                    {order.status === "billed" ? "paid" : order.status.replace("_", " ")}
                  </div>
                  {lines.map((line) => {
                    const nxt = nextStatus(line.status);
                    return (
                      <div key={line.id} className="line">
                        <div className="line-row">
                          <span className="qty">
                            {Number(line.quantity)}× {line.name_snapshot}
                          </span>
                          <span className="muted">{line.status}</span>
                        </div>
                        {line.kitchen_note ? (
                          <div className="note">{line.kitchen_note}</div>
                        ) : null}
                        {nxt ? (
                          <button
                            type="button"
                            className={`bump ${line.status === "ready" ? "bump-ready" : "bump-prep"}`}
                            disabled={busyLine === line.id}
                            onClick={() => void bump(line)}
                          >
                            {bumpLabel(line.status)}
                          </button>
                        ) : null}
                      </div>
                    );
                  })}
                </article>
              );
            })
          )}
        </div>
      </main>
    </div>
  );
}
