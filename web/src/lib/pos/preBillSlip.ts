"use client";

/**
 * The open bill's print-app pre-bill slip on the ticket — contract: docs/v2/types/print-jobs.md
 * § POS print status, quick-bill.md § Printing when a bill is paid.
 *
 * The server marks a bill printed (`pre_bill_printed_at`) only when the print app answers
 * "printed". Till then the slip is on its way: Counter and the ticket stamp it PRINTING… and
 * follows the job until it printed or failed (no app took it in time, printer off …).
 */
import { useCallback, useEffect, useRef, useState } from "react";

import type { PrintJobRow } from "@/lib/printing";
import { usePolling } from "@/lib/ui/usePolling";

import { api } from "./api";

/** Poll while the slip is on its way; the list call itself times out stale jobs, so a slip
 * always ends printed or failed within the shop's print timeout. */
export const PRE_BILL_POLL_MS = 1500;

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type PreBillSlipState = "sending" | "printed" | "failed";

export type PreBillSlip = {
  jobId: string;
  state: PreBillSlipState;
  /** `error_message` of a failed slip ("" otherwise). */
  error: string;
  /** The main printer failed and the copy went to this backup printer (§ 4. Backup printer). */
  backupName?: string;
};

export function preBillJobsPath(orderId: string): string {
  return `/print-jobs/?order=${encodeURIComponent(orderId)}&kind=bill&limit=10`;
}

/** Newest pre-bill job of this bill (payload `is_provisional` + `invoice_id`), or null. */
export function latestPreBillJob(rows: readonly PrintJobRow[], invoiceId: string): PrintJobRow | null {
  let newest: PrintJobRow | null = null;
  for (const job of rows) {
    const p = job.payload || {};
    if (p.is_provisional !== true || String(p.invoice_id ?? "") !== invoiceId) continue;
    if (!newest || Date.parse(job.created_at) > Date.parse(newest.created_at)) newest = job;
  }
  return newest;
}

/**
 * Two or three words for the NOT PRINTED stamp (quick-bill.md § Pre-bill slip), the same
 * words as the POS printer pill: a timed-out slip carries the server's reason in brackets
 * (print-jobs.md § Timeout) — "Print app offline", "No print app", "Printer offline"; the app's
 * own printer errors → "Printer offline"; a slip no app answered for any other reason →
 * "No answer"; else "Print failed". The full reason stays in `error`.
 */
export function slipFailShort(error: string): string {
  const text = error.toLowerCase();
  if (text.includes("(print app offline)")) return "Print app offline";
  if (text.includes("(no print app)")) return "No print app";
  if (/offline|not reachable|not found|connect|not linked|not paired|missing|unplug|power/.test(text)) {
    return "Printer offline";
  }
  if (text.startsWith("timed out") || text.startsWith("no reply from print agent")) return "No answer";
  return "Print failed";
}

export type SlipStampTone = "printed" | "sending" | "failed";

/**
 * The stamp across the bill picture for a pre-bill slip — the same on Counter and the ticket
 * (quick-bill.md § Pre-bill slip): grey PRINTING… (Please wait), red PRINTED (Not paid), amber
 * NOT PRINTED (the short reason).
 */
export function preBillStamp(slip: Pick<PreBillSlip, "state" | "error"> & Pick<Partial<PreBillSlip>, "backupName">): {
  title: string;
  sub: string;
  tone: SlipStampTone;
} {
  if (slip.state === "sending") {
    return { title: "Printing…", sub: slip.backupName ? `On ${slip.backupName}` : "Please wait", tone: "sending" };
  }
  if (slip.state === "failed") return { title: "Not printed", sub: slipFailShort(slip.error), tone: "failed" };
  if (slip.backupName) return { title: "Printed", sub: `on ${slip.backupName}`, tone: "printed" };
  return { title: "Printed", sub: "Not paid", tone: "printed" };
}

export function preBillSlip(
  job: Pick<PrintJobRow, "id" | "status" | "error_message"> & Partial<Pick<PrintJobRow, "backup_job">> | null,
): PreBillSlip | null {
  if (!job) return null;
  // Main printer failed, the server sent a copy to the backup printer: follow the copy
  // ("Printed on <backup>"; still "Printing…" while it is on its way). A failed copy keeps
  // the main printer's reason.
  const copy = job.status === "failed" ? job.backup_job : null;
  if (copy && copy.status !== "failed") {
    const backupName = copy.agent_name || "backup printer";
    if (copy.status === "printed") return { jobId: job.id, state: "printed", error: "", backupName };
    if (copy.status === "pending" || copy.status === "printing") {
      return { jobId: job.id, state: "sending", error: "", backupName };
    }
  }
  const state: PreBillSlipState | null =
    job.status === "pending" || job.status === "printing"
      ? "sending"
      : job.status === "printed"
        ? "printed"
        : job.status === "failed"
          ? "failed"
          : null;
  if (!state) return null;
  return { jobId: job.id, state, error: state === "failed" ? job.error_message || "" : "" };
}

/**
 * Follows the open bill's latest pre-bill slip. Checks once when the bill opens (a slip may
 * still be on its way after a reload), polls while it is sending, and calls `onDone` once
 * when the slip the cashier sent (`watch`), or one this page saw sending, printed or failed.
 * `watch(jobId, invoiceId)` after `POST …/print/` shows "sending" at once — also for a bill
 * that Print bill has just opened and the page does not hold yet.
 */
export function usePreBillSlip(opts: {
  orderId: string;
  /** The open bill's id; null when there is none (or it is offline-only). */
  invoiceId: string | null;
  enabled: boolean;
  onDone: (slip: PreBillSlip) => void;
}): { slip: PreBillSlip | null; watch: (jobId: string, invoiceId: string) => void } {
  const { orderId, enabled } = opts;
  const invoiceId = opts.invoiceId && UUID_RE.test(opts.invoiceId) ? opts.invoiceId : null;
  const ready = enabled && !!invoiceId && UUID_RE.test(orderId);

  // Keyed by bill so another bill's slip never shows here.
  const [current, setCurrent] = useState<{ invoiceId: string | null; slip: PreBillSlip | null }>({
    invoiceId: null,
    slip: null,
  });
  const last = useRef<PreBillSlip | null>(null);
  /** The job the cashier just sent: its first final answer is reported, whenever it comes. */
  const watched = useRef<string | null>(null);
  const seq = useRef(0);
  const onDone = useRef(opts.onDone);
  useEffect(() => {
    onDone.current = opts.onDone;
  });

  const show = useCallback((forInvoice: string, slip: PreBillSlip | null) => {
    const prev = last.current;
    last.current = slip;
    setCurrent({ invoiceId: forInvoice, slip });
    if (!slip || slip.state === "sending") return;
    const sawItSending = prev?.state === "sending" && prev.jobId === slip.jobId;
    if (slip.jobId === watched.current || sawItSending) {
      watched.current = null;
      onDone.current(slip);
    }
  }, []);

  const loadFor = useCallback(
    async (forInvoice: string) => {
      const mine = ++seq.current;
      let rows: PrintJobRow[];
      try {
        rows = await api<PrintJobRow[]>(preBillJobsPath(orderId));
      } catch {
        return; // keep the last state; the next poll retries
      }
      if (mine !== seq.current) return; // a newer request (a new tap) already answered
      const job = latestPreBillJob(rows, forInvoice);
      // A tap whose job the list does not show yet stays "sending".
      if (!job && last.current?.state === "sending") return;
      show(forInvoice, preBillSlip(job));
    },
    [orderId, show],
  );

  const load = useCallback(async () => {
    if (invoiceId) await loadFor(invoiceId);
  }, [invoiceId, loadFor]);

  // Bill opened (or another bill): forget the old one's state, check once.
  useEffect(() => {
    last.current = null;
    seq.current += 1;
    if (ready) void load();
  }, [ready, load]);

  const slip = ready && current.invoiceId === invoiceId ? current.slip : null;
  usePolling(load, { intervalMs: PRE_BILL_POLL_MS, enabled: ready && slip?.state === "sending", immediate: false });

  const watch = useCallback(
    (jobId: string, forInvoice: string) => {
      watched.current = jobId;
      seq.current += 1; // drop any answer that started before the tap
      show(forInvoice, { jobId, state: "sending", error: "" });
      void loadFor(forInvoice);
    },
    [loadFor, show],
  );

  return { slip, watch };
}
