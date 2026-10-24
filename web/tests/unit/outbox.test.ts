// POS offline outbox (lib/pos/offline/*) on fake-indexeddb, with the real session + POS
// api client and fetch mocked. Money/offline replay rules live here (offline.md).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/apiCore";
import { offlineDb } from "@/lib/pos/offline/db";
import { backoffMs, describeFailure } from "@/lib/pos/offline/failure";
import { mutateOrQueue } from "@/lib/pos/offline/mutate";
import {
  dismissOutbox,
  enqueueOrderCreateForTable,
  enqueueOutbox,
  flushOutbox,
  isMoneyJob,
  listOutboxJobs,
  othersPendingCount,
  pendingCount,
  retryAllFailed,
  retryOutbox,
} from "@/lib/pos/offline/outbox";
import { getPendingTable } from "@/lib/pos/offline/pendingTables";
import { listReadyTickets } from "@/lib/pos/offline/readyTickets";
import { jobScope, waitingMap } from "@/lib/pos/offline/scopes";
import { clearSession, getSession, setBranchId, setSession } from "@/lib/pos/session";

type Call = { path: string; method: string; body: unknown; headers: Record<string, string> };

const calls: Call[] = [];
/** Per-path responder; default = 200 ok echo. */
let responder: (c: Call) => Response | Promise<Response> = () => ok({});

function ok(data: unknown): Response {
  return new Response(JSON.stringify({ ok: true, data }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}
function fail(status: number, code: string, message: string): Response {
  return new Response(JSON.stringify({ ok: false, error: { code, message } }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const USER_A = { id: "user-a", email: "a@democafe.test", role: "cashier" };
const USER_B = { id: "user-b", email: "b@democafe.test", role: "cashier" };

// Real-looking ids: the outbox derives dependencies from UUIDs in the path.
const O1 = "11111111-1111-4111-8111-111111111111";
const O2 = "22222222-2222-4222-8222-222222222222";
const L1 = "33333333-3333-4333-8333-333333333333";
const I1 = "44444444-4444-4444-8444-444444444444";
const I2 = "55555555-5555-4555-8555-555555555555";
const T1 = "66666666-6666-4666-8666-666666666666";

function signIn(user = USER_A, slug = "democafe", token = `tok-${user.id}`) {
  setSession(slug, token, user);
}

function job(over: Partial<Parameters<typeof enqueueOutbox>[0]> = {}) {
  return {
    client_uuid: crypto.randomUUID(),
    method: "POST",
    path: "/orders/1/items/",
    body: { qty: 1 },
    kind: "order.items",
    ...over,
  };
}

/** Enqueue jobs with distinct created_at (oldest first). */
async function enqueueAll(...entries: Parameters<typeof enqueueOutbox>[0][]): Promise<number[]> {
  const ids: number[] = [];
  for (const e of entries) {
    ids.push(await enqueueOutbox(e));
    await new Promise((r) => setTimeout(r, 2));
  }
  return ids;
}

/** Business calls only (exclude the legacy sync ledger, which must no longer be hit). */
function businessCalls() {
  return calls.filter((c) => !c.path.endsWith("/sync/transactions/"));
}

beforeEach(async () => {
  localStorage.clear();
  sessionStorage.clear();
  calls.length = 0;
  responder = () => ok({});
  await Promise.all([
    offlineDb.outbox.clear(),
    offlineDb.pendingTables.clear(),
    offlineDb.readyTickets.clear(),
  ]);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const c: Call = {
        path: String(url).replace(/^.*\/api\/v1/, ""),
        method: init.method || "GET",
        body: init.body ? JSON.parse(String(init.body)) : undefined,
        headers: init.headers as Record<string, string>,
      };
      calls.push(c);
      return responder(c);
    }),
  );
});

afterEach(() => {
  vi.useRealTimers();
});

describe("isMoneyJob", () => {
  it("flags pay / close / bill as money jobs", () => {
    expect(isMoneyJob("billing.pay")).toBe(true);
    expect(isMoneyJob("billing.close")).toBe(true);
    expect(isMoneyJob("order.bill")).toBe(true);
    expect(isMoneyJob("order.quick_sale")).toBe(true);
    expect(isMoneyJob("billing.settle")).toBe(true);
    expect(isMoneyJob("order.items")).toBe(false);
    expect(isMoneyJob("order.create")).toBe(false);
  });
});

describe("enqueue + per-user scoping", () => {
  it("refuses to queue without a signed-in user", async () => {
    await expect(enqueueOutbox(job())).rejects.toBeInstanceOf(ApiError);
    expect(await offlineDb.outbox.count()).toBe(0);
  });

  it("stamps owner, tenant and branch on the row", async () => {
    signIn();
    setBranchId("branch-1");
    const id = await enqueueOutbox(job());
    const row = await offlineDb.outbox.get(id);
    expect(row).toMatchObject({
      user_id: "user-a",
      tenant_slug: "democafe",
      branch_id: "branch-1",
      status: "pending",
      attempts: 0,
      next_attempt_at: 0,
      error_status: null,
    });
  });

  it("counts and lists only the signed-in user's jobs", async () => {
    signIn(USER_A);
    await enqueueOutbox(job());
    await enqueueOutbox(job());
    signIn(USER_B);
    await enqueueOutbox(job());

    expect(await pendingCount()).toBe(1);
    expect(await othersPendingCount()).toBe(2);
    expect(await listOutboxJobs()).toHaveLength(1);

    signIn(USER_A);
    expect(await pendingCount()).toBe(2);
    expect(await othersPendingCount()).toBe(1);
  });

  it("scopes by tenant too (same user id, different shop)", async () => {
    signIn(USER_A, "democafe");
    await enqueueOutbox(job());
    signIn(USER_A, "othercafe");
    expect(await pendingCount()).toBe(0);
    expect(await othersPendingCount()).toBe(1);
  });

  it("cannot retry or dismiss another user's job", async () => {
    signIn(USER_A);
    const id = await enqueueOutbox(job({ kind: "billing.pay" }));
    await offlineDb.outbox.update(id, { status: "error", last_error: "x", error_status: 400 });
    signIn(USER_B);
    await retryOutbox(id);
    await dismissOutbox(id);
    expect(await offlineDb.outbox.get(id)).toMatchObject({ status: "error", user_id: "user-a" });
  });
});

describe("flushOutbox", () => {
  it("replays only the owner's jobs, oldest first, with their token, then deletes them", async () => {
    signIn(USER_B);
    await enqueueOutbox(job({ path: "/b/1/" }));
    signIn(USER_A);
    await enqueueAll(job({ path: "/a/1/" }), job({ path: "/a/2/" }));

    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 2, failed: 0 });
    expect(businessCalls().map((c) => c.path)).toEqual(["/a/1/", "/a/2/"]);
    for (const c of businessCalls()) {
      expect(c.headers.Authorization).toBe("Token tok-user-a");
      expect(c.headers["X-Tenant-Slug"]).toBe("democafe");
    }
    // Done rows removed; B's job untouched.
    const left = await offlineDb.outbox.toArray();
    expect(left).toHaveLength(1);
    expect(left[0]).toMatchObject({ user_id: "user-b", status: "pending" });
  });

  it("sends Idempotency-Key = client_uuid on every replay and never posts the legacy ledger", async () => {
    signIn();
    const a = job({ path: `/orders/${O1}/lines/` });
    const b = job({ path: `/orders/${O2}/send-kitchen/` });
    await enqueueAll(a, b);
    await flushOutbox();
    expect(businessCalls().map((c) => c.headers["Idempotency-Key"])).toEqual([
      a.client_uuid,
      b.client_uuid,
    ]);
    // Late cash payments must not kick the drawer open (print-jobs.md).
    expect(businessCalls().map((c) => c.headers["X-Offline-Replay"])).toEqual(["1", "1"]);
    expect(calls.filter((c) => c.path === "/sync/transactions/")).toHaveLength(0);
  });

  it("replays the branch the job was queued on, not the current one", async () => {
    signIn();
    setBranchId("branch-1");
    await enqueueOutbox(job());
    setBranchId("branch-2");
    await flushOutbox();
    expect(businessCalls()[0].headers["X-Branch-Id"]).toBe("branch-1");
  });

  it("does nothing while offline", async () => {
    signIn();
    await enqueueOutbox(job());
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    expect(await flushOutbox()).toMatchObject({ flushed: 0, failed: 0 });
    expect(calls).toHaveLength(0);
    expect(await pendingCount()).toBe(1);
  });

  it("keeps jobs when signed out (they flush after the same user signs back in)", async () => {
    signIn();
    await enqueueOutbox(job());
    clearSession();
    expect(await flushOutbox()).toMatchObject({ flushed: 0 });
    expect(calls).toHaveLength(0);
    signIn();
    expect(await flushOutbox()).toMatchObject({ flushed: 1 });
  });

  it("on 401 puts the job back to pending, stops, and clears the session", async () => {
    signIn();
    await enqueueAll(job({ path: "/a/1/" }), job({ path: "/a/2/" }));
    responder = () => fail(401, "not_authenticated", "Invalid token.");

    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 0, failed: 0 });
    expect(businessCalls()).toHaveLength(1);
    expect(getSession().token).toBeNull();
    const rows = await offlineDb.outbox.toArray();
    expect(rows.map((r) => r.status)).toEqual(["pending", "pending"]);
    expect(rows.every((r) => r.last_error === "")).toBe(true);
  });

  it("flush lock: concurrent calls share one replay (no double-post)", async () => {
    signIn();
    await enqueueOutbox(job({ kind: "billing.pay", path: "/billing/invoices/i1/pay/" }));
    const p1 = flushOutbox();
    const p2 = flushOutbox();
    expect(p2).toBe(p1);
    const [r1, r2] = await Promise.all([p1, p2]);
    expect(r1).toBe(r2);
    expect(businessCalls()).toHaveLength(1);
    // Lock is released afterwards.
    const p3 = flushOutbox();
    expect(p3).not.toBe(p1);
    await p3;
  });

  it("recovers rows stuck in `syncing` only after they stay stuck > 2 min", async () => {
    signIn();
    const stuck = job({ path: "/stuck/" });
    const id = await enqueueOutbox(stuck);
    await offlineDb.outbox.update(id, { status: "syncing" });

    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-10-13T10:00:00Z"));
    await flushOutbox(); // first sighting
    expect((await offlineDb.outbox.get(id))?.status).toBe("syncing");
    expect(businessCalls()).toHaveLength(0);

    vi.setSystemTime(new Date("2026-10-13T10:01:00Z"));
    await flushOutbox(); // 1 min: still in flight as far as we know
    expect((await offlineDb.outbox.get(id))?.status).toBe("syncing");

    vi.setSystemTime(new Date("2026-10-13T10:02:30Z"));
    const res = await flushOutbox(); // > 2 min: back to pending and replayed
    expect(res.flushed).toBe(1);
    expect(businessCalls().map((c) => c.path)).toEqual(["/stuck/"]);
    // Same key as the lost attempt: the server replays instead of applying twice.
    expect(businessCalls()[0].headers["Idempotency-Key"]).toBe(stuck.client_uuid);
    expect(await offlineDb.outbox.get(id)).toBeUndefined();
  });

  // Regression (2026-10-13): flush used a pre-loop snapshot, so a pay queued against a
  // provisional invoice id replayed with the stale path (404). Rows are now re-read
  // from Dexie right before replay.
  it("order.bill swaps the provisional invoice id in queued pay jobs (same flush)", async () => {
    signIn();
    const billUuid = crypto.randomUUID();
    await enqueueAll(
      job({ client_uuid: billUuid, kind: "order.bill", path: `/orders/${O1}/bill/` }),
      job({
        kind: "billing.pay",
        path: `/billing/invoices/${billUuid}/payments/`,
        body: { method: "cash", amount: "120.00" },
      }),
    );
    responder = (c) =>
      c.path === `/orders/${O1}/bill/` ? ok({ id: O1, invoice: "inv-real" }) : ok({});

    const res = await flushOutbox();
    expect(res.flushed).toBe(2);
    expect(businessCalls().map((c) => c.path)).toEqual([
      `/orders/${O1}/bill/`,
      "/billing/invoices/inv-real/payments/",
    ]);
    // Payments always replay with an idempotency key (falls back to the job's client_uuid).
    expect(businessCalls()[1].body).toMatchObject({ method: "cash", amount: "120.00" });
    expect(typeof (businessCalls()[1].body as { idempotency_key?: unknown }).idempotency_key).toBe(
      "string",
    );
  });

  it("order.bill rewrite reaches the stored pay job; it never hits the provisional id", async () => {
    signIn();
    const billUuid = crypto.randomUUID();
    const [, payId] = await enqueueAll(
      job({ client_uuid: billUuid, kind: "order.bill", path: `/orders/${O1}/bill/` }),
      job({ kind: "billing.pay", path: `/billing/invoices/${billUuid}/payments/` }),
    );
    responder = (c) => {
      if (c.path === `/orders/${O1}/bill/`) return ok({ id: O1, invoice: "inv-real" });
      if (c.path.includes(billUuid)) return fail(404, "not_found", "Invoice not found");
      return ok({});
    };
    expect(await flushOutbox()).toMatchObject({ flushed: 2, failed: 0 });
    expect(businessCalls().some((c) => c.path.includes(billUuid))).toBe(false);
    expect(await offlineDb.outbox.get(payId)).toBeUndefined(); // done rows are removed
  });

  it("order.create with open_after_sync releases the seat hold and records a ready ticket", async () => {
    signIn();
    const { client_uuid } = await enqueueOrderCreateForTable("t1");
    expect(await getPendingTable("t1")).toMatchObject({ client_uuid });
    responder = (c) => (c.path === "/orders/" ? ok({ id: "order-9" }) : ok({}));

    const res = await flushOutbox();
    expect(res.openedTickets).toEqual([{ orderId: "order-9", tableId: "t1", client_uuid }]);
    expect(await getPendingTable("t1")).toBeUndefined();
    expect(await listReadyTickets()).toMatchObject([{ order_id: "order-9", table_id: "t1" }]);
  });
});

describe("flushOutbox: a failure never stalls unrelated jobs", () => {
  it("a 400 on one order marks it error and the next order still syncs", async () => {
    signIn();
    await enqueueAll(
      job({ path: `/orders/${O1}/lines/`, kind: "order.add_line" }),
      job({ path: `/orders/${O2}/lines/`, kind: "order.add_line" }),
    );
    responder = (c) =>
      c.path === `/orders/${O1}/lines/` ? fail(400, "order_error", "Item unavailable") : ok({});

    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 1, failed: 1 });
    expect(businessCalls().map((c) => c.path)).toEqual([
      `/orders/${O1}/lines/`,
      `/orders/${O2}/lines/`,
    ]);
    const [left] = await offlineDb.outbox.toArray();
    expect(left).toMatchObject({
      path: `/orders/${O1}/lines/`,
      status: "error",
      last_error: "Rejected: Item unavailable",
      error_status: 400,
      error_code: "order_error",
    });
    expect(left.error_hint).toMatch(/Retry/);
  });

  it("jobs on the same order keep strict order behind a failed one", async () => {
    signIn();
    await enqueueAll(
      job({ path: `/orders/${O1}/lines/`, kind: "order.add_line" }),
      job({ path: `/orders/${O1}/send-kitchen/`, kind: "order.send_kitchen" }),
      job({ path: `/orders/${O2}/send-kitchen/`, kind: "order.send_kitchen" }),
    );
    responder = (c) =>
      c.path === `/orders/${O1}/lines/` ? fail(400, "order_error", "Item unavailable") : ok({});

    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 1, failed: 1, held: 1 });
    expect(businessCalls().map((c) => c.path)).toEqual([
      `/orders/${O1}/lines/`,
      `/orders/${O2}/send-kitchen/`,
    ]);
    const rows = await listOutboxJobs();
    expect(rows.map((r) => [r.path, r.status])).toEqual([
      [`/orders/${O1}/lines/`, "error"],
      [`/orders/${O1}/send-kitchen/`, "pending"],
    ]);
    expect(waitingMap(rows).get(rows[1].id!)).toBe(rows[0].id);
  });

  it("an error job is not re-sent automatically; Retry re-sends it with the same key", async () => {
    signIn();
    const a = job({ path: `/orders/${O1}/lines/` });
    const [id] = await enqueueAll(a, job({ path: `/orders/${O1}/send-kitchen/` }));
    responder = () => fail(400, "order_error", "Item unavailable");
    await flushOutbox();
    expect(businessCalls()).toHaveLength(1);

    await flushOutbox(); // still error: neither it nor its dependent is sent
    await flushOutbox({ force: true }); // force skips backoff, not errors
    expect(businessCalls()).toHaveLength(1);

    responder = () => ok({});
    await retryOutbox(id);
    expect(await offlineDb.outbox.get(id)).toMatchObject({
      status: "pending",
      last_error: "",
      error_status: null,
      error_hint: "",
    });
    expect(await flushOutbox()).toMatchObject({ flushed: 2 });
    expect(businessCalls().map((c) => c.headers["Idempotency-Key"]).slice(0, 2)).toEqual([
      a.client_uuid,
      a.client_uuid,
    ]);
    expect(await pendingCount()).toBe(0);
  });

  it("retryAllFailed requeues every error job of the user", async () => {
    signIn();
    const ids = await enqueueAll(job({ path: `/orders/${O1}/lines/` }), job({ path: `/orders/${O2}/lines/` }));
    responder = () => fail(409, "invoice_closed", "closed");
    await flushOutbox();
    await retryAllFailed();
    for (const id of ids) expect((await offlineDb.outbox.get(id))?.status).toBe("pending");
  });

  it("a network error keeps the job pending with backoff and ends the pass", async () => {
    signIn();
    const [id] = await enqueueAll(job({ path: `/orders/${O1}/lines/` }), job({ path: `/orders/${O2}/lines/` }));
    responder = (c) => {
      if (c.path === `/orders/${O1}/lines/`) throw new TypeError("Failed to fetch");
      return ok({});
    };
    const before = Date.now();
    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 0, failed: 0, retrying: 1 });
    expect(businessCalls()).toHaveLength(1); // the connection is down: stop this pass
    const row = await offlineDb.outbox.get(id);
    expect(row).toMatchObject({
      status: "pending",
      attempts: 1,
      error_status: 0,
      error_code: "network_error",
      last_error: "Couldn't reach MeelMate.",
    });
    expect(row!.next_attempt_at).toBeGreaterThanOrEqual(before + backoffMs(1));

    // Next tick: the failed job is backing off, the unrelated one goes through.
    const next = await flushOutbox();
    expect(next).toMatchObject({ flushed: 1, held: 1 });
    expect(businessCalls().map((c) => c.path)).toEqual([
      `/orders/${O1}/lines/`,
      `/orders/${O2}/lines/`,
    ]);
    // Back online / Sync now: force ignores the backoff.
    responder = () => ok({});
    expect(await flushOutbox({ force: true })).toMatchObject({ flushed: 1 });
    expect(await pendingCount()).toBe(0);
  });

  it("a 500 retries with growing backoff; unrelated jobs continue in the same pass", async () => {
    signIn();
    const [id] = await enqueueAll(
      job({ path: `/billing/invoices/${I1}/close/`, kind: "billing.close" }),
      job({ path: `/billing/invoices/${I1}/pricing/` }),
      job({ path: `/billing/invoices/${I2}/close/`, kind: "billing.close" }),
    );
    responder = (c) =>
      c.path === `/billing/invoices/${I1}/close/` ? fail(500, "server_error", "boom") : ok({});

    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-10-17T10:00:00Z"));
    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 1, retrying: 1, held: 1 });
    expect(businessCalls().map((c) => c.path)).toEqual([
      `/billing/invoices/${I1}/close/`,
      `/billing/invoices/${I2}/close/`,
    ]);
    expect(await offlineDb.outbox.get(id)).toMatchObject({
      status: "pending",
      attempts: 1,
      next_attempt_at: Date.now() + 10_000,
    });

    vi.setSystemTime(new Date("2026-10-17T10:00:11Z"));
    await flushOutbox();
    expect(await offlineDb.outbox.get(id)).toMatchObject({
      attempts: 2,
      next_attempt_at: Date.now() + 20_000,
    });
    expect(businessCalls().filter((c) => c.path.includes(`${I1}/pricing`))).toHaveLength(0);
  });

  it("a 429 stops the pass (don't make throttling worse)", async () => {
    signIn();
    await enqueueAll(job({ path: `/orders/${O1}/lines/` }), job({ path: `/orders/${O2}/lines/` }));
    responder = () => fail(429, "throttled", "slow down");
    expect(await flushOutbox()).toMatchObject({ retrying: 1 });
    expect(businessCalls()).toHaveLength(1);
  });

  it("403 manager approval: clear reason + next step; same-order jobs wait, others go", async () => {
    signIn();
    await enqueueAll(
      job({ path: `/orders/lines/${L1}/quantity/`, kind: "order.set_line_quantity", scope: O1 }),
      job({ path: `/orders/${O1}/bill/`, kind: "order.bill" }),
      job({ path: `/orders/${O2}/lines/`, kind: "order.add_line" }),
    );
    responder = (c) =>
      c.path.includes(L1)
        ? fail(403, "manager_approval_required", "Manager approval required for this action.")
        : ok({});

    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 1, failed: 1, held: 1 });
    expect(businessCalls().map((c) => c.path)).toEqual([
      `/orders/lines/${L1}/quantity/`,
      `/orders/${O2}/lines/`,
    ]);
    const [qty] = await listOutboxJobs();
    expect(qty).toMatchObject({
      status: "error",
      error_status: 403,
      error_code: "manager_approval_required",
      last_error: "Needs a manager PIN.",
    });
    expect(qty.error_hint).toMatch(/manager/i);
  });

  it("a line job without scope holds later /orders/ jobs but not other bills", async () => {
    signIn();
    await enqueueAll(
      job({ path: `/orders/lines/${L1}/quantity/`, kind: "order.set_line_quantity" }),
      job({ path: `/orders/${O2}/send-kitchen/` }),
      job({ path: `/billing/invoices/${I2}/close/`, kind: "billing.close" }),
    );
    responder = (c) => (c.path.includes(L1) ? fail(400, "order_error", "nope") : ok({}));
    expect(await flushOutbox()).toMatchObject({ flushed: 1, failed: 1, held: 1 });
    expect(businessCalls().map((c) => c.path)).toEqual([
      `/orders/lines/${L1}/quantity/`,
      `/billing/invoices/${I2}/close/`,
    ]);
  });

  it("dependencies are transitive: failed add line → held bill → held pay on the provisional id", async () => {
    signIn();
    const billUuid = crypto.randomUUID();
    await enqueueAll(
      job({ path: `/orders/${O1}/lines/`, kind: "order.add_line" }),
      job({ client_uuid: billUuid, path: `/orders/${O1}/bill/`, kind: "order.bill" }),
      job({ path: `/billing/invoices/${billUuid}/payments/`, kind: "billing.pay" }),
    );
    responder = () => fail(400, "order_error", "nope");
    expect(await flushOutbox()).toMatchObject({ failed: 1, held: 2 });
    expect(businessCalls()).toHaveLength(1);
  });

  it("409 closed bill / idempotency conflict get their own explanation", async () => {
    signIn();
    await enqueueAll(
      job({ path: `/billing/invoices/${I1}/pricing/` }),
      job({ path: `/billing/invoices/${I2}/close/` }),
    );
    responder = (c) =>
      c.path.includes(I1)
        ? fail(409, "invoice_closed", "This bill is already closed")
        : fail(409, "idempotency_conflict", "used for a different request");
    expect(await flushOutbox()).toMatchObject({ failed: 2 });
    const [closed, conflict] = await listOutboxJobs();
    expect(closed.last_error).toBe("This bill is already closed.");
    expect(closed.error_hint).toMatch(/Refund/);
    expect(conflict.last_error).toMatch(/already saved a different change/);
  });

  it("legacy `error` rows (queued before classification) are retried once automatically", async () => {
    signIn();
    const id = await enqueueOutbox(job({ path: `/orders/${O1}/lines/` }));
    await offlineDb.outbox.update(id, { status: "error", last_error: "flush failed" });
    await offlineDb.outbox.where("id").equals(id).modify((r) => {
      delete r.error_status;
    });
    expect(await flushOutbox()).toMatchObject({ flushed: 1 });
  });
});

describe("mutateOrQueue", () => {
  it("sends Idempotency-Key online and queues the same key on a network failure", async () => {
    signIn();
    responder = () => {
      throw new TypeError("Failed to fetch");
    };
    const res = await mutateOrQueue({
      path: `/orders/${O1}/lines/`,
      body: { menu_item_id: "m1", quantity: "1" },
      kind: "order.add_line",
      scope: O1,
    });
    expect(res).toMatchObject({ queued: true });
    const key = (res as { client_uuid: string }).client_uuid;
    expect(calls[0].headers["Idempotency-Key"]).toBe(key);
    const [row] = await listOutboxJobs();
    expect(row).toMatchObject({ client_uuid: key, scope: [O1] });

    responder = () => ok({ id: O1 });
    await flushOutbox();
    expect(calls[1].headers["Idempotency-Key"]).toBe(key);
    expect(calls[1].body).toEqual(calls[0].body); // same request → server replays, not 409
  });

  it("does not queue on a server rejection (caller shows the error)", async () => {
    signIn();
    responder = () => fail(400, "order_error", "Item unavailable");
    await expect(
      mutateOrQueue({ path: `/orders/${O1}/lines/`, body: {}, kind: "order.add_line" }),
    ).rejects.toBeInstanceOf(ApiError);
    expect(await pendingCount()).toBe(0);
  });

  it("table order.create: the queued job reuses the online attempt's key and body", async () => {
    signIn();
    responder = () => {
      throw new TypeError("Failed to fetch");
    };
    const res = await mutateOrQueue({
      path: "/orders/",
      body: { table_id: T1 },
      kind: "order.create",
      table_id: T1,
    });
    const key = (res as { client_uuid: string }).client_uuid;
    expect(calls[0].headers["Idempotency-Key"]).toBe(key);
    const [row] = await listOutboxJobs();
    expect(row.client_uuid).toBe(key);
    expect(row.body).toEqual(calls[0].body);
  });

  it("while a table's order.create is queued, a second tap never opens one online", async () => {
    signIn();
    const first = await enqueueOrderCreateForTable(T1);
    const res = await mutateOrQueue({
      path: "/orders/",
      body: { table_id: T1 },
      kind: "order.create",
      table_id: T1,
    });
    expect(res).toEqual({ queued: true, client_uuid: first.client_uuid, alreadyQueued: true });
    expect(calls).toHaveLength(0);
  });
});

describe("enqueueOrderCreateForTable", () => {
  it("dedupes a double-tap into a single order.create", async () => {
    signIn();
    const a = await enqueueOrderCreateForTable("t1");
    const b = await enqueueOrderCreateForTable("t1");
    expect(a.alreadyQueued).toBe(false);
    expect(b).toEqual({ client_uuid: a.client_uuid, alreadyQueued: true });
    expect(await offlineDb.outbox.where("kind").equals("order.create").count()).toBe(1);
  });

  it("does not dedupe against another user's pending create", async () => {
    signIn(USER_B);
    const b = await enqueueOrderCreateForTable("t1");
    signIn(USER_A);
    const a = await enqueueOrderCreateForTable("t1");
    expect(a.alreadyQueued).toBe(false);
    expect(a.client_uuid).not.toBe(b.client_uuid);
  });
});

describe("failure classification + scopes", () => {
  const err = (status: number, code: string, message = "m") => new ApiError(status, code, message);

  it.each([
    [0, "network_error", true, true],
    [408, "http_error", true, false],
    [429, "throttled", true, true],
    [500, "server_error", true, false],
    [502, "bad_response", true, true],
    [503, "http_error", true, true],
    [200, "bad_response", true, true],
    [400, "validation_error", false, false],
    [403, "manager_approval_required", false, false],
    [403, "role_forbidden", false, false],
    [404, "not_found", false, false],
    [409, "invoice_closed", false, false],
    [409, "invoice_void", false, false],
    [409, "idempotency_conflict", false, false],
  ])("%i %s → retryable=%s stopPass=%s", (status, code, retryable, stopPass) => {
    const f = describeFailure(err(status, code));
    expect(f).toMatchObject({ retryable, stopPass, status, code });
    expect(f.message.length).toBeGreaterThan(0);
    expect(f.hint.length).toBeGreaterThan(0);
  });

  it.each(["tenant_suspended", "subscription_expired"])(
    "403 %s keeps the job and shows the account message, not a permission error",
    (code) => {
      const f = describeFailure(err(403, code, "Your MeelMate plan has ended."));
      expect(f.retryable).toBe(false);
      expect(f.message).toBe("Your MeelMate plan has ended.");
      expect(f.hint).toMatch(/Don't dismiss/);
    },
  );

  it("unknown errors are retried", () => {
    expect(describeFailure(new Error("x")).retryable).toBe(true);
  });

  it("backoff doubles from 10 s and caps at 5 min", () => {
    expect([1, 2, 3, 4, 5, 6, 12].map(backoffMs)).toEqual([
      10_000, 20_000, 40_000, 80_000, 160_000, 300_000, 300_000,
    ]);
  });

  it("scope keys: path UUIDs, explicit scope, bill/create client_uuid, table", () => {
    const bill = jobScope({
      path: `/orders/${O1}/bill/`,
      kind: "order.bill",
      client_uuid: I1,
      table_id: null,
      body: {},
    });
    expect(bill.keys.sort()).toEqual([O1, I1].sort());
    const create = jobScope({
      path: "/orders/",
      kind: "order.create",
      client_uuid: I2,
      table_id: null,
      body: { table_id: T1 },
    });
    expect(create.keys.sort()).toEqual([I2, T1].sort());
    const line = jobScope({
      path: `/orders/lines/${L1}/quantity/`,
      kind: "order.set_line_quantity",
      client_uuid: "x",
      table_id: null,
      body: {},
    });
    expect(line).toMatchObject({ keys: [L1], lineOnly: true, orderJob: true });
    const scoped = jobScope({
      path: `/orders/lines/${L1}/quantity/`,
      kind: "order.set_line_quantity",
      client_uuid: "x",
      table_id: null,
      body: {},
      scope: [O1],
    });
    expect(scoped).toMatchObject({ lineOnly: false });
    expect(scoped.keys.sort()).toEqual([L1, O1].sort());
  });
});
