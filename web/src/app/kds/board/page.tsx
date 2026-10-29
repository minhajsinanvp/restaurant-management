"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { FullscreenButton } from "@/components/FullscreenButton";
import { KdsSoundControls } from "@/components/kds/KdsSoundControls";
import { KdsTicket } from "@/components/kds/KdsTicket";
import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import { api, ApiError } from "@/lib/kds/api";
import { brand } from "@/lib/kds/brand";
import { APP_MODULE, hasPlanFeature } from "@/lib/planGates";
import { isOrderMerged } from "@/lib/orderStatus";
import { shownToken } from "@/lib/pos/tokens";
import { isManagerRole } from "@/lib/roles";
import { staffLabel } from "@/lib/staffLabel";
import { rememberTenantLocale } from "@/lib/tenantLocale";
import { clearSession } from "@/lib/kds/session";
import { useKdsSession } from "@/lib/kds/useKdsSession";
import type { Order, OrderLine } from "@/lib/kds/types";
import { bumpLabel, nextKdsStatus, recallKdsStatus } from "@/lib/ui/kdsFlow";
import { useKitchenAlerts } from "@/lib/ui/useKitchenAlerts";
import { useOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

/** Visible: every 4 s. Hidden tab: every 15 s so the chime still works in the background. */
const POLL_MS = 4000;
const POLL_HIDDEN_MS = 15000;
const UNDO_MS = 8000;

type LastBump = { lineId: string; name: string; from: string; to: string; at: number };

export default function BoardPage() {
  const router = useRouter();
  const session = useKdsSession();
  const online = useOnline();
  const [orders, setOrders] = useState<Order[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyLine, setBusyLine] = useState<string | null>(null);
  const [moduleDenied, setModuleDenied] = useState(false);
  const [lastBump, setLastBump] = useState<LastBump | null>(null);
  /** Clock for the tickets' age and due / late colour (service-speed.md § 4). */
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(t);
  }, []);
  const alerts = useKitchenAlerts();
  const processAlerts = alerts.process;
  const canRecall = isManagerRole(session.user?.role);

  const load = useCallback(async () => {
    try {
      const data = await api<Order[]>("/orders/kds/");
      setOrders(data);
      setLoaded(true);
      setError(null);
      processAlerts(data, (id) => {
        const o = data.find((x) => x.id === id);
        if (!o) return "";
        // Counter shops call the token, so say it first (takeaway-tokens.md).
        const token = shownToken(o);
        return `${token ? `Token ${token} · ` : ""}${o.number}${o.table_label ? ` · ${o.table_label}` : ""}`;
      });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/kds/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not load KDS");
    }
  }, [router, processAlerts]);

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
    if (session.ready && !session.token) router.replace("/kds/login");
  }, [router, session.ready, session.token]);

  usePolling(load, {
    intervalMs: POLL_MS,
    hiddenIntervalMs: POLL_HIDDEN_MS,
    enabled: session.ready && !!session.token && !moduleDenied,
  });

  // The undo offer disappears after a few seconds.
  useEffect(() => {
    if (!lastBump) return;
    const t = window.setTimeout(() => setLastBump(null), Math.max(0, lastBump.at + UNDO_MS - Date.now()));
    return () => window.clearTimeout(t);
  }, [lastBump]);

  async function moveLine(line: OrderLine, status: string, recall: boolean) {
    setBusyLine(line.id);
    setError(null);
    try {
      await api(`/orders/lines/${line.id}/status/`, {
        method: "POST",
        body: { status },
      });
      setLastBump(
        recall ? null : { lineId: line.id, name: line.name_snapshot, from: line.status, to: status, at: Date.now() },
      );
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : recall ? "Recall failed" : "Bump failed");
    } finally {
      setBusyLine(null);
    }
  }

  function bump(line: OrderLine) {
    const status = nextKdsStatus(line.status);
    if (status) void moveLine(line, status, false);
  }

  function recall(line: OrderLine) {
    const status = recallKdsStatus(line.status);
    if (status) void moveLine(line, status, true);
  }

  function undoLastBump() {
    if (!lastBump) return;
    const target = lastBump;
    setLastBump(null);
    void moveLine(
      { id: target.lineId, name_snapshot: target.name, status: target.to, quantity: "", kitchen_note: "" },
      target.from,
      true,
    );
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
  // A merged order's lines live on its target ticket (table-moves.md): never show the source.
  const visibleOrders = orders
    .filter((order) => !isOrderMerged(order.status))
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
        <div className="topbar-actions">
          <KdsSoundControls
            muted={alerts.muted}
            supported={alerts.supported}
            soundReady={alerts.soundReady}
            onToggleMute={alerts.toggleMute}
            onTestSound={() => void alerts.testSound()}
          />
          <FullscreenButton className="btn-ghost btn" />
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
        <div className="sr-only" aria-live="assertive" aria-atomic="true">
          {alerts.announcement}
        </div>
        {!online ? (
          <div className="error" role="status">
            Offline — the board shows the last tickets it received. Bumps need a connection.
          </div>
        ) : null}
        {error ? (
          <div className="error" role="alert">
            {error}
          </div>
        ) : null}
        <div className="board">
          {!loaded && !error ? (
            <div className="empty" role="status">
              Loading tickets…
            </div>
          ) : visibleOrders.length === 0 ? (
            <div className="empty">No tickets in kitchen. Waiting for fire…</div>
          ) : (
            visibleOrders.map(({ order, lines }) => (
              <KdsTicket
                key={order.id}
                order={order}
                lines={lines}
                isNew={alerts.isFlashing(order.id)}
                isAddon={(line) => alerts.isFlashing(line.id) && !alerts.isFlashing(order.id)}
                busyLine={busyLine}
                disabled={!online}
                canRecall={canRecall}
                bumpLabel={bumpLabel}
                onBump={bump}
                onRecall={recall}
                now={now}
              />
            ))
          )}
        </div>
      </main>
      {lastBump ? (
        <div className="kds-toast" role="status">
          <span>
            {lastBump.name} → {lastBump.to}
          </span>
          {canRecall ? (
            <button type="button" className="btn-ghost btn" onClick={undoLastBump}>
              Undo
            </button>
          ) : (
            <span className="muted">Mis-tap? A manager can recall it.</span>
          )}
        </div>
      ) : null}
    </div>
  );
}
