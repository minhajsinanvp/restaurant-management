"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "@/lib/pos/api";
import { usePosPrintGate } from "@/lib/pos/printGate";
import {
  KOT_CHIP_STATUS_TEXT,
  kotBatchActive,
  kotChip,
  latestKotBatch,
  type PrintJobRow,
} from "@/lib/printing";
import { useOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

/** Poll while a KOT of the latest send is pending / printing … */
export const KOT_POLL_MS = 1500;
/** … for at most this long after a send, a retry or the ticket opening. */
export const KOT_POLL_WINDOW_MS = 60_000;

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function kotJobsPath(orderId: string): string {
  return `/print-jobs/?order=${encodeURIComponent(orderId)}&kind=kot&limit=20`;
}

type Props = {
  orderId: string;
  /** Bump after each successful online send-kitchen to start watching the new KOTs. */
  refreshKey: number;
  /** Hide the chips this long after every KOT of the send printed (the ticket's pop-up note);
   * a failure stays until retried. Unset = they stay. */
  fadeDoneAfterMs?: number;
};

/**
 * Ticket KOT print strip — contract: docs/v2/types/print-jobs.md § POS print status.
 *
 * One chip per station of the latest send: "KOT 3 · Kitchen — Sent / Printing / Printed ✓",
 * or "Not printed" + the agent's error + Retry. Renders nothing when the order has no KOT
 * jobs, the Printers module or "Print KOT on send" is off, or this device is offline
 * (offline-queued sends show up once synced and the ticket is reopened / sent again).
 */
export function KotPrintStatus({ orderId, refreshKey, fadeDoneAfterMs }: Props) {
  const gate = usePosPrintGate("kot");
  const online = useOnline();
  const ready = gate === "on" && online && UUID_RE.test(orderId);

  // Keyed by order so a reused page instance never shows the previous ticket's chips.
  const [batch, setBatch] = useState<{ orderId: string; jobs: PrintJobRow[] }>({
    orderId,
    jobs: [],
  });
  const [polling, setPolling] = useState(false);
  const [retrying, setRetrying] = useState<string | null>(null);
  const [retryError, setRetryError] = useState<string | null>(null);
  const pollUntil = useRef(0);
  const seq = useRef(0);

  const load = useCallback(async () => {
    const mine = ++seq.current;
    let rows: PrintJobRow[];
    try {
      rows = await api<PrintJobRow[]>(kotJobsPath(orderId));
    } catch {
      // Keep the last chips; keep trying until the window closes.
      if (mine === seq.current && Date.now() >= pollUntil.current) setPolling(false);
      return;
    }
    if (mine !== seq.current) return; // a newer request (send / retry) already answered
    const jobs = latestKotBatch(rows, orderId);
    setBatch({ orderId, jobs });
    setPolling(kotBatchActive(jobs) && Date.now() < pollUntil.current);
  }, [orderId]);

  /** (Re)open the 60 s window and fetch now. */
  const watch = useCallback(() => {
    pollUntil.current = Date.now() + KOT_POLL_WINDOW_MS;
    setPolling(true);
    void load();
  }, [load]);

  // Ticket load, every online send (refreshKey), and coming back online.
  useEffect(() => {
    if (ready) watch();
  }, [ready, refreshKey, watch]);

  // First fetch is done by `watch`; this only repeats while something is still printing.
  usePolling(load, { intervalMs: KOT_POLL_MS, enabled: ready && polling, immediate: false });

  async function retry(job: PrintJobRow) {
    setRetrying(job.id);
    setRetryError(null);
    seq.current += 1; // drop any poll answer that started before the tap
    // Optimistic: back to "Sent" at once; reverted below if the server refuses.
    setBatch((prev) => ({
      ...prev,
      jobs: prev.jobs.map((j) => (j.id === job.id ? { ...j, status: "pending", error_message: "" } : j)),
    }));
    try {
      await api<PrintJobRow>(`/print-jobs/${job.id}/retry/`, { method: "POST" });
    } catch (err) {
      setBatch((prev) => ({ ...prev, jobs: prev.jobs.map((j) => (j.id === job.id ? job : j)) }));
      setRetryError(err instanceof ApiError ? err.message : "Could not retry the KOT. Try again.");
    } finally {
      setRetrying(null);
      watch();
    }
  }

  const jobs = ready && batch.orderId === orderId ? batch.jobs : [];
  // Every KOT of the send printed: fade out after a moment (a new send shows again).
  const doneKey =
    fadeDoneAfterMs && jobs.length > 0 && !retryError && jobs.every((j) => kotChip(j).status === "printed")
      ? jobs.map((j) => j.id).join(",")
      : "";
  const [fadedKey, setFadedKey] = useState("");
  useEffect(() => {
    if (!doneKey || !fadeDoneAfterMs) return;
    const t = window.setTimeout(() => setFadedKey(doneKey), fadeDoneAfterMs);
    return () => window.clearTimeout(t);
  }, [doneKey, fadeDoneAfterMs]);
  if (jobs.length === 0 || (doneKey && fadedKey === doneKey)) return null;

  return (
    <div className="kot-status" aria-live="polite">
      <span className="sr-only">Kitchen ticket printing:</span>
      <ul className="kot-status__list">
        {jobs.map((job) => {
          const chip = kotChip(job);
          return (
            <li key={job.id} className={`kot-chip is-${chip.status}`}>
              <span className="kot-chip__dot" aria-hidden="true" />
              <span className="kot-chip__text">
                <span className="kot-chip__label">{chip.label}</span>
                <span className="kot-chip__sep" aria-hidden="true">
                  {" — "}
                </span>
                <span className="kot-chip__state">
                  {KOT_CHIP_STATUS_TEXT[chip.status]}
                  {chip.status === "printed" ? <span aria-hidden="true"> ✓</span> : null}
                </span>
                {chip.error ? <span className="kot-chip__error">{chip.error}</span> : null}
              </span>
              {chip.status === "failed" ? (
                <button
                  type="button"
                  className="btn btn-secondary kot-chip__retry"
                  disabled={retrying === job.id}
                  onClick={() => void retry(job)}
                  aria-label={`Retry ${chip.label}`}
                >
                  Retry
                </button>
              ) : null}
            </li>
          );
        })}
      </ul>
      {retryError ? (
        <p className="kot-status__error" role="alert">
          {retryError}
        </p>
      ) : null}
    </div>
  );
}
