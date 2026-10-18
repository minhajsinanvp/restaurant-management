"use client";

import Link from "next/link";
import { useCallback, useState } from "react";

import { api, ApiError } from "@/lib/admin/api";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { printerPillState, type PrintAgent, type PrinterPillTone } from "@/lib/printing";
import { usePolling } from "@/lib/ui/usePolling";

/** Pill tone → badge class (admin/globals.css). */
const TONE_CLASS: Record<PrinterPillTone, string> = {
  online: "is-live",
  offline: "is-warn",
  "app-offline": "is-down",
  hidden: "is-off",
};

/**
 * Admin topbar printer status (print-jobs.md § POS print status, same rules as the POS pill):
 * "Printer online" · "Printer offline" (app up, printer unreachable) · "Print app offline".
 * "No printer yet" when the shop has no print app yet (MeelMate support sets printers up).
 * Links to Admin → Printer.
 */
export function PrintAgentBadge() {
  const session = useAdminSession();
  const [agents, setAgents] = useState<PrintAgent[] | null>(null);
  const signedIn = session.ready && !!session.token;

  const load = useCallback(async () => {
    try {
      setAgents(await api<PrintAgent[]>("/print-jobs/agents/"));
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setAgents(null);
      /* otherwise keep last known — badge is best-effort */
    }
  }, []);

  // Paused while the tab is hidden; refreshed the moment it is visible again.
  usePolling(load, { intervalMs: 15000, enabled: signedIn });

  if (!signedIn) return null;

  const state = printerPillState(agents);
  const label = !agents ? "Printer…" : agents.length === 0 ? "No printer yet" : state.label;
  const title = !agents
    ? "Checking the print app"
    : agents.length === 0
      ? "No print app has connected yet. Ask MeelMate support to set one up."
      : state.title;

  return (
    <Link href="/admin/printer" className={`print-agent-badge ${TONE_CLASS[state.tone]}`} title={title}>
      <span className="print-agent-dot" aria-hidden />
      {label}
    </Link>
  );
}
