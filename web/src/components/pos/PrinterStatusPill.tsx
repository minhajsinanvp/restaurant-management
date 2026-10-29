"use client";

import { useCallback, useState } from "react";

import { api, ApiError } from "@/lib/pos/api";
import { usePosPrintGate } from "@/lib/pos/printGate";
import { printerPillPollMs, printerPillState, type PrintAgent } from "@/lib/printing";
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
 */
export function PrinterStatusPill() {
  const gate = usePosPrintGate("printer");
  const online = useOnline();
  const [agents, setAgents] = useState<PrintAgent[] | null>(null);
  const enabled = gate === "on" && online;

  const load = useCallback(async () => {
    try {
      setAgents(await api<PrintAgent[]>("/print-jobs/agents/"));
    } catch (err) {
      // Not allowed for this role → hide. Network / 5xx → keep the last answer (best-effort).
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) setAgents(null);
    }
  }, []);

  const state = printerPillState(enabled ? agents : null);
  // Every 15 s, every 3 s while amber so a printer switched back on goes green quickly.
  // Paused while the tab is hidden.
  usePolling(load, { intervalMs: printerPillPollMs(state.tone), enabled });

  if (state.tone === "hidden") return null;

  return (
    <details className={`printer-pill is-${state.tone}`}>
      <summary title={state.title}>
        <span className="printer-pill__dot" aria-hidden="true" />
        <span className="printer-pill__label">{state.label}</span>
      </summary>
      <p className="printer-pill__detail">{state.title}</p>
    </details>
  );
}
