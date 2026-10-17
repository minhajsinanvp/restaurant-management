import Dexie, { type EntityTable } from "dexie";

import type { FloorRow, KitchenNote, MenuItem } from "@/lib/pos/types";

export type OutboxStatus = "pending" | "syncing" | "done" | "error";

export type OutboxRow = {
  id?: number;
  client_uuid: string;
  method: string;
  path: string;
  body: unknown;
  kind: string;
  table_id: string | null;
  /** After flush of order.create, POS should open /ticket/<id>. */
  open_after_sync?: boolean;
  status: OutboxStatus;
  last_error: string;
  created_at: string;
  /**
   * Owner of the job (shared tablets). Only flushed while the same user of the
   * same tenant is signed in; never replayed with another user's token.
   * Rows queued before scoping (no owner) are never auto-flushed.
   */
  user_id?: string;
  tenant_slug?: string;
  /** X-Branch-Id at queue time, replayed as-is. */
  branch_id?: string | null;
  /**
   * Extra dependency keys (e.g. the order id of a `/orders/lines/<id>/…` job). Jobs that
   * share a key replay in strict order; see `scopes.ts` and docs/v2/types/offline.md.
   */
  scope?: string[] | null;
  /** Failed retryable attempts so far (drives the backoff). */
  attempts?: number;
  /** Epoch ms: a pending job is not replayed before this (backoff). 0 = now. */
  next_attempt_at?: number;
  /** HTTP status of the last failure (0 = network). Absent on rows queued before 2026-10. */
  error_status?: number | null;
  /** Server error code of the last failure (manager_approval_required, invoice_closed, …). */
  error_code?: string;
  /** Next step for staff, shown under `last_error`. */
  error_hint?: string;
};

export type CacheMeta = {
  id: string;
  menu_items: MenuItem[];
  floor: FloorRow[];
  /** Kitchen-note presets fetched with the menu (not indexed → no schema bump). */
  kitchen_notes?: KitchenNote[];
  cached_at: string;
};

/** Local seat hold while order.create waits in outbox. */
export type PendingTable = {
  table_id: string;
  client_uuid: string;
  created_at: string;
};

/** Synced order.create waiting for staff to open ticket (survives leave-floor). */
export type ReadyTicketRow = {
  order_id: string;
  table_id: string | null;
  client_uuid: string;
  created_at: string;
};

class PosOfflineDb extends Dexie {
  outbox!: EntityTable<OutboxRow, "id">;
  cache!: EntityTable<CacheMeta, "id">;
  pendingTables!: EntityTable<PendingTable, "table_id">;
  readyTickets!: EntityTable<ReadyTicketRow, "order_id">;

  constructor() {
    super("meelmate_pos_offline");
    this.version(1).stores({
      outbox: "++id, status, created_at, client_uuid",
      cache: "id",
    });
    this.version(2).stores({
      outbox: "++id, status, created_at, client_uuid, table_id, kind",
      cache: "id",
      pendingTables: "table_id, client_uuid",
    });
    this.version(3).stores({
      outbox: "++id, status, created_at, client_uuid, table_id, kind",
      cache: "id",
      pendingTables: "table_id, client_uuid",
      readyTickets: "order_id, client_uuid, created_at",
    });
  }
}

export const offlineDb = new PosOfflineDb();
