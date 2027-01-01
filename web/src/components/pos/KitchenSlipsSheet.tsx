"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { BillToolSheet } from "@/components/pos/BillToolSheet";
import { api, ApiError } from "@/lib/pos/api";
import { newClientUuid } from "@/lib/pos/offline/outbox";
import { kitchenSlips, slipItems, slipLabel } from "@/lib/pos/kitchenSlips";
import { KOT_CHIP_STATUS_TEXT, kotBatchActive, kotChip, type PrintJobRow } from "@/lib/printing";

/**
 * Ticket → More → Kitchen slips (print-jobs.md § Reprint): every kitchen slip of this order with
 * **Reprint** (marked REPRINT on paper) or, for one that failed, **Print again**.
 */
export function KitchenSlipsSheet({
  orderId,
  title,
  onPrinted,
  onClose,
}: {
  orderId: string;
  /** "Table T3" / "Token 5". */
  title: string;
  /** A slip went to the printer: the ticket's slip status watches it. */
  onPrinted: () => void;
  onClose: () => void;
}) {
  const [slips, setSlips] = useState<PrintJobRow[] | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  /** One key per slip until it succeeds, so a double tap or Wi-Fi resend prints one copy. */
  const keys = useRef(new Map<string, string>());

  const load = useCallback(async () => {
    try {
      const rows = await api<PrintJobRow[]>(`/print-jobs/?order=${encodeURIComponent(orderId)}&limit=100`);
      setSlips(kitchenSlips(rows, orderId));
    } catch (err) {
      setMessage({ text: err instanceof ApiError ? err.message : "Could not load the slips.", error: true });
    }
  }, [orderId]);

  useEffect(() => {
    void load();
  }, [load]);

  // A slip on its way: look again until it says Printed or Not printed.
  const waiting = !!slips && kotBatchActive(slips);
  useEffect(() => {
    if (!waiting) return;
    const t = window.setInterval(() => void load(), 2000);
    return () => window.clearInterval(t);
  }, [waiting, load]);

  async function print(job: PrintJobRow) {
    setBusyId(job.id);
    setMessage(null);
    const failed = job.status === "failed";
    const key = keys.current.get(job.id) ?? newClientUuid();
    keys.current.set(job.id, key);
    try {
      await api(`/print-jobs/${job.id}/${failed ? "retry" : "reprint"}/`, {
        method: "POST",
        body: failed ? {} : { client_uuid: key },
      });
      keys.current.delete(job.id);
      setMessage({ text: `${slipLabel(job)} sent to the printer.`, error: false });
      onPrinted();
      await load();
    } catch (err) {
      setMessage({ text: err instanceof ApiError ? err.message : "Could not print. Try again.", error: true });
    } finally {
      setBusyId(null);
    }
  }

  return (
    <BillToolSheet
      title="Kitchen slips"
      summary={`${title} · a reprint says REPRINT, so the kitchen does not cook it twice`}
      busy={busyId !== null}
      onClose={onClose}
    >
      {slips === null && !message ? <p className="muted">Loading slips…</p> : null}
      {slips?.length === 0 ? <p className="muted">No kitchen slip was printed for this order.</p> : null}
      {slips && slips.length > 0 ? (
        <ul className="slip-list">
          {slips.map((job) => {
            const chip = kotChip(job);
            const onItsWay = chip.status === "sent" || chip.status === "printing";
            return (
              <li key={job.id}>
                <div>
                  <strong>{slipLabel(job)}</strong>
                  <span>{slipItems(job)}</span>
                  <small className={chip.status === "failed" ? "is-failed" : undefined}>
                    {new Date(job.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })} ·{" "}
                    {KOT_CHIP_STATUS_TEXT[chip.status]}
                    {chip.error ? `: ${chip.error}` : ""}
                  </small>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busyId !== null || onItsWay}
                  onClick={() => void print(job)}
                  aria-label={`${chip.status === "failed" ? "Print again" : "Reprint"} ${slipLabel(job)}`}
                >
                  {onItsWay ? "Printing…" : chip.status === "failed" ? "Print again" : "Reprint"}
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
      {message ? (
        <p role={message.error ? "alert" : "status"} className={message.error ? "slip-list__error" : "muted"}>
          {message.text}
        </p>
      ) : null}
    </BillToolSheet>
  );
}
