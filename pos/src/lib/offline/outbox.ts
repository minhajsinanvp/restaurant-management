import { api, ApiError } from "@/lib/api";

import { offlineDb, type OutboxRow } from "./db";

export async function enqueueOutbox(entry: {
  client_uuid: string;
  method: string;
  path: string;
  body: unknown;
  kind: string;
}): Promise<number> {
  const id = await offlineDb.outbox.add({
    ...entry,
    status: "pending",
    last_error: "",
    created_at: new Date().toISOString(),
  });
  return id as number;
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
        /* ledger optional — mutation already applied */
      }
      await offlineDb.outbox.update(row.id, { status: "done" });
      flushed += 1;
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "flush failed";
      await offlineDb.outbox.update(row.id, {
        status: "error",
        last_error: message,
      });
      failed += 1;
      // stop on first hard failure to preserve order
      if (err instanceof ApiError && err.status !== 0) break;
    }
  }

  // prune done rows older than keep-all for now — delete done
  await offlineDb.outbox.where("status").equals("done").delete();
  return { flushed, failed };
}

export function newClientUuid(): string {
  return crypto.randomUUID();
}
