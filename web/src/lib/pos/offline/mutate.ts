import { api, ApiError } from "@/lib/pos/api";

import {
  enqueueOrderCreateForTable,
  enqueueOutbox,
  findPendingOrderCreate,
  IDEMPOTENCY_HEADER,
  newClientUuid,
} from "./outbox";
import { takeawayPendingKey } from "./openedTickets";
import { setPendingTable } from "./pendingTables";

/**
 * Try live API. On network failure, enqueue for later flush.
 *
 * The online attempt and every replay carry `Idempotency-Key: <client_uuid>`, so a
 * request that reached the server but whose response was lost is applied only once
 * (docs/v2/types/offline.md).
 */
export async function mutateOrQueue<T>(opts: {
  path: string;
  method?: string;
  body?: unknown;
  kind: string;
  client_uuid?: string;
  table_id?: string;
  /** order.create: open /ticket after successful sync */
  open_after_sync?: boolean;
  /**
   * Extra dependency keys for the outbox (e.g. the order id for `/orders/lines/<id>/…`
   * jobs) so the job replays in order with the rest of that ticket. Without it, a
   * line-only job conservatively waits for / holds all `/orders/` jobs.
   */
  scope?: string | string[];
}): Promise<
  | { data: T; queued?: false }
  | { queued: true; client_uuid: string; alreadyQueued?: boolean }
> {
  const client_uuid = opts.client_uuid || newClientUuid();
  const body =
    opts.body && typeof opts.body === "object"
      ? { ...(opts.body as object), client_uuid }
      : opts.body;
  const openAfter =
    opts.open_after_sync ?? (opts.kind === "order.create" ? true : false);

  // One order.create per table: while one is queued, never open a second order online.
  if (opts.kind === "order.create" && opts.table_id) {
    const queued = await findPendingOrderCreate(opts.table_id);
    if (queued) {
      const q = await enqueueOrderCreateForTable(opts.table_id);
      return { queued: true, client_uuid: q.client_uuid, alreadyQueued: true };
    }
  }

  try {
    if (typeof navigator !== "undefined" && !navigator.onLine) {
      throw new ApiError(0, "network_error", "Offline");
    }
    const data = await api<T>(opts.path, {
      method: opts.method || "POST",
      body,
      headers: { [IDEMPOTENCY_HEADER]: client_uuid },
    });
    return { data };
  } catch (err) {
    const isNet =
      err instanceof ApiError && (err.status === 0 || err.code === "network_error");
    if (!isNet) throw err;

    if (opts.kind === "order.create" && opts.table_id) {
      const q = await enqueueOrderCreateForTable(
        opts.table_id,
        client_uuid,
        body && typeof body === "object" ? (body as Record<string, unknown>) : undefined,
      );
      return {
        queued: true,
        client_uuid: q.client_uuid,
        alreadyQueued: q.alreadyQueued,
      };
    }

    await enqueueOutbox({
      client_uuid,
      method: opts.method || "POST",
      path: opts.path,
      body,
      kind: opts.kind,
      table_id: opts.table_id ?? null,
      open_after_sync: openAfter,
      scope: opts.scope ?? null,
    });
    if (opts.table_id) {
      await setPendingTable(opts.table_id, client_uuid);
    } else if (opts.kind === "order.create" && openAfter) {
      await setPendingTable(takeawayPendingKey(client_uuid), client_uuid);
    }
    return { queued: true, client_uuid, alreadyQueued: false };
  }
}
