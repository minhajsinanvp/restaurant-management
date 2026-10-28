// One shared poll for the POS top bar and the bill strip (docs/v2/types/quick-bill.md § Top bar).
import { createElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { publishLiveFloor, refreshLiveFloor, resetLiveFloor, useLiveFloor, type LiveFloor } from "@/lib/pos/liveFloor";

import { flush, mount, type Mounted } from "./renderHelpers";

let calls: string[] = [];

function signIn(slug = "democafe", token = "tok1") {
  localStorage.setItem("meelmate.pos.tenant_slug", slug);
  localStorage.setItem("meelmate.pos.token", token);
  localStorage.setItem("meelmate.pos.user", JSON.stringify({ id: "u1", email: "u@x", role: "cashier" }));
}

let seen: (LiveFloor | null)[] = [];

/** Let the fetches and the store's re-render finish, then check. */
async function settled(check: () => void) {
  await vi.waitFor(async () => {
    await flush();
    check();
  });
}

function Probe({ enabled, tables }: { enabled: boolean; tables?: boolean }) {
  seen.push(useLiveFloor({ enabled, tables }));
  return createElement("span");
}

describe("liveFloor", () => {
  let mounted: Mounted[] = [];

  beforeEach(() => {
    resetLiveFloor();
    localStorage.clear();
    calls = [];
    seen = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        calls.push(url.replace(/^.*\/api\/v1/, ""));
        const data = url.includes("/tables/floor/")
          ? [{ table: { id: "t1", code: "T1", name: "T1", display_name: "T1", capacity: 2, status: "free" }, current_order_id: null, current_order_number: null }]
          : [{ id: "o1", number: "ORD-1", status: "open", table: null, table_label: "Takeaway", invoice: null, lines: [] }];
        return new Response(JSON.stringify({ ok: true, data }), { status: 200, headers: { "Content-Type": "application/json" } });
      }),
    );
    signIn();
  });

  afterEach(() => {
    for (const m of mounted) m.unmount();
    mounted = [];
    resetLiveFloor();
  });

  it("the bar alone asks for the open orders only", async () => {
    mounted.push(mount(Probe, { enabled: true }));
    await settled(() => expect(seen.at(-1)?.orders.map((o) => o.id)).toEqual(["o1"]));
    expect(calls).toEqual(["/orders/?active=1"]);
    expect(seen.at(-1)?.floor).toBeNull();
  });

  it("the strip mounting during the bar's fetch still gets the floor at once", async () => {
    mounted.push(mount(Probe, { enabled: true }));
    mounted.push(mount(Probe, { enabled: true, tables: true }));
    await settled(() => expect(seen.at(-1)?.floor?.map((r) => r.table.code)).toEqual(["T1"]));
    expect(calls).toEqual(["/orders/?active=1", "/orders/?active=1", "/tables/floor/", "/orders/totals/"]);
  });

  it("a fresh snapshot is not fetched again; force does", async () => {
    publishLiveFloor({ orders: [], floor: null });
    mounted.push(mount(Probe, { enabled: true }));
    await flush();
    expect(calls).toEqual([]);
    await refreshLiveFloor(true);
    expect(calls).toEqual(["/orders/?active=1"]);
  });

  it("another sign-in never sees the last one's lists", async () => {
    publishLiveFloor({ orders: [], floor: [] });
    signIn("othershop", "tok2");
    mounted.push(mount(Probe, { enabled: false }));
    expect(seen.at(-1)).toBeNull();
    mounted.push(mount(Probe, { enabled: true }));
    expect(seen.at(-1)).toBeNull();
  });
});
