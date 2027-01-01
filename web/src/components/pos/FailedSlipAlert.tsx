"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { api, ApiError } from "@/lib/pos/api";
import { readTold, saveTold, slipItems, slipKey, slipLabel, slipPlace, slipsToShow } from "@/lib/pos/kitchenSlips";
import type { PrintJobRow } from "@/lib/printing";
import { Chime } from "@/lib/ui/chime";

/** The beep repeats this often until someone prints the slip again or tells the kitchen. */
const BEEP_EVERY_MS = 10_000;

/**
 * A kitchen slip that did not print (print-jobs.md § Failed slip alert): a red band over every
 * POS screen with a repeating beep, so nobody waits for food the kitchen never heard about.
 * **Print again** retries it; **Told the kitchen** puts it away on this device. Data comes with
 * the printer pill's poll, no extra call.
 */
export function FailedSlipAlert({ failed, onRetried }: { failed: PrintJobRow[]; onRetried: () => void }) {
  const [told, setTold] = useState<Set<string>>(() => (typeof window === "undefined" ? new Set() : readTold()));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chime = useRef<Chime | null>(null);

  const slips = slipsToShow(failed, told);
  const first = slips[0];
  const ringing = slips.length > 0;
  const latest = slips.map(slipKey).join(",");

  // Browsers allow sound only after a tap or key: get ready on the first one.
  useEffect(() => {
    const c = new Chime();
    chime.current = c;
    const unlock = () => void c.unlock();
    window.addEventListener("pointerdown", unlock);
    window.addEventListener("keydown", unlock);
    return () => {
      window.removeEventListener("pointerdown", unlock);
      window.removeEventListener("keydown", unlock);
      c.close();
      chime.current = null;
    };
  }, []);

  useEffect(() => {
    if (!ringing) return;
    const beep = () => void chime.current?.play("addon", 0.7);
    beep();
    const t = window.setInterval(beep, BEEP_EVERY_MS);
    return () => window.clearInterval(t);
  }, [ringing, latest]);

  if (!first) return null;

  function putAway(jobs: readonly PrintJobRow[]) {
    const next = new Set([...told, ...jobs.map(slipKey)]);
    setTold(next);
    saveTold(next);
  }

  async function printAgain() {
    setBusy(true);
    setError(null);
    try {
      await api("/print-jobs/retry/", { method: "POST", body: { ids: slips.map((s) => s.id) } });
      putAway(slips);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not print again. Tell the kitchen yourself.");
    } finally {
      setBusy(false);
      onRetried();
    }
  }

  // On <body>: the top bar's blur would pin a fixed child to the bar, not the screen.
  return createPortal(
    <section className="slip-alert" role="alert" aria-label="Kitchen slip not printed">
      <div className="slip-alert__text">
        <strong>
          {slips.length === 1 ? "Kitchen slip NOT printed" : `${slips.length} kitchen slips NOT printed`}
        </strong>
        <ul>
          {slips.slice(0, 3).map((job) => (
            <li key={job.id}>
              <b>{slipPlace(job)}</b> · {slipLabel(job)} · {slipItems(job)}
              {job.error_message ? <small>{job.error_message}</small> : null}
            </li>
          ))}
        </ul>
        {slips.length > 3 ? <small>+ {slips.length - 3} more</small> : null}
        {error ? <small className="slip-alert__error">{error}</small> : null}
      </div>
      <div className="slip-alert__actions">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void printAgain()}>
          {busy ? "Printing…" : "Print again"}
        </button>
        <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => putAway(slips)}>
          Told the kitchen
        </button>
      </div>
    </section>,
    document.body,
  );
}
