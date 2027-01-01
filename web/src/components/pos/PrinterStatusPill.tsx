"use client";

import { useCallback, useState } from "react";

import { FailedSlipAlert } from "@/components/pos/FailedSlipAlert";
import { api, apiWithMeta, ApiError } from "@/lib/pos/api";
import { failedSlips } from "@/lib/pos/kitchenSlips";
import { usePosPrintGate } from "@/lib/pos/printGate";
import { posPaperAlert } from "@/lib/printPaper";
import { posPrinterNotice } from "@/lib/printSetup";
import { printerPillPollMs, printerPillState, type PrintAgent, type PrintJobRow } from "@/lib/printing";
import { useConfirmDialog } from "@/lib/ui/useConfirmDialog";
import { useOnline } from "@/lib/ui/useOnline";
import { usePolling } from "@/lib/ui/usePolling";

/**
 * POS header pill — contract: docs/v2/types/print-jobs.md § POS print status.
 *
 * "Printer online" / "Printer offline" (app up, printer not reachable; detail = printer_error)
 * / "Print app offline". Hidden while loading, when the shop has no agents, when the Printers
 * module is off or nothing prints by itself (bill and KOT switches both off), and while this
 * device is offline (the offline banner already says so, and the last answer would be stale).
 * Tap to see the detail on touch screens.
 *
 * Paper low (§ Paper low + printer check): while the printers are up, a bill printer low on
 * paper turns the pill amber "Paper low · about 4 bills left" (red "Paper out"); the detail
 * has **New roll fitted**. It stays in the top bar, so the bill panel never moves.
 *
 * The same poll brings kitchen slips that did not print: FailedSlipAlert shows them on every
 * POS screen (§ Failed slip alert).
 */
export function PrinterStatusPill() {
  const gate = usePosPrintGate("printer");
  const online = useOnline();
  const { confirm, dialog } = useConfirmDialog();
  const [agents, setAgents] = useState<PrintAgent[] | null>(null);
  const [failed, setFailed] = useState<PrintJobRow[]>([]);
  const [rollBusy, setRollBusy] = useState(false);
  const [rollError, setRollError] = useState<string | null>(null);
  const enabled = gate === "on" && online;

  const load = useCallback(async () => {
    try {
      const res = await apiWithMeta<PrintAgent[]>("/print-jobs/agents/");
      setAgents(res.data);
      setFailed(failedSlips(res.meta));
    } catch (err) {
      // Not allowed for this role → hide. Network / 5xx → keep the last answer (best-effort).
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        setAgents(null);
        setFailed([]);
      }
    }
  }, []);

  const state = printerPillState(enabled ? agents : null);
  const paper = enabled ? posPaperAlert(agents) : null;
  // "Cover open" from the printer, or a failed morning check (§ 1.2.7 extras, 2 + 3).
  const notice = enabled ? posPrinterNotice(agents) : null;
  // Every 15 s, every 3 s while amber so a printer switched back on goes green quickly.
  // Paused while the tab is hidden.
  usePolling(load, { intervalMs: printerPillPollMs(state.tone), enabled });

  async function newRoll() {
    if (!paper || rollBusy) return;
    const ok = await confirm({
      title: "Fitted a new paper roll?",
      body: `${paper.name} starts counting from a full roll.`,
      confirmLabel: "New roll fitted",
    });
    if (!ok) return;
    setRollBusy(true);
    setRollError(null);
    try {
      await api(`/print-jobs/agents/${paper.agentPk}/new-roll/`, { method: "POST" });
      await load();
    } catch (err) {
      setRollError(
        err instanceof ApiError
          ? `${err.message}${err.requestId ? ` (Ref: ${err.requestId})` : ""}`
          : "Could not save the new roll. Try again.",
      );
    } finally {
      setRollBusy(false);
    }
  }

  const alert = enabled ? <FailedSlipAlert failed={failed} onRetried={() => void load()} /> : null;
  if (state.tone === "hidden") return alert;

  // A printer that is down matters most; then paper out, the printer's own warning ("Cover
  // open"), paper low, a failed morning check. The others go in the detail.
  const up = state.tone === "online";
  const first =
    !up
      ? null
      : paper?.tone === "out"
        ? "paper"
        : notice?.kind === "warning"
          ? "notice"
          : paper
            ? "paper"
            : notice
              ? "notice"
              : null;
  const tone = first === "paper" ? `paper-${paper!.tone}` : first === "notice" ? "paper-warn" : state.tone;
  const label = first === "paper" ? paper!.text : first === "notice" ? notice!.text : state.label;
  const title = [
    state.title,
    paper ? `${paper.name}: ${paper.text}` : "",
    notice ? `${notice.name}: ${notice.text}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <>
      {dialog}
      {alert}
      <details className={`printer-pill is-${tone}`}>
        <summary title={title}>
          <span className="printer-pill__dot" aria-hidden="true" />
          <span className="printer-pill__label">{label}</span>
        </summary>
        <div className="printer-pill__detail">
          <p>{state.title}</p>
          {notice ? (
            <p className="printer-pill__paper">
              {notice.name}: {notice.text}
            </p>
          ) : null}
          {paper ? (
            <>
              <p className="printer-pill__paper">
                {paper.name}: {paper.text}
              </p>
              <button
                type="button"
                className="btn btn-ghost printer-pill__roll"
                disabled={rollBusy}
                onClick={() => void newRoll()}
              >
                {rollBusy ? "Saving…" : "New roll fitted"}
              </button>
              {rollError ? (
                <p className="printer-pill__error" role="alert">
                  {rollError}
                </p>
              ) : null}
            </>
          ) : null}
        </div>
      </details>
    </>
  );
}
