/**
 * How long a bill or an open order has waited, and when it counts as late (quick-bill.md
 * § Unpaid bills, § Open orders screen). Shared by Unpaid bills, the Open orders button and
 * the Open orders screen. `UnpaidBills.tsx` re-exports these for older imports.
 */

/** A bill unpaid (or an order open) this long is late: red, counted on the button. */
export const LATE_AFTER_MS = 30 * 60_000;

export function isLateBill(createdAt: string, now: number): boolean {
  const ms = now - new Date(createdAt).getTime();
  return Number.isFinite(ms) && ms >= LATE_AFTER_MS;
}

/** "now", "4 min", "1 h 5 min", "3 d" since the bill was printed (or the order opened). */
export function billAge(createdAt: string, now: number): string {
  const ms = now - new Date(createdAt).getTime();
  if (!Number.isFinite(ms) || ms < 60_000) return "now";
  const min = Math.floor(ms / 60_000);
  if (min < 60) return `${min} min`;
  if (min < 24 * 60) return `${Math.floor(min / 60)} h ${min % 60} min`;
  return `${Math.floor(min / (24 * 60))} d`;
}
