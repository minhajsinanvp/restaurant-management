import { useEffect, useState } from "react";

/** Live clock tick (ms since epoch). Updates every `intervalMs`. */
export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

function pad2(n: number) {
  return n < 10 ? `0${n}` : String(n);
}

/** 12-hour wall clock: hh:mm:ss AM/PM */
export function formatTime12h(iso: string | Date | undefined | null): string {
  if (!iso) return "—";
  const d = typeof iso === "string" ? new Date(iso) : iso;
  if (Number.isNaN(d.getTime())) return "—";
  let h = d.getHours();
  const m = d.getMinutes();
  const s = d.getSeconds();
  const ampm = h >= 12 ? "PM" : "AM";
  h = h % 12;
  if (h === 0) h = 12;
  return `${pad2(h)}:${pad2(m)}:${pad2(s)} ${ampm}`;
}

/** Elapsed since `iso` as hh:mm:ss (live-friendly). */
export function formatElapsed(iso: string | Date | undefined | null, nowMs = Date.now()): string {
  if (!iso) return "00:00:00";
  const start = typeof iso === "string" ? new Date(iso).getTime() : iso.getTime();
  if (Number.isNaN(start)) return "00:00:00";
  const totalSec = Math.max(0, Math.floor((nowMs - start) / 1000));
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  return `${pad2(h)}:${pad2(m)}:${pad2(s)}`;
}

function toMs(iso: string | Date | undefined | null): number | null {
  if (!iso) return null;
  const t = typeof iso === "string" ? new Date(iso).getTime() : iso.getTime();
  return Number.isNaN(t) ? null : t;
}

/** Kitchen / pass still ticking. Stops once Taken or Served. */
export function isLiveKitchenStatus(status: string) {
  return status === "OPEN" || status === "SENT" || status === "READY";
}

/** Food in hand — on the way to table. */
export function isLiveTakenStatus(status: string) {
  return status === "TAKEN";
}

export function isLiveTableStatus(status: string) {
  return status === "SERVED";
}

/** Waiting for server to take from pass (SENT or legacy READY). */
export function isWaitingPickup(status: string) {
  return status === "SENT" || status === "READY";
}

/** Minutes after serve before guest-check reminder. */
export const FOLLOW_UP_AFTER_MS = 5 * 60 * 1000;

export type OrderTimeFields = {
  status: string;
  placed_at?: string | null;
  served_at?: string | null;
  closed_at?: string | null;
  follow_up_at?: string | null;
};

/** Kitchen/serve duration end: live now, or freeze at served_at / closed_at. */
export function kitchenElapsedEndMs(order: OrderTimeFields, nowMs = Date.now()): number {
  if (isLiveKitchenStatus(order.status) || isLiveTakenStatus(order.status)) return nowMs;
  return toMs(order.served_at) ?? toMs(order.closed_at) ?? nowMs;
}

/** Default kitchen late alert (minutes) — restaurant can override via settings. */
export const DEFAULT_KITCHEN_ALERT_MINUTES = 15;

/** Elapsed ms of kitchen clock for this order. */
export function kitchenElapsedMs(order: OrderTimeFields, nowMs = Date.now()): number {
  const start = toMs(order.placed_at);
  if (start == null) return 0;
  const end = kitchenElapsedEndMs(order, nowMs);
  return Math.max(0, end - start);
}

/**
 * Still in kitchen/pass/en-route and past restaurant alert minutes.
 * Used for red timer + shake on boards.
 */
export function isKitchenOverdue(
  order: OrderTimeFields,
  nowMs = Date.now(),
  alertMinutes = DEFAULT_KITCHEN_ALERT_MINUTES,
): boolean {
  if (!(isLiveKitchenStatus(order.status) || isLiveTakenStatus(order.status))) return false;
  const mins = Math.max(1, alertMinutes || DEFAULT_KITCHEN_ALERT_MINUTES);
  return kitchenElapsedMs(order, nowMs) >= mins * 60 * 1000;
}

export function tableElapsedEndMs(order: OrderTimeFields, nowMs = Date.now()): number {
  if (
    isLiveKitchenStatus(order.status) ||
    isLiveTakenStatus(order.status) ||
    isLiveTableStatus(order.status)
  ) {
    return nowMs;
  }
  return toMs(order.closed_at) ?? toMs(order.served_at) ?? nowMs;
}

/** True when SERVED ≥5 min ago and staff has not marked guest check done. */
export function needsFollowUp(
  order: Pick<OrderTimeFields, "status" | "served_at" | "follow_up_at">,
  nowMs = Date.now(),
): boolean {
  if (order.status !== "SERVED" || order.follow_up_at || !order.served_at) return false;
  const served = toMs(order.served_at);
  if (served == null) return false;
  return nowMs >= served + FOLLOW_UP_AFTER_MS;
}

/** Countdown / overdue label for the guest check. */
export function followUpLabel(
  order: Pick<OrderTimeFields, "status" | "served_at" | "follow_up_at">,
  nowMs = Date.now(),
): string | null {
  if (order.status !== "SERVED" || order.follow_up_at || !order.served_at) return null;
  const served = toMs(order.served_at);
  if (served == null) return null;
  const dueAt = served + FOLLOW_UP_AFTER_MS;
  if (nowMs >= dueAt) {
    const overSec = Math.floor((nowMs - dueAt) / 1000);
    const m = Math.floor(overSec / 60);
    const s = overSec % 60;
    return m > 0 ? `Check due · ${m}m ${String(s).padStart(2, "0")}s overdue` : `Check due · ${s}s overdue`;
  }
  const leftSec = Math.ceil((dueAt - nowMs) / 1000);
  const m = Math.floor(leftSec / 60);
  const s = leftSec % 60;
  return `Guest check in ${m}:${String(s).padStart(2, "0")}`;
}
