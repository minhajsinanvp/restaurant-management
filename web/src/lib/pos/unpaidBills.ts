"use client";

/**
 * The top bar's Unpaid button (quick-bill.md § Unpaid bills) on Counter and on a ticket: one
 * list, polled while a screen shows it, newest first (the customer at the counter most likely
 * got their bill a moment ago). The last list outlives the page, so a switch shows the button
 * at once instead of after the next poll.
 */
import { useCallback, useState } from "react";

import { usePolling } from "@/lib/ui/usePolling";

import { ApiError } from "./api";
import { listUnpaidBills, type UnpaidBill } from "./quickSale";
import { getSession } from "./session";

/** Refresh while visible (same pace as the floor). */
export const UNPAID_POLL_MS = 8000;

let kept: { key: string; bills: UnpaidBill[] } | null = null;

function sessionKey(): string {
  const s = getSession();
  return s.token ? `${s.slug || ""}:${s.token}:${s.branchId || ""}` : "";
}

function keptBills(): UnpaidBill[] | null {
  const key = sessionKey();
  return key && kept?.key === key ? kept.bills : null;
}

export function useUnpaidBills(enabled: boolean) {
  const [bills, setBills] = useState<UnpaidBill[]>(() => keptBills() ?? []);
  /** The first answer since this screen opened has come in. */
  const [loaded, setLoaded] = useState(false);
  /** Older API (404) or no billing rights: the button stays hidden instead of nagging. */
  const [off, setOff] = useState(false);
  const [now, setNow] = useState(() => Date.now());

  const refresh = useCallback(async () => {
    if (off) return;
    const key = sessionKey();
    try {
      const rows = await listUnpaidBills();
      const next = [...rows].sort((a, b) => b.created_at.localeCompare(a.created_at));
      if (sessionKey() === key) kept = { key, bills: next };
      setBills(next);
      setNow(Date.now());
      setLoaded(true);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 403)) setOff(true);
    }
  }, [off]);

  usePolling(refresh, { intervalMs: UNPAID_POLL_MS, enabled: enabled && !off });

  /** Take a bill off the list at once (just paid); the next poll confirms it. */
  const drop = useCallback((id: string) => {
    setBills((prev) => {
      const next = prev.filter((b) => b.id !== id);
      const key = sessionKey();
      if (key && kept?.key === key) kept = { key, bills: next };
      return next;
    });
  }, []);

  return { bills: off ? [] : bills, loaded, now, refresh, drop };
}

/** Test hook. */
export function resetUnpaidBills(): void {
  kept = null;
}
