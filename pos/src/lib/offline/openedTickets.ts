/** Cross-component signal after offline order.create syncs. */
export type OpenedTicket = {
  orderId: string;
  tableId: string | null;
  client_uuid: string;
};

export const TICKETS_OPENED_EVENT = "meelmate:tickets-opened";

export function emitOpenedTickets(tickets: OpenedTicket[]) {
  if (typeof window === "undefined" || tickets.length === 0) return;
  window.dispatchEvent(
    new CustomEvent(TICKETS_OPENED_EVENT, { detail: tickets }),
  );
}

export function isTakeawayPendingKey(tableId: string): boolean {
  return tableId.startsWith("takeaway:");
}

export function takeawayPendingKey(client_uuid: string): string {
  return `takeaway:${client_uuid}`;
}
