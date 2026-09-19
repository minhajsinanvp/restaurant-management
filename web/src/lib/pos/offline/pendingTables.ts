import { offlineDb, type PendingTable } from "./db";

export async function getPendingTable(tableId: string): Promise<PendingTable | undefined> {
  return offlineDb.pendingTables.get(tableId);
}

export async function listPendingTableIds(): Promise<string[]> {
  return offlineDb.pendingTables.toCollection().primaryKeys() as Promise<string[]>;
}

export async function setPendingTable(tableId: string, client_uuid: string) {
  await offlineDb.pendingTables.put({
    table_id: tableId,
    client_uuid,
    created_at: new Date().toISOString(),
  });
}

export async function clearPendingTable(tableId: string) {
  await offlineDb.pendingTables.delete(tableId);
}

export async function clearPendingByClientUuid(client_uuid: string) {
  await offlineDb.pendingTables.where("client_uuid").equals(client_uuid).delete();
}
