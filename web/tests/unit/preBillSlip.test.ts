import { act, createElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  latestPreBillJob,
  PRE_BILL_POLL_MS,
  preBillJobsPath,
  preBillSlip,
  preBillStamp,
  slipFailShort,
  usePreBillSlip,
  type PreBillSlip,
} from "@/lib/pos/preBillSlip";
import { preBillJobId } from "@/lib/pos/quickSale";
import type { PrintJobRow } from "@/lib/printing";

import { mount, type Mounted } from "./renderHelpers";

const ORDER = "11111111-2222-4333-8444-555555555555";
const BILL = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";
const OTHER_BILL = "99999999-bbbb-4ccc-8ddd-eeeeeeeeeeee";

function job(over: Partial<PrintJobRow> & { payload?: Record<string, unknown> } = {}): PrintJobRow {
  return {
    id: "j1",
    kind: "bill",
    status: "pending",
    payload: { is_provisional: true, invoice_id: BILL, total: "67.00" },
    invoice: null,
    order: ORDER,
    error_message: "",
    device_label: "",
    printed_at: null,
    queued_at: "2026-10-29T10:00:00Z",
    created_at: "2026-10-29T10:00:00Z",
    station: null,
    station_code: "",
    station_name: "",
    claimed_at: null,
    claimed_by: "",
    ...over,
  };
}

describe("latestPreBillJob / preBillSlip", () => {
  it("takes the newest pre-bill of this bill only", () => {
    const rows = [
      job({ id: "old", created_at: "2026-10-29T09:00:00Z", status: "printed" }),
      job({ id: "new", created_at: "2026-10-29T10:00:00Z" }),
      job({ id: "theirs", created_at: "2026-10-29T11:00:00Z", payload: { is_provisional: true, invoice_id: OTHER_BILL } }),
      job({ id: "tax", created_at: "2026-10-29T12:00:00Z", payload: { is_provisional: false, is_duplicate: false } }),
    ];
    expect(latestPreBillJob(rows, BILL)?.id).toBe("new");
    expect(latestPreBillJob(rows, "nope")).toBeNull();
  });

  it("maps job status to sending / printed / failed", () => {
    expect(preBillSlip(job({ status: "pending" }))?.state).toBe("sending");
    expect(preBillSlip(job({ status: "printing" }))?.state).toBe("sending");
    expect(preBillSlip(job({ status: "printed" }))).toEqual({ jobId: "j1", state: "printed", error: "" });
    expect(preBillSlip(job({ status: "failed", error_message: "Timed out after 15s waiting for printer" }))).toEqual({
      jobId: "j1",
      state: "failed",
      error: "Timed out after 15s waiting for printer",
    });
    expect(preBillSlip(job({ status: "cancelled" }))).toBeNull();
    expect(preBillSlip(null)).toBeNull();
  });

  it("asks for the order's bill jobs", () => {
    expect(preBillJobsPath(ORDER)).toBe(`/print-jobs/?order=${ORDER}&kind=bill&limit=10`);
  });

  it("gives the NOT PRINTED stamp a short reason, in the printer pill's words", () => {
    // print-jobs.md § Timeout: the server adds the pill's reason in brackets.
    expect(slipFailShort("Timed out after 5s waiting for printer (print app offline)")).toBe("Print app offline");
    expect(slipFailShort("Timed out after 5s waiting for printer (no print app)")).toBe("No print app");
    expect(slipFailShort("Timed out after 5s waiting for printer (printer offline)")).toBe("Printer offline");
    expect(
      slipFailShort("Timed out after 5s waiting for printer (printer offline: Bluetooth link down)"),
    ).toBe("Printer offline");
    // The apps looked fine but none answered: never "No print app" while the pill says it runs.
    expect(slipFailShort("Timed out after 5s waiting for printer")).toBe("No answer");
    expect(slipFailShort("No reply from print agent 120s after it took the job")).toBe("No answer");
    expect(slipFailShort("Printer offline: BlueTooth Printer not reachable (0xe00002d6).")).toBe("Printer offline");
    expect(
      slipFailShort("Bluetooth connect to 66-32-d8-85-fb-52 failed (0xe00002d6). Printer on and in range?"),
    ).toBe("Printer offline");
    expect(slipFailShort("USB printer not found (0x0416:0x5011). Plug in and power on.")).toBe("Printer offline");
    expect(slipFailShort("Render failed: bad payload")).toBe("Print failed");
    expect(slipFailShort("")).toBe("Print failed");
  });

  it("stamps the bill the same way on Counter and the ticket", () => {
    expect(preBillStamp({ state: "sending", error: "" })).toEqual({
      title: "Printing…",
      sub: "Please wait",
      tone: "sending",
    });
    expect(preBillStamp({ state: "printed", error: "" })).toEqual({ title: "Printed", sub: "Not paid", tone: "printed" });
    expect(
      preBillStamp({ state: "failed", error: "Timed out after 5s waiting for printer (printer offline)" }),
    ).toEqual({ title: "Not printed", sub: "Printer offline", tone: "failed" });
  });
});

describe("preBillJobId", () => {
  it("reads meta.pre_bill_job_id, null when nothing was queued", () => {
    expect(preBillJobId({ pre_bill_job_id: "j9", replayed: false })).toBe("j9");
    expect(preBillJobId({ pre_bill_job_id: null })).toBeNull();
    expect(preBillJobId({})).toBeNull();
    expect(preBillJobId(undefined)).toBeNull();
  });
});

// --- the hook --------------------------------------------------------------------------

let mounted: Mounted | null = null;
let jobs: PrintJobRow[] = [];
let polls = 0;
let done: PreBillSlip[] = [];
let watchRef: ((jobId: string, invoiceId: string) => void) | null = null;

function Probe(props: { invoiceId: string | null }) {
  const { slip, watch } = usePreBillSlip({
    orderId: ORDER,
    invoiceId: props.invoiceId,
    enabled: true,
    onDone: (s) => done.push(s),
  });
  watchRef = watch;
  return createElement("p", null, slip ? `${slip.state}${slip.error ? `: ${slip.error}` : ""}` : "none");
}

function ok(data: unknown) {
  return Promise.resolve(
    new Response(JSON.stringify({ ok: true, data, meta: { request_id: "rid-1" } }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.setItem("meelmate.pos.tenant_slug", "democafe");
  localStorage.setItem("meelmate.pos.token", "t0ken");
  jobs = [];
  polls = 0;
  done = [];
  watchRef = null;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url.includes("/print-jobs/?order=")) {
        polls += 1;
        return ok(jobs);
      }
      return ok(null);
    }),
  );
});

afterEach(() => {
  mounted?.unmount();
  mounted = null;
  document.body.innerHTML = "";
  localStorage.clear();
  vi.useRealTimers();
});

describe("usePreBillSlip", () => {
  it("shows sending at once after a tap, then printed, and says so once", async () => {
    mounted = mount(Probe, { invoiceId: BILL });
    await advance(0);
    expect(mounted.container.textContent).toBe("none");

    jobs = [];
    act(() => watchRef!("j1", BILL));
    expect(mounted.container.textContent).toBe("sending");
    await advance(0);
    expect(mounted.container.textContent).toBe("sending"); // not listed yet: still sending

    jobs = [job({ status: "printing" })];
    await advance(PRE_BILL_POLL_MS);
    expect(mounted.container.textContent).toBe("sending");

    jobs = [job({ status: "printed" })];
    await advance(PRE_BILL_POLL_MS);
    expect(mounted.container.textContent).toBe("printed");
    expect(done).toEqual([{ jobId: "j1", state: "printed", error: "" }]);
    const after = polls;
    await advance(PRE_BILL_POLL_MS * 4);
    expect(polls).toBe(after); // final → no more polls
    expect(done).toHaveLength(1);
  });

  it("reports a slip that timed out with the reason", async () => {
    jobs = [job({ status: "pending" })];
    mounted = mount(Probe, { invoiceId: BILL });
    await advance(0);
    expect(mounted.container.textContent).toBe("sending"); // still on its way after a reload

    jobs = [job({ status: "failed", error_message: "Timed out after 15s waiting for printer" })];
    await advance(PRE_BILL_POLL_MS);
    expect(mounted.container.textContent).toBe("failed: Timed out after 15s waiting for printer");
    expect(done.map((d) => d.state)).toEqual(["failed"]);
  });

  it("an old finished slip on open is shown but never reported", async () => {
    jobs = [job({ status: "failed", error_message: "Printer off" })];
    mounted = mount(Probe, { invoiceId: BILL });
    await advance(0);
    expect(mounted.container.textContent).toBe("failed: Printer off");
    await advance(PRE_BILL_POLL_MS * 3);
    expect(polls).toBe(1);
    expect(done).toEqual([]);
  });

  it("follows a slip of a bill the tap has just opened (page did not hold it yet)", async () => {
    mounted = mount(Probe, { invoiceId: null });
    await advance(0);
    jobs = [job({ status: "printed" })]; // the app was faster than the page
    act(() => watchRef!("j1", BILL));
    act(() => mounted!.root.render(createElement(Probe, { invoiceId: BILL })));
    await advance(0);
    expect(mounted.container.textContent).toBe("printed");
    expect(done).toEqual([{ jobId: "j1", state: "printed", error: "" }]);
  });

  it("does nothing without an open bill", async () => {
    mounted = mount(Probe, { invoiceId: null });
    await advance(PRE_BILL_POLL_MS * 2);
    expect(mounted.container.textContent).toBe("none");
    expect(polls).toBe(0);
  });
});
