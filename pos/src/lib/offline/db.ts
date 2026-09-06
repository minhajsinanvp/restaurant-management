import Dexie, { type EntityTable } from "dexie";

import type { FloorRow, MenuItem } from "@/lib/types";

export type OutboxStatus = "pending" | "syncing" | "done" | "error";

export type OutboxRow = {
  id?: number;
  client_uuid: string;
  method: string;
  path: string;
  body: unknown;
  kind: string;
  status: OutboxStatus;
  last_error: string;
  created_at: string;
};

export type CacheMeta = {
  id: string; // "pos"
  menu_items: MenuItem[];
  floor: FloorRow[];
  cached_at: string;
};

class PosOfflineDb extends Dexie {
  outbox!: EntityTable<OutboxRow, "id">;
  cache!: EntityTable<CacheMeta, "id">;

  constructor() {
    super("meelmate_pos_offline");
    this.version(1).stores({
      outbox: "++id, status, created_at, client_uuid",
      cache: "id",
    });
  }
}

export const offlineDb = new PosOfflineDb();
