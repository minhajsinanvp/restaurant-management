"use client";

/**
 * One shared poll of the open orders (and the floor) for the POS top bar and the billing
 * screen's bill strip (quick-bill.md § Top bar, § Bill strip). Every component that needs them
 * reads the same snapshot, so the bar's Open orders count and the strip never disagree and the
 * POS asks the server once per tick, not once per component. The snapshot outlives a page, so
 * Billing ↔ ticket ↔ Floor show the last answer at once instead of an empty strip.
 *
 * The Floor page loads the same two lists itself and hands them over with `publishLiveFloor`,
 * which also pushes back this store's next fetch. While a strip shows, the poll also asks
 * `GET /orders/totals/` (what each open order still owes) for the money on its chips.
 */
import { useEffect, useSyncExternalStore } from "react";

import { isDocumentHidden } from "@/lib/ui/usePolling";

import { api } from "./api";
import { getSession } from "./session";
import type { FloorRow, Order } from "./types";

export const LIVE_FLOOR_POLL_MS = 8000;

/** `GET /orders/totals/` row (quick-bill.md § Bill preview and table totals). */
export type OrderTotal = {
  order_id: string;
  /** The unbilled items' bill, priced like the real one. */
  unbilled_total: string;
  /** Still due on the order's open bills. */
  bill_due: string;
  /** An open bill was printed for the guest (not paid yet); missing on an older API. */
  bill_printed?: boolean;
  currency_code: string;
};

export type LiveFloor = {
  /** Sign-in and branch the lists belong to: another sign-in or branch never sees them. */
  key: string;
  orders: Order[];
  /** null until a subscriber that wants tables has loaded them (or the shop has none). */
  floor: FloorRow[] | null;
  /** What each open order still owes; null until the strip has loaded it (or an older API). */
  totals: OrderTotal[] | null;
  at: number;
};

let snapshot: LiveFloor | null = null;
const listeners = new Set<() => void>();
let users = 0;
let tableUsers = 0;
let timer: ReturnType<typeof setInterval> | null = null;
let inflight: Promise<void> | null = null;
/** The fetch in flight also asks for the floor. */
let inflightTables = false;

function sessionKey(): string {
  const s = getSession();
  return s.token ? `${s.slug || ""}:${s.token}:${s.branchId || ""}` : "";
}

function emit() {
  for (const fn of listeners) fn();
}

/**
 * The open order as the last poll saw it, or null (not polled yet, another sign-in, closed). A
 * ticket uses it to load the order's bill alongside the order (quick-bill.md § Switching screens).
 */
export function knownOpenOrder(orderId: string): Order | null {
  const key = sessionKey();
  if (!key || snapshot?.key !== key) return null;
  return snapshot.orders.find((o) => o.id === orderId) ?? null;
}

/** Lists a page loaded itself (Floor); `floor` / `totals` left out keep the last ones. */
export function publishLiveFloor(next: {
  orders: Order[];
  floor?: FloorRow[] | null;
  totals?: OrderTotal[] | null;
}): void {
  const key = sessionKey();
  if (!key) return;
  const same = snapshot?.key === key;
  snapshot = {
    key,
    orders: next.orders,
    floor: next.floor !== undefined ? next.floor : same ? (snapshot?.floor ?? null) : null,
    totals: next.totals !== undefined ? next.totals : same ? (snapshot?.totals ?? null) : null,
    at: Date.now(),
  };
  emit();
}

/**
 * Fetch now unless the snapshot is fresh (`force` skips that check, e.g. after opening a
 * table). Offline / errors keep the last snapshot; pages handle sign-in problems themselves.
 */
export function refreshLiveFloor(force = false): Promise<void> {
  // The strip mounted while the bar's orders-only fetch was out: ask again for the floor.
  if (inflight) return tableUsers > 0 && !inflightTables ? inflight.then(() => refreshLiveFloor()) : inflight;
  const key = sessionKey();
  if (!key) return Promise.resolve();
  const current = snapshot?.key === key ? snapshot : null;
  const needTables = tableUsers > 0 && !current?.floor;
  if (!force && !needTables && current && Date.now() - current.at < LIVE_FLOOR_POLL_MS - 500) {
    return Promise.resolve();
  }
  const wantTables = tableUsers > 0;
  inflightTables = wantTables;
  inflight = Promise.all([
    api<Order[]>("/orders/?active=1"),
    wantTables
      ? api<FloorRow[]>("/tables/floor/").catch(() => current?.floor ?? null)
      : Promise.resolve(current?.floor ?? null),
    // Older API (404) or a hiccup: the chips fall back to item counts.
    wantTables
      ? api<OrderTotal[]>("/orders/totals/").catch(() => current?.totals ?? null)
      : Promise.resolve(current?.totals ?? null),
  ])
    .then(([orders, floor, totals]) => {
      if (sessionKey() === key) publishLiveFloor({ orders, floor, totals });
    })
    .catch(() => {
      /* offline or refused: keep the last snapshot */
    })
    .finally(() => {
      inflight = null;
      inflightTables = false;
    });
  return inflight;
}

function onVisible() {
  if (!isDocumentHidden()) void refreshLiveFloor();
}

function start() {
  if (timer !== null) return;
  timer = setInterval(() => {
    if (!isDocumentHidden()) void refreshLiveFloor();
  }, LIVE_FLOOR_POLL_MS);
  document.addEventListener("visibilitychange", onVisible);
}

function stop() {
  if (timer !== null) clearInterval(timer);
  timer = null;
  document.removeEventListener("visibilitychange", onVisible);
}

function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

/**
 * The shared snapshot for this sign-in, polled while any caller has `enabled` on. `tables`
 * adds `/tables/floor/` to the poll (the strip; the bar only needs the orders).
 */
export function useLiveFloor(opts: { enabled: boolean; tables?: boolean }): LiveFloor | null {
  const { enabled, tables = false } = opts;
  const snap = useSyncExternalStore(
    subscribe,
    () => snapshot,
    () => null,
  );

  useEffect(() => {
    if (!enabled) return;
    users += 1;
    if (tables) tableUsers += 1;
    start();
    void refreshLiveFloor();
    return () => {
      users -= 1;
      if (tables) tableUsers -= 1;
      if (users <= 0) {
        users = 0;
        stop();
      }
    };
  }, [enabled, tables]);

  if (!enabled || !snap || snap.key !== sessionKey()) return null;
  return snap;
}

/** Test hook. */
export function resetLiveFloor(): void {
  stop();
  snapshot = null;
  users = 0;
  tableUsers = 0;
  inflight = null;
  inflightTables = false;
  listeners.clear();
}
