"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { FullscreenButton } from "@/components/FullscreenButton";
import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import { OfflineBanner } from "@/components/pos/OfflineBanner";
import { OpenOrderCard } from "@/components/pos/OpenOrderCard";
import { PrinterStatusPill } from "@/components/pos/PrinterStatusPill";
import { formatCurrency } from "@/lib/money";
import { APP_MODULE, hasPlanFeature } from "@/lib/planGates";
import { api, ApiError } from "@/lib/pos/api";
import { brand } from "@/lib/pos/brand";
import { newClientUuid } from "@/lib/pos/offline/outbox";
import {
  cardBilling,
  checkoutDoneText,
  checkoutFailure,
  checkoutFailureNote,
  fetchOpenOrders,
  IDLE_CARD,
  nextCardState,
  postCheckout,
  pruneCards,
  withPreviewTotal,
  type CardState,
  type CheckoutTap,
  type OpenOrder,
} from "@/lib/pos/openOrders";
import { isOpenOrderLate, openOrdersBack } from "@/lib/pos/openTickets";
import { loadPosHome, posHomePath, roleCanBill, type PosHome } from "@/lib/pos/quickBill";
import { printOnBillPrinter } from "@/lib/pos/quickSale";
import { clearSession } from "@/lib/pos/session";
import { usePosSession } from "@/lib/pos/usePosSession";
import { staffLabel } from "@/lib/staffLabel";
import { rememberTenantLocale } from "@/lib/tenantLocale";
import { isOnline, useOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

/** Same pace as the floor and Unpaid bills; paused while the tab is hidden. */
const OPEN_POLL_MS = 8000;

type ShopPrefs = { waiters_can_bill?: boolean; currency_code?: string };

/** What the last tap did, above the cards (Quick bill's last-bill strip, simplified). */
type PageNote = {
  text: string;
  tone: "done" | "info";
  /** The bill just made: Show bill / Print. */
  invoiceId?: string;
  action?: CheckoutTap["action"];
  /** Paid without a slip (`meta.bill_print_skipped`): offer Print. */
  printSkipped?: boolean;
};

function isNetworkError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 0 || err.code === "network_error");
}

/**
 * Open orders (quick-bill.md § Open orders screen): every open order without a bill as a card
 * with its items and total; Cash / UPI / Card pay and close it, Print bill (pay later) sends it
 * to Unpaid bills — without opening the ticket. Online only (the total is the server's).
 */
export default function OpenOrdersPage() {
  const router = useRouter();
  const session = usePosSession();
  const online = useOnline();

  const [orders, setOrders] = useState<OpenOrder[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  /** The last refresh could not reach the server: the list shown may be old. */
  const [stale, setStale] = useState(false);
  const [cards, setCards] = useState<Record<string, CardState>>({});
  const [note, setNote] = useState<PageNote | null>(null);
  const [printMsg, setPrintMsg] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [prefs, setPrefs] = useState<ShopPrefs | null>(null);
  const [prefsLoaded, setPrefsLoaded] = useState(false);
  const [features, setFeatures] = useState<string[] | null>(null);
  const [moduleDenied, setModuleDenied] = useState(false);
  /** `?from=` and this device's POS home, read after mount (no SSR mismatch). */
  const [origin, setOrigin] = useState<{ from: string | null; saved: PosHome | null }>({ from: null, saved: null });

  /** Bumped on every local change; a refresh that started earlier is dropped. */
  const changeSeq = useRef(0);
  /** Cards waiting for an answer (a ref, so a double tap before re-render is caught). */
  const inFlight = useRef(new Set<string>());
  /** The note after a card left the list; it takes the focus the card had (keyboard users). */
  const noteRef = useRef<HTMLDivElement>(null);
  const focusNote = useRef(false);

  const role = session.user?.role ?? null;
  // A waiter may or may not bill (shop switch): no buttons until the switch is known.
  const canBill = role === "waiter" && !prefsLoaded ? false : roleCanBill(role, prefs?.waiters_can_bill !== false);
  const shopCurrency = prefs?.currency_code || "INR";
  const money = useCallback(
    (v: string | number | null | undefined, cur?: string) => formatCurrency(v, cur || shopCurrency),
    [shopCurrency],
  );

  useEffect(() => {
    setOrigin({ from: new URLSearchParams(window.location.search).get("from"), saved: loadPosHome() });
  }, []);

  useEffect(() => {
    if (session.ready && !session.token) router.replace("/pos/login");
  }, [router, session.ready, session.token]);

  useEffect(() => {
    if (!session.ready || !session.token) return;
    let cancelled = false;
    void api<{ features?: string[]; slug?: string; timezone?: string; currency_code?: string }>("/tenant/me/")
      .then((me) => {
        if (cancelled) return;
        rememberTenantLocale(me);
        setFeatures(me.features ?? null);
        if (!hasPlanFeature(me.features, APP_MODULE.pos)) {
          clearSession();
          setModuleDenied(true);
        }
      })
      .catch(() => {
        /* offline / hiccup: the list call shows its own error */
      });
    void api<ShopPrefs>("/tenant/settings/")
      .then((p) => {
        if (!cancelled) setPrefs(p);
      })
      .catch(() => {
        /* server default: waiters may bill; the server refuses if not */
      })
      .finally(() => {
        if (!cancelled) setPrefsLoaded(true);
      });
    return () => {
      cancelled = true;
    };
  }, [session.ready, session.token]);

  const refresh = useCallback(async () => {
    const seq = changeSeq.current;
    try {
      const rows = await fetchOpenOrders();
      if (seq !== changeSeq.current) return; // a bill went out meanwhile; the next refresh has it
      setOrders(rows);
      setCards((prev) => pruneCards(prev, rows));
      setNow(Date.now());
      setLoadError(null);
      setStale(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/pos/login");
        return;
      }
      if (isNetworkError(err)) {
        setStale(true); // keep the last list; buttons are off while offline
        return;
      }
      setLoadError(err instanceof ApiError ? err.message : "Could not load open orders");
    }
  }, [router]);

  usePolling(refresh, {
    intervalMs: OPEN_POLL_MS,
    enabled: session.ready && !!session.token && !moduleDenied,
  });

  // Back online: fresh totals at once (not on the first render; the poll's first run does that).
  const wasOnline = useRef(true);
  useEffect(() => {
    if (online && !wasOnline.current) void refresh();
    wasOnline.current = online;
  }, [online, refresh]);

  useEffect(() => {
    if (!note || !focusNote.current) return;
    focusNote.current = false;
    noteRef.current?.focus();
  }, [note]);

  function updateCard(id: string, next: (prev: CardState) => CardState) {
    setCards((prev) => ({ ...prev, [id]: next(prev[id] ?? IDLE_CARD) }));
  }

  /** Focus was on this card (or already lost to the page): the note gets it when the card goes. */
  function focusWasOn(orderId: string): boolean {
    const active = document.activeElement;
    return !active || active === document.body || !!active.closest(`[data-order-id="${CSS.escape(orderId)}"]`);
  }

  async function checkout(order: OpenOrder, tap: CheckoutTap) {
    const preview = order.bill_preview;
    if (!preview || !canBill || inFlight.current.has(order.id)) return;
    if (!isOnline()) {
      updateCard(order.id, (s) => nextCardState(s, { type: "failed", failure: { kind: "offline" } }));
      return;
    }
    inFlight.current.add(order.id);
    updateCard(order.id, (s) => nextCardState(s, { type: "tap", tap }));
    setPrintMsg(null);
    try {
      // A fresh key per tap: a retry after an error is a new attempt (409 already_billed
      // stops a second bill if the first one did go through).
      const { data, printSkipped } = await postCheckout(order.id, tap, preview.total, newClientUuid());
      changeSeq.current += 1;
      setOrders((prev) => prev?.filter((o) => o.id !== order.id) ?? prev);
      setCards((prev) => {
        const next = { ...prev };
        delete next[order.id];
        return next;
      });
      const amount = money(data.invoice?.total ?? preview.total, data.invoice?.currency_code || preview.currency_code);
      focusNote.current = focusWasOn(order.id);
      setNote({
        text: checkoutDoneText(order, tap, amount),
        tone: "done",
        invoiceId: data.invoice?.id,
        action: tap.action,
        printSkipped: tap.action === "pay" && printSkipped,
      });
      void refresh();
    } catch (err) {
      const failure = checkoutFailure(err);
      updateCard(order.id, (s) => nextCardState(s, { type: "failed", failure }));
      if (failure.kind === "total_changed") {
        changeSeq.current += 1; // an older refresh must not put the old total back
        const total = failure.total;
        if (total) setOrders((prev) => (prev ? withPreviewTotal(prev, order.id, total) : prev));
        else void refresh();
      } else {
        const text = checkoutFailureNote(order, failure);
        if (text) {
          changeSeq.current += 1;
          focusNote.current = focusWasOn(order.id);
          setNote({ text, tone: "info" });
          void refresh();
        }
      }
    } finally {
      inFlight.current.delete(order.id);
    }
  }

  /** Paid without a slip: the bill printer (print app), else the receipt page. */
  async function printBill(invoiceId: string) {
    setPrintMsg(null);
    try {
      await printOnBillPrinter(invoiceId);
      setPrintMsg("Bill sent to the printer.");
    } catch (err) {
      if (err instanceof ApiError && (err.code === "no_bill_printer" || err.code === "already_printed")) {
        router.push(`/pos/receipt/${invoiceId}`);
        return;
      }
      setPrintMsg(err instanceof ApiError ? err.message : "Could not print — check your connection");
    }
  }

  if (moduleDenied) {
    return <PlanModuleUnavailable product="pos" feature={APP_MODULE.pos} />;
  }

  const home = posHomePath({
    canBill,
    hasTables: features == null ? null : hasPlanFeature(features, "tables.floor"),
    saved: origin.saved,
  });
  const back = openOrdersBack(origin.from, home);
  const count = orders?.length ?? 0;
  const lateCount = orders ? orders.filter((o) => isOpenOrderLate(o, now)).length : 0;
  const noteInvoiceId = note?.invoiceId ?? null;

  return (
    <div className="app-shell">
      <OfflineBanner />
      <header className="topbar">
        <div className="brand-lockup">
          <Image src={brand.logoSrc} alt="" width={36} height={36} />
          <div>
            <strong>Open orders</strong>
            <span>{session.ready ? `${session.slug || "—"} · ${staffLabel(session.user)}` : "…"}</span>
          </div>
        </div>
        <div className="topbar-actions">
          <PrinterStatusPill />
          <button type="button" className="btn btn-ghost hide-docked" onClick={() => void refresh()}>
            Refresh
          </button>
          <Link className="btn btn-ghost hide-docked" href={back.href}>
            {back.label}
          </Link>
          <FullscreenButton />
        </div>
      </header>

      <main className="main main--open">
        <div className="open-orders__head">
          <h1>Open orders</h1>
          {orders && count > 0 ? (
            <span className="open-orders__count">
              {count} open
              {lateCount ? <span className="unpaid-menu__late"> · {lateCount} late</span> : null}
            </span>
          ) : null}
        </div>
        <p className="muted open-orders__hint">
          {canBill || !prefsLoaded
            ? "Bill an order from here, or tap its name to open the ticket (add items, discount, split)."
            : "Your role can't take payments in this shop — tap an order to open its ticket."}
        </p>

        {note ? (
          <div
            ref={noteRef}
            className={`panel quick-last open-orders__note${note.tone === "info" ? " is-info" : ""}`}
            role="status"
            tabIndex={-1}
          >
            <div className="quick-last__text">
              <strong>{note.text}</strong>
              {note.printSkipped ? <span>No slip printed — tap Print if the guest wants the bill.</span> : null}
              {printMsg ? <span>{printMsg}</span> : null}
            </div>
            <div className="quick-last__actions">
              {noteInvoiceId ? (
                note.printSkipped ? (
                  <button type="button" className="btn btn-ghost" onClick={() => void printBill(noteInvoiceId)}>
                    Print
                  </button>
                ) : (
                  <Link className="btn btn-ghost" href={`/pos/receipt/${noteInvoiceId}`}>
                    {note.action === "bill" ? "Show bill" : "Print"}
                  </Link>
                )
              ) : null}
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => {
                  setNote(null);
                  setPrintMsg(null);
                }}
                aria-label="Hide note"
              >
                ✕
              </button>
            </div>
          </div>
        ) : null}

        {loadError ? (
          <div className="error" role="alert">
            {orders ? "Couldn't refresh the list — " : ""}
            {loadError}{" "}
            <button type="button" className="btn btn-ghost open-orders__retry" onClick={() => void refresh()}>
              Try again
            </button>
          </div>
        ) : null}
        {stale && orders ? (
          <p className="open-orders__stale" role="status">
            Can&apos;t reach MeelMate — showing the last list. Billing needs a connection.
          </p>
        ) : null}

        {orders === null ? (
          loadError ? null : stale ? (
            <div className="panel open-orders__empty" role="status">
              <strong>You&apos;re offline.</strong>
              <p className="muted">Open orders show here when the connection is back.</p>
            </div>
          ) : (
            <p className="muted" role="status">
              Loading open orders…
            </p>
          )
        ) : orders.length === 0 ? (
          <div className="panel open-orders__empty" role="status">
            <strong>No open orders.</strong>
            <p className="muted">
              Orders at tables and tickets not billed yet show here. Printed bills waiting for payment are in Unpaid
              bills on Quick bill.
            </p>
            <Link className="btn btn-ghost" href={back.href}>
              {back.label}
            </Link>
          </div>
        ) : (
          <ul className="open-orders" aria-label={`Open orders (${count})`}>
            {orders.map((o) => (
              <li key={o.id}>
                <OpenOrderCard
                  order={o}
                  now={now}
                  state={cards[o.id] ?? IDLE_CARD}
                  billing={cardBilling(o, { canBill, online })}
                  money={money}
                  onTap={(tap) => void checkout(o, tap)}
                />
              </li>
            ))}
          </ul>
        )}
      </main>

      <div className="pos-dock" role="group" aria-label="Open orders actions">
        <Link className="btn btn-ghost" href={back.href}>
          {back.label}
        </Link>
        <button type="button" className="btn btn-ghost" onClick={() => void refresh()}>
          Refresh
        </button>
      </div>
    </div>
  );
}
