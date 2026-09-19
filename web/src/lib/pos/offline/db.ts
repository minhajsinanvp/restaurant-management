import Dexie, { type EntityTable } from "dexie";

import type { FloorRow, MenuItem } from "@/lib/pos/types";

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
};

export type CacheMeta = {
  id: string;
  menu_items: MenuItem[];
  floor: FloorRow[];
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
