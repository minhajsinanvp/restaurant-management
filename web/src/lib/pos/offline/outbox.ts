import { api, ApiError } from "@/lib/pos/api";

import { offlineDb, type OutboxRow } from "./db";
import { emitInvoiceResolved } from "./invoiceResolved";
import { emitOpenedTickets, type OpenedTicket } from "./openedTickets";
import {
  clearPendingByClientUuid,
  clearPendingTable,
  setPendingTable,
} from "./pendingTables";
import { saveReadyTickets } from "./readyTickets";

export async function enqueueOutbox(entry: {
  client_uuid: string;
  method: string;
  path: string;
  body: unknown;
  kind: string;
  table_id?: string | null;
  open_after_sync?: boolean;
}): Promise<number> {
  const id = await offlineDb.outbox.add({
    ...entry,
    table_id: entry.table_id ?? null,
    open_after_sync: entry.open_after_sync ?? false,
    status: "pending",
    last_error: "",
    created_at: new Date().toISOString(),
  });
  return id as number;
}

/** Existing unfinished order.create for this table (blocks double-tap). */
export async function findPendingOrderCreate(
  tableId: string,
): Promise<OutboxRow | undefined> {
  const rows = await offlineDb.outbox
    .where("table_id")
    .equals(tableId)
    .filter(
      (r) =>
        r.kind === "order.create" &&
        (r.status === "pending" || r.status === "error" || r.status === "syncing"),
    )
    .first();
  return rows;
}

export async function pendingCount(): Promise<number> {
  return offlineDb.outbox
    .where("status")
    .anyOf(["pending", "error", "syncing"])
    .count();
}

export async function listPending(): Promise<OutboxRow[]> {
  return offlineDb.outbox
    .where("status")
    .anyOf(["pending", "error"])
    .sortBy("created_at");
}

export async function listOutboxJobs(): Promise<OutboxRow[]> {
  return offlineDb.outbox
    .where("status")
    .anyOf(["pending", "error", "syncing"])
    .sortBy("created_at");
}

export async function retryOutbox(id: number) {
  await offlineDb.outbox.update(id, { status: "pending", last_error: "" });
}

export async function dismissOutbox(id: number) {
  await offlineDb.outbox.delete(id);
}

export async function retryAllFailed() {
  const failed = await offlineDb.outbox.where("status").equals("error").toArray();
  for (const row of failed) {
    if (row.id) await retryOutbox(row.id);
  }
}

/** Replace provisional invoice UUID in pending pay/close paths after bill sync. */
export async function rewriteProvisionalInvoicePaths(
  provisionalId: string,
  realInvoiceId: string,
) {
  if (!provisionalId || provisionalId === realInvoiceId) return;
  const jobs = await offlineDb.outbox
    .where("status")
    .anyOf(["pending", "error", "syncing"])
    .toArray();
  for (const job of jobs) {
    if (!job.id || !job.path.includes(provisionalId)) continue;
    await offlineDb.outbox.update(job.id, {
      path: job.path.split(provisionalId).join(realInvoiceId),
    });
  }
}

function tableIdFromBody(body: unknown): string | null {
  if (body && typeof body === "object" && "table_id" in body) {
    const id = (body as { table_id?: unknown }).table_id;
    return typeof id === "string" ? id : null;
  }
  return null;
}

function orderIdFromData(data: unknown): string | null {
  if (data && typeof data === "object" && "id" in data) {
    const id = (data as { id?: unknown }).id;
    return typeof id === "string" ? id : null;
  }
  return null;
}

function invoiceIdFromOrderData(data: unknown): string | null {
  if (data && typeof data === "object" && "invoice" in data) {
    const id = (data as { invoice?: unknown }).invoice;
    return typeof id === "string" ? id : null;
  }
  return null;
}

export type FlushResult = {
  flushed: number;
  failed: number;
  openedTickets: OpenedTicket[];
};

/** Replay HTTP + record on sync ledger. */
export async function flushOutbox(): Promise<FlushResult> {
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    return { flushed: 0, failed: 0, openedTickets: [] };
  }

  const rows = await listPending();
  let flushed = 0;
  let failed = 0;
  const openedTickets: OpenedTicket[] = [];

  for (const row of rows) {
    if (!row.id) continue;
    await offlineDb.outbox.update(row.id, { status: "syncing", last_error: "" });
    try {
      const data = await api(row.path, {
        method: row.method,
        body: row.body,
      });
      try {
        await api("/sync/transactions/", {
          method: "POST",
          body: {
            transactions: [
              {
                client_uuid: row.client_uuid,
                kind: row.kind,
                payload: { path: row.path, method: row.method, body: row.body },
              },
            ],
          },
        });
      } catch {
        /* ledger optional */
      }
      await offlineDb.outbox.update(row.id, { status: "done" });
      if (row.kind === "order.create") {
        const tid = row.table_id || tableIdFromBody(row.body);
        if (tid) await clearPendingTable(tid);
        await clearPendingByClientUuid(row.client_uuid);
        const orderId = orderIdFromData(data);
        if (row.open_after_sync && orderId) {
          openedTickets.push({
            orderId,
            tableId: tid,
            client_uuid: row.client_uuid,
          });
        }
      }
      if (row.kind === "order.bill") {
        const realInvoiceId = invoiceIdFromOrderData(data);
        if (realInvoiceId) {
          await rewriteProvisionalInvoicePaths(row.client_uuid, realInvoiceId);
          emitInvoiceResolved({
            provisionalId: row.client_uuid,
            invoiceId: realInvoiceId,
            orderId: orderIdFromData(data),
          });
        }
      }
      flushed += 1;
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "flush failed";
      await offlineDb.outbox.update(row.id, {
        status: "error",
        last_error: message,
      });
      failed += 1;
      if (err instanceof ApiError && err.status !== 0) break;
    }
  }

  await offlineDb.outbox.where("status").equals("done").delete();
  if (openedTickets.length > 0) {
    await saveReadyTickets(openedTickets);
  }
  emitOpenedTickets(openedTickets);
  return { flushed, failed, openedTickets };
}

export function newClientUuid(): string {
  return crypto.randomUUID();
}

/**
 * Queue or reuse a single order.create per table.
 * Returns existing client_uuid if already pending (no second job).
 */
export async function enqueueOrderCreateForTable(tableId: string): Promise<{
  client_uuid: string;
  alreadyQueued: boolean;
}> {
  const existing = await findPendingOrderCreate(tableId);
  if (existing) {
    if (existing.id && !existing.open_after_sync) {
      await offlineDb.outbox.update(existing.id, { open_after_sync: true });
    }
    await setPendingTable(tableId, existing.client_uuid);
    return { client_uuid: existing.client_uuid, alreadyQueued: true };
  }
  const client_uuid = newClientUuid();
  await enqueueOutbox({
    client_uuid,
    method: "POST",
    path: "/orders/",
    body: { table_id: tableId, client_uuid },
    kind: "order.create",
    table_id: tableId,
    open_after_sync: true,
  });
  await setPendingTable(tableId, client_uuid);
  return { client_uuid, alreadyQueued: false };
}
