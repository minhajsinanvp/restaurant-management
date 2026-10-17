/**
 * Table moves on the POS — shift, merge, move lines (docs/v2/types/table-moves.md).
 * Pure helpers: target lists from the floor snapshot + active orders, confirm wording, and
 * request bodies. The sheet (components/pos/TableMoveSheet.tsx) does the I/O.
 *
 * These calls are online only: never queued in the offline outbox (a move decided on stale
 * data could land on a table someone else has since opened).
 */
import { moneyUnits, unitsToMoney } from "@/lib/money";
import { isOrderActive, isOrderMerged } from "@/lib/orderStatus";
import type { FloorRow, Order, OrderLine } from "@/lib/pos/types";

export const TABLE_MOVES_OFFLINE_MESSAGE = "Table moves need a connection. Reconnect and try again.";

/** `POST /orders/<id>/merge/` takes 1–5 source orders. */
export const MERGE_MAX_SOURCES = 5;

export type TableTarget = {
  kind: "table";
  id: string;
  code: string;
  name: string;
  capacity: number;
  /** Listed with a hold hint; the API decides whether a booking hold blocks it. */
  reserved: boolean;
};

export type OrderTarget = {
  kind: "order";
  id: string;
  number: string;
  /** Table label ("T4", "T4+T3") or "Takeaway". */
  label: string;
  takeaway: boolean;
  /** Decimal string: sum of non-void lines (the order has no total of its own). */
  total: string;
  /** Non-void lines. */
  itemCount: number;
};

export type MoveTarget = TableTarget | OrderTarget;

export type TableMoveAction =
  | { kind: "move_table"; table: TableTarget }
  | { kind: "merge"; sources: OrderTarget[] }
  | { kind: "move_lines"; lineIds: string[]; target: MoveTarget };

export type MoveTableBody = { table_id: string };
export type MergeBody = { order_ids: string[] };
export type MoveLinesBody =
  | { line_ids: string[]; to_order_id: string }
  | { line_ids: string[]; to_table_id: string };

export type TableMoveRequest =
  | { kind: "move_table"; path: string; body: MoveTableBody }
  | { kind: "merge"; path: string; body: MergeBody }
  | { kind: "move_lines"; path: string; body: MoveLinesBody };

/** `POST /orders/<id>/move-lines/` response. */
export type MoveLinesResult = { from_order: Order; to_order: Order };

export type ConfirmCopy = { title: string; details: string[]; confirmLabel: string };

/** Offline-queued jobs still waiting for this ticket: a move first would strand them. */
export function pendingSyncMessage(count: number): string {
  return `${count} offline change${count === 1 ? "" : "s"} on this ticket ${count === 1 ? "hasn't" : "haven't"} synced yet. Tap Sync now (or retry / dismiss them), then move.`;
}

/**
 * Outbox jobs that touch `order`: its own paths (`/orders/<id>/…`), line jobs scoped to it,
 * or line paths of its lines (rows queued before scopes existed). A queued add / send /
 * qty change that replays after a merge would hit a closed ticket and fail.
 */
export function outboxJobsForOrder<J extends { path: string; scope?: string[] | null }>(
  jobs: readonly J[],
  order: Pick<Order, "id" | "lines">,
): J[] {
  const own = `/orders/${order.id}/`;
  const linePaths = order.lines.map((l) => `/orders/lines/${l.id}/`);
  return jobs.filter(
    (j) =>
      j.path.includes(own) ||
      (j.scope ?? []).includes(order.id) ||
      linePaths.some((p) => j.path.includes(p)),
  );
}

// ---- lines ------------------------------------------------------------------------------

function isVoid(line: Pick<OrderLine, "status">): boolean {
  return line.status === "void";
}

/** Can this line be moved? Not void and not on any bill (open or closed). */
export function isLineMovable(line: Pick<OrderLine, "status" | "invoice">): boolean {
  return !isVoid(line) && !line.invoice;
}

/** Ids from `ids` that are still movable lines of `order`, in ticket order. */
export function movableLineIds(order: Pick<Order, "lines">, ids: Iterable<string>): string[] {
  const want = new Set(ids);
  return order.lines.filter((l) => want.has(l.id) && isLineMovable(l)).map((l) => l.id);
}

/** Moving these lines empties the source (every non-void line) → it becomes `merged`. */
export function movesWholeOrder(order: Pick<Order, "lines">, lineIds: Iterable<string>): boolean {
  const moving = new Set(lineIds);
  const active = order.lines.filter((l) => !isVoid(l));
  return active.length > 0 && active.every((l) => moving.has(l.id));
}

/** Sum of non-void lines, exact (decimal strings, no float drift). */
export function orderLinesTotal(order: Pick<Order, "lines">): string {
  const units = order.lines
    .filter((l) => !isVoid(l))
    .reduce((sum, l) => sum + Math.round(moneyUnits(l.unit_price) * (Number(l.quantity) || 0)), 0);
  return unitsToMoney(units);
}

// ---- labels -----------------------------------------------------------------------------

/** "T4+T3" for a joined dine-in order, "Takeaway" (or its label) for takeaway. */
export function orderPlaceLabel(order: Pick<Order, "table" | "table_label">): string {
  const label = (order.table_label || "").trim();
  if (!order.table) return label || "Takeaway";
  return label || "Table";
}

/** Table ids this order holds: primary + linked. */
export function orderTableIds(order: Pick<Order, "table" | "linked_tables">): Set<string> {
  const ids = new Set<string>();
  if (order.table) ids.add(order.table);
  for (const t of order.linked_tables ?? []) ids.add(t.id);
  return ids;
}

/** Code of the order's primary table ("T4" of "T4+T3"); "Takeaway" when it has none. */
export function primaryTableCode(
  order: Pick<Order, "table" | "table_label">,
  floor: readonly FloorRow[] = [],
): string {
  if (!order.table) return orderPlaceLabel(order);
  const row = floor.find((r) => r.table.id === order.table);
  if (row) return row.table.code;
  return (order.table_label || "").split("+")[0].trim() || "Table";
}

function linkedCodes(order: Pick<Order, "linked_tables">): string[] {
  return (order.linked_tables ?? []).map((t) => t.code).filter(Boolean);
}

function listCodes(codes: string[]): string {
  if (codes.length <= 1) return codes[0] ?? "";
  return `${codes.slice(0, -1).join(", ")} and ${codes[codes.length - 1]}`;
}

function items(n: number): string {
  return `${n} item${n === 1 ? "" : "s"}`;
}

export function targetLabel(target: MoveTarget): string {
  return target.kind === "table" ? target.code : `${target.number} (${target.label})`;
}

// ---- target lists -----------------------------------------------------------------------

/**
 * Tables a ticket (or moved items) can go to: no active order on them (primary or linked),
 * not blocked, not one of this order's own tables. Reserved tables are listed with a hint —
 * the API refuses when a booking hold applies. Floor order is kept (admin sort order).
 */
export function freeTableTargets(
  floor: readonly FloorRow[],
  order: Pick<Order, "id" | "table" | "linked_tables">,
): TableTarget[] {
  const own = orderTableIds(order);
  return floor
    .filter(
      (r) =>
        r.table.status !== "blocked" &&
        !r.current_order_id &&
        !r.is_linked &&
        !own.has(r.table.id),
    )
    .map((r) => ({
      kind: "table" as const,
      id: r.table.id,
      code: r.table.code,
      name: r.table.display_name || r.table.name || r.table.code,
      capacity: Number(r.table.capacity) || 0,
      reserved: r.table.status === "reserved",
    }));
}

const labelCollator = new Intl.Collator("en", { numeric: true, sensitivity: "base" });

/**
 * Other active orders in the branch (merge sources / move-lines targets): never the current
 * order, never a closed one. Dine-in first by table label (T2 before T10), then takeaway,
 * then by number.
 */
export function activeOrderTargets(
  orders: readonly Order[],
  current: Pick<Order, "id">,
): OrderTarget[] {
  return orders
    .filter((o) => o.id !== current.id && isOrderActive(o.status))
    .map((o) => ({
      kind: "order" as const,
      id: o.id,
      number: o.number,
      label: orderPlaceLabel(o),
      takeaway: !o.table,
      total: orderLinesTotal(o),
      itemCount: o.lines.filter((l) => !isVoid(l)).length,
    }))
    .sort(
      (a, b) =>
        Number(a.takeaway) - Number(b.takeaway) ||
        (a.takeaway ? 0 : labelCollator.compare(a.label, b.label)) ||
        labelCollator.compare(a.number, b.number),
    );
}

// ---- confirm wording --------------------------------------------------------------------

/** "Move ORD-0041 from T3 to T5?" */
export function moveTableConfirm(
  order: Pick<Order, "number" | "table" | "table_label" | "linked_tables" | "lines">,
  target: TableTarget,
  floor: readonly FloorRow[] = [],
): ConfirmCopy {
  const from = primaryTableCode(order, floor);
  const details: string[] = [];
  const linked = linkedCodes(order);
  if (linked.length) {
    details.push(`${listCodes(linked)} stay${linked.length === 1 ? "s" : ""} joined to this ticket.`);
  }
  if (order.lines.some((l) => l.status === "preparing" || l.status === "ready")) {
    details.push(`Items already in the kitchen keep cooking and go to ${target.code}.`);
  }
  if (target.reserved) {
    details.push(`${target.code} is reserved. If a booking is due, the move is refused.`);
  }
  return {
    title: `Move ${order.number} from ${from} to ${target.code}?`,
    details,
    confirmLabel: `Move to ${target.code}`,
  };
}

/** "Merge ORD-0042 (T4) into this ticket?" */
export function mergeConfirm(
  order: Pick<Order, "number">,
  sources: readonly OrderTarget[],
): ConfirmCopy {
  const details: string[] = [];
  const tables = sources.filter((s) => !s.takeaway).map((s) => s.label);
  if (sources.length === 1) {
    details.push(
      sources[0].itemCount > 0
        ? `Its ${items(sources[0].itemCount)} ${sources[0].itemCount === 1 ? "moves" : "move"} to ${order.number}.`
        : "It has no items yet.",
    );
  } else {
    details.push(`Their items move to ${order.number}.`);
  }
  if (tables.length) {
    details.push(
      `${listCodes(tables)} join${tables.length === 1 ? "s" : ""} this ticket and stay${tables.length === 1 ? "s" : ""} occupied.`,
    );
  }
  details.push("This can't be undone on the POS.");
  const title =
    sources.length === 1
      ? `Merge ${sources[0].number} (${sources[0].label}) into this ticket?`
      : `Merge ${sources.length} tickets (${sources.map((s) => s.label).join(", ")}) into this ticket?`;
  return { title, details, confirmLabel: "Merge" };
}

/** "Move 2 items to T5?" / "Move 1 item to ORD-0042 (T4)?" */
export function moveLinesConfirm(
  order: Pick<Order, "number" | "table" | "table_label" | "lines">,
  lineIds: readonly string[],
  target: MoveTarget,
  floor: readonly FloorRow[] = [],
): ConfirmCopy {
  const n = lineIds.length;
  const details: string[] = [];
  if (target.kind === "table") {
    details.push(`A new ticket opens on ${target.code}.`);
    if (target.reserved) {
      details.push(`${target.code} is reserved. If a booking is due, the move is refused.`);
    }
  }
  if (movesWholeOrder(order, lineIds)) {
    details.push(
      order.table
        ? `That's every item: ${order.number} closes and ${primaryTableCode(order, floor)} is freed.`
        : `That's every item: ${order.number} closes.`,
    );
  }
  const moving = new Set(lineIds);
  if (order.lines.some((l) => moving.has(l.id) && (l.status === "preparing" || l.status === "ready"))) {
    details.push("Items already in the kitchen keep cooking for the new table.");
  }
  return {
    title: `Move ${items(n)} to ${targetLabel(target)}?`,
    details,
    confirmLabel: `Move ${items(n)}`,
  };
}

export function confirmCopy(
  order: Order,
  action: TableMoveAction,
  floor: readonly FloorRow[] = [],
): ConfirmCopy {
  switch (action.kind) {
    case "move_table":
      return moveTableConfirm(order, action.table, floor);
    case "merge":
      return mergeConfirm(order, action.sources);
    case "move_lines":
      return moveLinesConfirm(order, action.lineIds, action.target, floor);
  }
}

// ---- request bodies ---------------------------------------------------------------------

export function moveTableBody(tableId: string): MoveTableBody {
  if (!tableId) throw new Error("Pick a table");
  return { table_id: tableId };
}

/** Distinct sources, never the target itself, 1–5 of them. */
export function mergeBody(targetOrderId: string, orderIds: readonly string[]): MergeBody {
  const ids = [...new Set(orderIds)].filter((id) => id && id !== targetOrderId);
  if (ids.length === 0) throw new Error("Pick a ticket to merge");
  if (ids.length > MERGE_MAX_SOURCES) {
    throw new Error(`Merge at most ${MERGE_MAX_SOURCES} tickets at a time`);
  }
  return { order_ids: ids };
}

/** Exactly one of `to_order_id` / `to_table_id`. */
export function moveLinesBody(lineIds: readonly string[], target: MoveTarget): MoveLinesBody {
  const line_ids = [...new Set(lineIds)].filter(Boolean);
  if (line_ids.length === 0) throw new Error("Tick the items to move");
  return target.kind === "order"
    ? { line_ids, to_order_id: target.id }
    : { line_ids, to_table_id: target.id };
}

export function tableMoveRequest(orderId: string, action: TableMoveAction): TableMoveRequest {
  const base = `/orders/${orderId}`;
  switch (action.kind) {
    case "move_table":
      return { kind: "move_table", path: `${base}/move-table/`, body: moveTableBody(action.table.id) };
    case "merge":
      return {
        kind: "merge",
        path: `${base}/merge/`,
        body: mergeBody(
          orderId,
          action.sources.map((s) => s.id),
        ),
      };
    case "move_lines":
      return {
        kind: "move_lines",
        path: `${base}/move-lines/`,
        body: moveLinesBody(action.lineIds, action.target),
      };
  }
}

// ---- outcome ----------------------------------------------------------------------------

/** After move-lines: open the target ticket when the source was emptied (now `merged`). */
export function moveLinesNavigateTo(result: MoveLinesResult): string | null {
  return isOrderMerged(result.from_order.status) ? `/pos/ticket/${result.to_order.id}` : null;
}

/** Status line shown on the ticket after a successful move. */
export function doneMessage(action: TableMoveAction, result: Order | MoveLinesResult): string {
  switch (action.kind) {
    case "move_table":
      return "number" in result ? `Moved ${result.number} to ${action.table.code}` : `Moved to ${action.table.code}`;
    case "merge":
      return action.sources.length === 1
        ? `Merged ${action.sources[0].number} into this ticket`
        : `Merged ${action.sources.length} tickets into this ticket`;
    case "move_lines": {
      const to = "to_order" in result ? result.to_order : null;
      const where =
        action.target.kind === "table"
          ? `${action.target.code}${to ? ` (${to.number})` : ""}`
          : action.target.number;
      return `Moved ${items(action.lineIds.length)} to ${where}`;
    }
  }
}

// ---- floor ------------------------------------------------------------------------------

/**
 * Floor tile copy for a joined table: "Joined · ORD-0042" and "with T4". Null when the table
 * is not joined (or the API predates table moves).
 */
export function floorJoin(row: FloorRow): { order: string; withTables: string } | null {
  const others = (row.joined_with ?? []).filter(Boolean);
  if (!row.current_order_id || others.length === 0) return null;
  return {
    order: row.current_order_number ? `Joined · ${row.current_order_number}` : "Joined",
    withTables: `with ${listCodes(others)}`,
  };
}
