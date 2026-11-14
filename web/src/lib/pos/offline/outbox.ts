import { isInvalidTokenResponse } from "@/lib/apiCore";
import { api, ApiError } from "@/lib/pos/api";
import { getSession } from "@/lib/pos/session";

import { offlineDb, type OutboxRow } from "./db";
import { backoffMs, describeFailure } from "./failure";
import { emitInvoiceResolved } from "./invoiceResolved";
import { emitOpenedTickets, type OpenedTicket } from "./openedTickets";
import {
  clearPendingByClientUuid,
  clearPendingTable,
  setPendingTable,
} from "./pendingTables";
import { saveReadyTickets } from "./readyTickets";
import { DependencyTracker, isDue, jobScope, sortJobs } from "./scopes";

/** Header that makes every replay safe on the server (docs/v2/types/offline.md). */
export const IDEMPOTENCY_HEADER = "Idempotency-Key";

/** Marks an outbox resend, so a late-syncing cash payment doesn't kick the drawer (print-jobs.md). */
export const OFFLINE_REPLAY_HEADER = "X-Offline-Replay";

/** Who the outbox belongs to right now (signed-in POS user + tenant). */
export type OutboxOwner = { user_id: string; tenant_slug: string };

export function currentOutboxOwner(): OutboxOwner | null {
  const s = getSession();
  if (!s.token || !s.user?.id || !s.slug) return null;
  return { user_id: s.user.id, tenant_slug: s.slug };
}

function ownedBy(row: OutboxRow, owner: OutboxOwner | null): boolean {
  return (
    !!owner &&
    row.user_id === owner.user_id &&
    row.tenant_slug === owner.tenant_slug
  );
}

const OPEN_STATUSES = ["pending", "error", "syncing"] as const;

/** Fields reset when a job is (re)queued for an immediate attempt. */
const FRESH = {
  status: "pending" as const,
  last_error: "",
  attempts: 0,
  next_attempt_at: 0,
  error_status: null,
  error_code: "",
  error_hint: "",
};

/** Money-affecting jobs: never dismiss without an explicit confirm. */
export function isMoneyJob(kind: string): boolean {
  return (
    kind === "billing.pay" ||
    kind === "billing.close" ||
    kind === "order.bill" ||
    // quick-bill.md: one job makes, pays and closes a counter sale / settles an unpaid bill.
    kind === "order.quick_sale" ||
    kind === "billing.settle" ||
    // expenses.md: money paid out of the drawer.
    kind === "expense.create"
  );
}

function normalizeScope(scope: string | string[] | null | undefined): string[] | null {
  const list = (Array.isArray(scope) ? scope : scope ? [scope] : []).filter(
    (s): s is string => typeof s === "string" && s.length > 0,
  );
  return list.length ? list : null;
}

export async function enqueueOutbox(entry: {
  client_uuid: string;
  method: string;
  path: string;
  body: unknown;
  kind: string;
  table_id?: string | null;
  open_after_sync?: boolean;
  /** Extra dependency keys, e.g. the order id of a line job (see scopes.ts). */
  scope?: string | string[] | null;
}): Promise<number> {
  const owner = currentOutboxOwner();
  if (!owner) {
    throw new ApiError(401, "auth_required", "Sign in again to save this change.");
  }
  const id = await offlineDb.outbox.add({
    ...entry,
    ...FRESH,
    scope: normalizeScope(entry.scope),
    user_id: owner.user_id,
    tenant_slug: owner.tenant_slug,
    branch_id: getSession().branchId,
    table_id: entry.table_id ?? null,
    open_after_sync: entry.open_after_sync ?? false,
    created_at: new Date().toISOString(),
  });
  return id as number;
}

/** Existing unfinished order.create for this table (blocks double-tap). */
export async function findPendingOrderCreate(
  tableId: string,
): Promise<OutboxRow | undefined> {
  const owner = currentOutboxOwner();
  const rows = await offlineDb.outbox
    .where("table_id")
    .equals(tableId)
    .filter(
      (r) =>
        ownedBy(r, owner) &&
        r.kind === "order.create" &&
        (r.status === "pending" || r.status === "error" || r.status === "syncing"),
    )
    .first();
  return rows;
}

/** Unsynced jobs of the signed-in user. */
export async function pendingCount(): Promise<number> {
  const owner = currentOutboxOwner();
  return offlineDb.outbox
    .where("status")
    .anyOf([...OPEN_STATUSES])
    .filter((r) => ownedBy(r, owner))
    .count();
}

/** Unsynced jobs on this device that belong to someone else (or no one). */
export async function othersPendingCount(): Promise<number> {
  const owner = currentOutboxOwner();
  return offlineDb.outbox
    .where("status")
    .anyOf([...OPEN_STATUSES])
    .filter((r) => !ownedBy(r, owner))
    .count();
}

export async function listPending(): Promise<OutboxRow[]> {
  const owner = currentOutboxOwner();
  const rows = await offlineDb.outbox
    .where("status")
    .anyOf(["pending", "error"])
    .filter((r) => ownedBy(r, owner))
    .toArray();
  return sortJobs(rows);
}

export async function listOutboxJobs(): Promise<OutboxRow[]> {
  const owner = currentOutboxOwner();
  const rows = await offlineDb.outbox
    .where("status")
    .anyOf([...OPEN_STATUSES])
    .filter((r) => ownedBy(r, owner))
    .toArray();
  return sortJobs(rows);
}

async function ownedRow(id: number): Promise<OutboxRow | null> {
  const row = await offlineDb.outbox.get(id);
  return row && ownedBy(row, currentOutboxOwner()) ? row : null;
}

/** Send this job again on the next flush (clears the error and the backoff). */
export async function retryOutbox(id: number) {
  const row = await ownedRow(id);
  if (!row || row.status === "syncing") return;
  await offlineDb.outbox.update(id, { ...FRESH });
}

/** Permanently drop a queued change. UI must confirm first (esp. money jobs). */
export async function dismissOutbox(id: number) {
  if (!(await ownedRow(id))) return;
  await offlineDb.outbox.delete(id);
}

export async function retryAllFailed() {
  const owner = currentOutboxOwner();
  const failed = await offlineDb.outbox
    .where("status")
    .equals("error")
    .filter((r) => ownedBy(r, owner))
    .toArray();
  for (const row of failed) {
    if (row.id) await offlineDb.outbox.update(row.id, { ...FRESH });
  }
}

/** Replace provisional invoice UUID in pending pay/close paths after bill sync. */
export async function rewriteProvisionalInvoicePaths(
  provisionalId: string,
  realInvoiceId: string,
) {
  if (!provisionalId || provisionalId === realInvoiceId) return;
  const owner = currentOutboxOwner();
  const jobs = await offlineDb.outbox
    .where("status")
    .anyOf([...OPEN_STATUSES])
    .filter((r) => ownedBy(r, owner))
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
  /** Jobs applied (or confirmed already applied) this pass. */
  flushed: number;
  /** Jobs that hit a non-retryable error this pass (now `error`, wait for staff). */
  failed: number;
  /** Jobs that hit a retryable failure this pass (still `pending`, backing off). */
  retrying: number;
  /** Jobs not sent this pass: waiting on an earlier job, backing off, or in error. */
  held: number;
  openedTickets: OpenedTicket[];
};

export type FlushOptions = {
  /** Ignore backoff (back online, "Sync now"). Error jobs still need Retry. */
  force?: boolean;
};

const EMPTY: FlushResult = { flushed: 0, failed: 0, retrying: 0, held: 0, openedTickets: [] };

/** Rows left in `syncing` by a reload/redirect mid-request go back to pending. */
const STALE_SYNCING_MS = 2 * 60 * 1000;
const syncingSince = new Map<number, number>();

async function recoverStaleSyncing(owner: OutboxOwner) {
  const stuck = await offlineDb.outbox
    .where("status")
    .equals("syncing")
    .filter((r) => ownedBy(r, owner))
    .toArray();
  const now = Date.now();
  for (const row of stuck) {
    if (!row.id) continue;
    const seen = syncingSince.get(row.id);
    if (seen === undefined) {
      syncingSince.set(row.id, now);
    } else if (now - seen > STALE_SYNCING_MS) {
      syncingSince.delete(row.id);
      // Same Idempotency-Key on the resend: the server replays if it already applied it.
      await offlineDb.outbox.update(row.id, { status: "pending", last_error: "", next_attempt_at: 0 });
    }
  }
}

/** In-tab flush lock: the online event and the 8s timer must not both replay. */
let flushInFlight: Promise<FlushResult> | null = null;

/** Replay the signed-in user's jobs (only theirs). */
export function flushOutbox(opts: FlushOptions = {}): Promise<FlushResult> {
  if (flushInFlight) return flushInFlight;
  flushInFlight = flushOutboxUnlocked(opts).finally(() => {
    flushInFlight = null;
  });
  return flushInFlight;
}

async function flushOutboxUnlocked({ force = false }: FlushOptions): Promise<FlushResult> {
  if (typeof navigator !== "undefined" && !navigator.onLine) return { ...EMPTY, openedTickets: [] };
  const owner = currentOutboxOwner();
  if (!owner) {
    // Signed out / token expired: keep jobs until the same user signs back in.
    return { ...EMPTY, openedTickets: [] };
  }
  const session = getSession();
  await recoverStaleSyncing(owner);

  const rows = await listOutboxJobs();
  const result: FlushResult = { ...EMPTY, openedTickets: [] };
  const tracker = new DependencyTracker();

  for (const listed of rows) {
    if (!listed.id) continue;
    // Re-read from Dexie: an earlier job in this flush (order.bill) may have rewritten
    // this row's path (provisional invoice id → real id) or finished/dismissed it.
    const row = await offlineDb.outbox.get(listed.id);
    if (!row || !row.id || row.status === "done") continue;
    const scope = jobScope(row);
    if (!isDue(row, Date.now(), force) || tracker.waitingOn(scope) !== null) {
      // Not sent now; anything later that shares its order/invoice/table waits too.
      tracker.hold(row.id, scope);
      result.held += 1;
      continue;
    }
    // Session may have changed mid-flush (logout / expiry / user switch).
    const now = currentOutboxOwner();
    if (!now || now.user_id !== owner.user_id || now.tenant_slug !== owner.tenant_slug) {
      break;
    }
    await offlineDb.outbox.update(row.id, { status: "syncing" });
    let data: unknown;
    try {
      data = await api(row.path, {
        method: row.method,
        body: replayBody(row),
        headers: { [IDEMPOTENCY_HEADER]: row.client_uuid, [OFFLINE_REPLAY_HEADER]: "1" },
        slug: owner.tenant_slug,
        token: session.token,
        branchId: row.branch_id !== undefined ? row.branch_id : session.branchId,
      });
    } catch (err) {
      // api() clears the session when the token is rejected (401 / invalid token).
      if (
        (err instanceof ApiError && isInvalidTokenResponse(err.status, err.message)) ||
        !currentOutboxOwner()
      ) {
        // Token expired: put the job back untouched; it flushes after re-login.
        await offlineDb.outbox.update(row.id, { status: "pending" });
        break;
      }
      const failure = describeFailure(err);
      tracker.hold(row.id, scope);
      if (failure.retryable) {
        const attempts = (row.attempts ?? 0) + 1;
        await offlineDb.outbox.update(row.id, {
          status: "pending",
          attempts,
          next_attempt_at: Date.now() + backoffMs(attempts),
          last_error: failure.message,
          error_status: failure.status,
          error_code: failure.code,
          error_hint: failure.hint,
        });
        result.retrying += 1;
        if (failure.stopPass) break;
      } else {
        await offlineDb.outbox.update(row.id, {
          status: "error",
          last_error: failure.message,
          error_status: failure.status,
          error_code: failure.code,
          error_hint: failure.hint,
        });
        result.failed += 1;
      }
      continue;
    }

    await offlineDb.outbox.update(row.id, { status: "done" });
    if (row.kind === "order.create") {
      const tid = row.table_id || tableIdFromBody(row.body);
      if (tid) await clearPendingTable(tid);
      await clearPendingByClientUuid(row.client_uuid);
      const orderId = orderIdFromData(data);
      if (row.open_after_sync && orderId) {
        result.openedTickets.push({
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
    result.flushed += 1;
  }

  await offlineDb.outbox.where("status").equals("done").delete();
  if (result.openedTickets.length > 0) {
    await saveReadyTickets(result.openedTickets);
  }
  emitOpenedTickets(result.openedTickets);
  return result;
}

/**
 * Payments always replay with an idempotency key (billing.md): rows queued before keys
 * existed fall back to their outbox client_uuid, so a replay never pays twice.
 */
function replayBody(row: OutboxRow): unknown {
  if (row.kind !== "billing.pay" || !row.body || typeof row.body !== "object") return row.body;
  const body = row.body as Record<string, unknown>;
  if (typeof body.idempotency_key === "string" && body.idempotency_key) return body;
  return { ...body, idempotency_key: row.client_uuid };
}

export function newClientUuid(): string {
  return crypto.randomUUID();
}

/**
 * Queue or reuse a single order.create per table.
 * Returns existing client_uuid if already pending (no second job). A new job uses
 * `preferredUuid` when given (the key of a failed online attempt, so a replay of a
 * request that did reach the server dedupes instead of opening a second order).
 */
export async function enqueueOrderCreateForTable(
  tableId: string,
  preferredUuid?: string,
  /** Body of that online attempt (same request on replay); default `{table_id, client_uuid}`. */
  body?: Record<string, unknown>,
): Promise<{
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
  const client_uuid = preferredUuid || newClientUuid();
  await enqueueOutbox({
    client_uuid,
    method: "POST",
    path: "/orders/",
    body: body && preferredUuid ? { ...body, client_uuid } : { table_id: tableId, client_uuid },
    kind: "order.create",
    table_id: tableId,
    open_after_sync: true,
  });
  await setPendingTable(tableId, client_uuid);
  return { client_uuid, alreadyQueued: false };
}
