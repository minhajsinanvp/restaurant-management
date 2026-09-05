import { storage } from "./storage";

const QUEUE_KEY = "offline_order_queue_v1";

export type QueuedOrder = {
  client_key: string;
  table_id: string;
  table_name?: string;
  note?: string;
  items: {
    menu_item_id: string;
    name: string;
    unit_price: number;
    qty: number;
    portion: string;
    note?: string;
  }[];
  created_at: string;
};

export async function loadQueue(): Promise<QueuedOrder[]> {
  const raw = await storage.getItem(QUEUE_KEY);
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

async function saveQueue(items: QueuedOrder[]) {
  await storage.setItem(QUEUE_KEY, JSON.stringify(items));
}

export async function enqueueOrder(order: QueuedOrder) {
  const q = await loadQueue();
  if (q.some((x) => x.client_key === order.client_key)) return;
  q.push(order);
  await saveQueue(q);
}

export async function removeQueued(clientKey: string) {
  const q = await loadQueue();
  await saveQueue(q.filter((x) => x.client_key !== clientKey));
}

export async function flushQueue(
  post: (path: string, body: unknown) => Promise<unknown>,
): Promise<{ sent: number; failed: number }> {
  const q = await loadQueue();
  let sent = 0;
  let failed = 0;
  for (const item of q) {
    try {
      await post("/orders/", {
        table_id: item.table_id,
        ...(item.note ? { note: item.note } : {}),
        client_key: item.client_key,
        items: item.items.map(({ note, ...rest }) =>
          note ? { ...rest, note } : rest,
        ),
      });
      await removeQueued(item.client_key);
      sent += 1;
    } catch {
      failed += 1;
      // stop on first failure (likely still offline) to preserve order
      break;
    }
  }
  return { sent, failed };
}

export function newClientKey(): string {
  return `ck_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
}
