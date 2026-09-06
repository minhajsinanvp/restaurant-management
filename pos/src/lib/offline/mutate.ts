import { api, ApiError } from "@/lib/api";

import { enqueueOutbox, newClientUuid } from "./outbox";

/**
 * Try live API. On network failure, enqueue for later flush.
 * Returns { data } or { queued: true, client_uuid }.
 */
export async function mutateOrQueue<T>(opts: {
  path: string;
  method?: string;
  body?: unknown;
  kind: string;
  client_uuid?: string;
}): Promise<{ data: T; queued?: false } | { queued: true; client_uuid: string }> {
  const client_uuid = opts.client_uuid || newClientUuid();
  const body =
    opts.body && typeof opts.body === "object"
      ? { ...(opts.body as object), client_uuid }
      : opts.body;

  try {
    if (typeof navigator !== "undefined" && !navigator.onLine) {
      throw new ApiError(0, "network_error", "Offline");
    }
    const data = await api<T>(opts.path, {
      method: opts.method || "POST",
      body,
    });
    return { data };
  } catch (err) {
    const isNet =
      err instanceof ApiError && (err.status === 0 || err.code === "network_error");
    if (!isNet) throw err;
    await enqueueOutbox({
      client_uuid,
      method: opts.method || "POST",
      path: opts.path,
      body,
      kind: opts.kind,
    });
    return { queued: true, client_uuid };
  }
}
