/**
 * Which KDS tickets/lines are new since the last poll (drives the chime + flash).
 * Pure so it can be unit-tested; the board feeds it every `/orders/kds/` response.
 */

export type KitchenLineLike = { id: string; status: string };
export type KitchenOrderLike = { id: string; lines: KitchenLineLike[] };

/** A line the kitchen has received (KOT fired). Pending lines are not fired yet. */
export const FIRED_STATUSES: ReadonlySet<string> = new Set(["preparing", "ready"]);

export type KitchenSeen = {
  /** Orders that had at least one fired line. */
  orders: ReadonlySet<string>;
  /** Fired line ids already announced. */
  lines: ReadonlySet<string>;
};

export type KitchenDiff = {
  /** Orders whose first KOT arrived since the last poll. */
  newTickets: string[];
  /** Newly fired lines on tickets that were already on the board (ADD-ON KOTs). */
  addonLines: string[];
  seen: KitchenSeen;
};

/**
 * Compare a poll with what was already seen. `prev === null` (first load, or after a
 * reload) only seeds the state — no alert storm for tickets already on the board.
 * Lines/orders that leave the queue are forgotten, so the state never grows unbounded.
 */
export function diffKitchenQueue(prev: KitchenSeen | null, orders: KitchenOrderLike[]): KitchenDiff {
  const orderIds = new Set<string>();
  const lineIds = new Set<string>();
  const newTickets: string[] = [];
  const addonLines: string[] = [];

  for (const order of orders) {
    const fired = order.lines.filter((l) => FIRED_STATUSES.has(l.status));
    // Keep lines we've announced even after they move on (served), while the order is listed.
    for (const l of order.lines) {
      if (prev?.lines.has(l.id)) lineIds.add(l.id);
    }
    if (fired.length === 0) continue;
    orderIds.add(order.id);
    const known = !!prev?.orders.has(order.id);
    // Lines keep their id when moved to another ticket (table-moves.md): a ticket whose fired
    // lines were all announced already (merge / move items) is not a new KOT — no chime.
    if (prev && !known && fired.some((l) => !prev.lines.has(l.id))) newTickets.push(order.id);
    for (const l of fired) {
      if (prev && known && !prev.lines.has(l.id)) addonLines.push(l.id);
      lineIds.add(l.id);
    }
  }

  return { newTickets, addonLines, seen: { orders: orderIds, lines: lineIds } };
}
