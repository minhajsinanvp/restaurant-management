import { api, ApiError } from "@/lib/api";

import { offlineDb, type OutboxRow } from "./db";
import { clearPendingByClientUuid, clearPendingTable, setPendingTable } from "./pendingTables";

export async function enqueueOutbox(entry: {
  client_uuid: string;
  method: string;
  path: string;
  body: unknown;
  kind: string;
  table_id?: string | null;
}): Promise<number> {
  const id = await offlineDb.outbox.add({
    ...entry,
    table_id: entry.table_id ?? null,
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
  return offlineDb.outbox.where("status").anyOf(["pending", "error", "syncing"]).count();
}

export async function listPending(): Promise<OutboxRow[]> {
  return offlineDb.outbox
    .where("status")
    .anyOf(["pending", "error"])
    .sortBy("created_at");
}

function tableIdFromBody(body: unknown): string | null {
  if (body && typeof body === "object" && "table_id" in body) {
    const id = (body as { table_id?: unknown }).table_id;
    return typeof id === "string" ? id : null;
  }
  return null;
}

/** Replay HTTP + record on sync ledger. */
export async function flushOutbox(): Promise<{ flushed: number; failed: number }> {
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    return { flushed: 0, failed: 0 };
  }

  const rows = await listPending();
  let flushed = 0;
  let failed = 0;

  for (const row of rows) {
    if (!row.id) continue;
    await offlineDb.outbox.update(row.id, { status: "syncing", last_error: "" });
    try {
      await api(row.path, {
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
        else await clearPendingByClientUuid(row.client_uuid);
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
  return { flushed, failed };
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
  });
  await setPendingTable(tableId, client_uuid);
  return { client_uuid, alreadyQueued: false };
}
