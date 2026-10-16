import type { OutboxRow } from "./db";

/**
 * Outbox dependency ordering (docs/v2/types/offline.md, Flush step 3).
 *
 * Jobs that touch the same order / invoice / provisional id / table replay in strict
 * order; a stuck job (error, in flight, backing off, failed this pass) holds only the
 * jobs that share one of its keys. Unrelated jobs keep flowing.
 */
export type JobScope = {
  /** Lower-cased dependency keys. */
  keys: string[];
  /** Path starts with `/orders/`. */
  orderJob: boolean;
  /**
   * `/orders/lines/<id>/…` with no explicit scope: its order is unknown, so it waits for
   * any earlier held `/orders/` job and holds every later one (safe default).
   */
  lineOnly: boolean;
};

const UUID_RE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;

type ScopedRow = Pick<OutboxRow, "path" | "kind" | "client_uuid" | "table_id" | "scope" | "body">;

function tableIdFromBody(body: unknown): string | null {
  if (body && typeof body === "object" && "table_id" in body) {
    const id = (body as { table_id?: unknown }).table_id;
    return typeof id === "string" && id ? id : null;
  }
  return null;
}

export function jobScope(row: ScopedRow): JobScope {
  const keys = new Set<string>();
  const path = (row.path || "").split("?")[0];
  for (const m of path.matchAll(UUID_RE)) keys.add(m[0].toLowerCase());
  const explicit = (Array.isArray(row.scope) ? row.scope : row.scope ? [row.scope] : []).filter(
    (k): k is string => typeof k === "string" && k.length > 0,
  );
  for (const k of explicit) keys.add(k.toLowerCase());
  // order.bill's client_uuid is the provisional invoice id that queued pay/close paths use.
  if ((row.kind === "order.create" || row.kind === "order.bill") && row.client_uuid) {
    keys.add(row.client_uuid.toLowerCase());
  }
  const tableId = row.table_id || tableIdFromBody(row.body);
  if (tableId) keys.add(tableId.toLowerCase());
  const orderJob = path.startsWith("/orders/");
  const lineOnly = path.startsWith("/orders/lines/") && explicit.length === 0;
  return { keys: [...keys], orderJob, lineOnly };
}

/** Tracks held jobs while walking the queue oldest-first. */
export class DependencyTracker {
  private held = new Map<string, number>();
  private lineBarrier: number | null = null;
  private firstHeldOrderJob: number | null = null;

  /** Id of the earlier held job this one must wait for, or null when it may run. */
  waitingOn(scope: JobScope): number | null {
    for (const k of scope.keys) {
      const id = this.held.get(k);
      if (id !== undefined) return id;
    }
    if (scope.orderJob && this.lineBarrier !== null) return this.lineBarrier;
    if (scope.lineOnly && this.firstHeldOrderJob !== null) return this.firstHeldOrderJob;
    return null;
  }

  /** Mark a job as not finished: later jobs that share its scope must wait. */
  hold(id: number, scope: JobScope): void {
    for (const k of scope.keys) if (!this.held.has(k)) this.held.set(k, id);
    if (scope.lineOnly && this.lineBarrier === null) this.lineBarrier = id;
    if (scope.orderJob && this.firstHeldOrderJob === null) this.firstHeldOrderJob = id;
  }
}

/** Rows queued before failure classification (2026-10) kept auto-retrying `error`. */
export function isLegacyError(row: OutboxRow): boolean {
  return row.status === "error" && row.error_status === undefined;
}

/** May this row be sent now (ignoring dependencies)? */
export function isDue(row: OutboxRow, now: number, force = false): boolean {
  if (row.status === "pending") {
    return force || !row.next_attempt_at || row.next_attempt_at <= now;
  }
  return isLegacyError(row);
}

/** Oldest first; ties broken by local id so the order is stable. */
export function sortJobs<T extends Pick<OutboxRow, "created_at" | "id">>(rows: T[]): T[] {
  return [...rows].sort((a, b) =>
    a.created_at === b.created_at
      ? (a.id ?? 0) - (b.id ?? 0)
      : a.created_at < b.created_at
        ? -1
        : 1,
  );
}

/**
 * For the queue UI: which pending jobs wait for an earlier job (id → blocking id),
 * using the same rules the next flush pass will apply.
 */
export function waitingMap(rows: OutboxRow[], now = Date.now()): Map<number, number> {
  const tracker = new DependencyTracker();
  const waiting = new Map<number, number>();
  for (const row of sortJobs(rows)) {
    if (!row.id || row.status === "done") continue;
    const scope = jobScope(row);
    const blocker = tracker.waitingOn(scope);
    if (blocker !== null && row.status === "pending") waiting.set(row.id, blocker);
    if (blocker !== null || !isDue(row, now)) tracker.hold(row.id, scope);
  }
  return waiting;
}
