import { offlineDb, type ReadyTicketRow } from "./db";
import type { OpenedTicket } from "./openedTickets";

export async function saveReadyTickets(tickets: OpenedTicket[]) {
  if (tickets.length === 0) return;
  const now = new Date().toISOString();
  await offlineDb.readyTickets.bulkPut(
    tickets.map((t) => ({
      order_id: t.orderId,
      table_id: t.tableId,
      client_uuid: t.client_uuid,
      created_at: now,
    })),
  );
}

export async function listReadyTickets(): Promise<ReadyTicketRow[]> {
  return offlineDb.readyTickets.orderBy("created_at").toArray();
}

/** Take oldest ready ticket and remove it (or all if consumeAll). */
export async function consumeReadyTicket(): Promise<OpenedTicket | null> {
  const row = await offlineDb.readyTickets.orderBy("created_at").first();
  if (!row) return null;
  await offlineDb.readyTickets.delete(row.order_id);
  return {
    orderId: row.order_id,
    tableId: row.table_id,
    client_uuid: row.client_uuid,
  };
}

export async function clearReadyTicket(orderId: string) {
  await offlineDb.readyTickets.delete(orderId);
}
