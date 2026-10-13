// POS offline outbox (lib/pos/offline/outbox.ts) on fake-indexeddb, with the real
// session + POS api client and fetch mocked. Money/offline replay rules live here.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/apiCore";
import { offlineDb } from "@/lib/pos/offline/db";
import {
  dismissOutbox,
  enqueueOrderCreateForTable,
  enqueueOutbox,
  flushOutbox,
  isMoneyJob,
  listOutboxJobs,
  othersPendingCount,
  pendingCount,
  retryOutbox,
} from "@/lib/pos/offline/outbox";
import { getPendingTable } from "@/lib/pos/offline/pendingTables";
import { listReadyTickets } from "@/lib/pos/offline/readyTickets";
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

/** Business calls only (exclude the optional sync ledger). */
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
    await offlineDb.outbox.update(id, { status: "error", last_error: "x" });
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
    await enqueueOutbox(job({ path: "/a/1/" }));
    await new Promise((r) => setTimeout(r, 2)); // distinct created_at
    await enqueueOutbox(job({ path: "/a/2/" }));

    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 2, failed: 0 });
    expect(businessCalls().map((c) => c.path)).toEqual(["/a/1/", "/a/2/"]);
    for (const c of businessCalls()) {
      expect(c.headers.Authorization).toBe("Token tok-user-a");
      expect(c.headers["X-Tenant-Slug"]).toBe("democafe");
    }
    // Ledger entry recorded per job.
    expect(calls.filter((c) => c.path === "/sync/transactions/")).toHaveLength(2);
    // Done rows removed; B's job untouched.
    const left = await offlineDb.outbox.toArray();
    expect(left).toHaveLength(1);
    expect(left[0]).toMatchObject({ user_id: "user-b", status: "pending" });
  });

  it("replays the branch the job was queued on, not the current one", async () => {
    signIn();
    setBranchId("branch-1");
    await enqueueOutbox(job());
    setBranchId("branch-2");
    await flushOutbox();
    expect(businessCalls()[0].headers["X-Branch-Id"]).toBe("branch-1");
  });

  it("a failing sync ledger does not fail the job", async () => {
    signIn();
    await enqueueOutbox(job());
    responder = (c) => (c.path === "/sync/transactions/" ? fail(500, "boom", "boom") : ok({}));
    const res = await flushOutbox();
    expect(res.flushed).toBe(1);
    expect(await offlineDb.outbox.count()).toBe(0);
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
    await enqueueOutbox(job({ path: "/a/1/" }));
    await new Promise((r) => setTimeout(r, 2));
    await enqueueOutbox(job({ path: "/a/2/" }));
    responder = () => fail(401, "not_authenticated", "Invalid token.");

    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 0, failed: 0 });
    expect(businessCalls()).toHaveLength(1);
    expect(getSession().token).toBeNull();
    const rows = await offlineDb.outbox.toArray();
    expect(rows.map((r) => r.status)).toEqual(["pending", "pending"]);
    expect(rows.every((r) => r.last_error === "")).toBe(true);
  });

  it("on a 4xx marks the job as error with the message and stops the queue", async () => {
    signIn();
    await enqueueOutbox(job({ path: "/a/1/" }));
    await new Promise((r) => setTimeout(r, 2));
    await enqueueOutbox(job({ path: "/a/2/" }));
    responder = (c) => (c.path === "/a/1/" ? fail(400, "validation_error", "Item unavailable") : ok({}));

    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 0, failed: 1 });
    // Current behaviour: one server rejection blocks the rest (BRAIN §5 Phase 2 item).
    expect(businessCalls().map((c) => c.path)).toEqual(["/a/1/"]);
    const [first, second] = await offlineDb.outbox.orderBy("created_at").toArray();
    expect(first).toMatchObject({ status: "error", last_error: "Item unavailable" });
    expect(second.status).toBe("pending");
  });

  it("on a network error marks the job as error and continues", async () => {
    signIn();
    await enqueueOutbox(job({ path: "/a/1/" }));
    await new Promise((r) => setTimeout(r, 2));
    await enqueueOutbox(job({ path: "/a/2/" }));
    responder = (c) => {
      if (c.path === "/a/1/") throw new TypeError("Failed to fetch");
      return ok({});
    };
    const res = await flushOutbox();
    expect(res).toMatchObject({ flushed: 1, failed: 1 });
    const rows = await offlineDb.outbox.toArray();
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ path: "/a/1/", status: "error" });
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
    const id = await enqueueOutbox(job({ path: "/stuck/" }));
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
    expect(await offlineDb.outbox.get(id)).toBeUndefined();
  });

  // Regression (2026-10-13): flush used a pre-loop snapshot, so a pay queued against a
  // provisional invoice id replayed with the stale path (404). Rows are now re-read
  // from Dexie right before replay.
  it("order.bill swaps the provisional invoice id in queued pay jobs (same flush)", async () => {
    signIn();
    const billUuid = crypto.randomUUID();
    await enqueueOutbox(job({ client_uuid: billUuid, kind: "order.bill", path: "/orders/o1/bill/" }));
    await new Promise((r) => setTimeout(r, 2));
    await enqueueOutbox(
      job({ kind: "billing.pay", path: `/billing/invoices/${billUuid}/payments/`, body: { method: "cash", amount: "120.00" } }),
    );
    responder = (c) => (c.path === "/orders/o1/bill/" ? ok({ id: "o1", invoice: "inv-real" }) : ok({}));

    const res = await flushOutbox();
    expect(res.flushed).toBe(2);
    expect(businessCalls().map((c) => c.path)).toEqual([
      "/orders/o1/bill/",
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
    await enqueueOutbox(job({ client_uuid: billUuid, kind: "order.bill", path: "/orders/o1/bill/" }));
    await new Promise((r) => setTimeout(r, 2));
    const payId = await enqueueOutbox(
      job({ kind: "billing.pay", path: `/billing/invoices/${billUuid}/payments/` }),
    );
    responder = (c) => {
      if (c.path === "/orders/o1/bill/") return ok({ id: "o1", invoice: "inv-real" });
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
