"use client";

import { useEffect, useState } from "react";

import { hasPlanFeature } from "@/lib/planGates";
import type { PrintSettings } from "@/lib/printing";
import { rememberTenantLocale } from "@/lib/tenantLocale";
import { useOnline } from "@/lib/ui/useOnline";

import { api } from "./api";
import { usePosSession } from "./usePosSession";

/**
 * POS print status gate (print-jobs.md § POS print status). Both need the shop's Printers
 * module (`hardware.print`):
 * - `"printer"` (header pill): on when the server prints anything by itself —
 *   `print_bill_on_close` or `print_kot_on_send` (a bills-only counter still sees its printer).
 * - `"kot"` (ticket KOT strip): on only when `print_kot_on_send` is true.
 *
 * `/tenant/me/` + `/print-jobs/settings/` are fetched once per session and shared by every
 * component on the page (pill + strip on the ticket) and across floor ↔ ticket navigation;
 * the answer is re-checked after `GATE_TTL_MS`.
 */

export type PosPrintGate = "checking" | "on" | "off";

export type PosPrintGateScope = "printer" | "kot";

type GateAnswer = Record<PosPrintGateScope, boolean>;

const GATE_TTL_MS = 5 * 60_000;

type TenantMe = { features?: string[]; slug?: string; timezone?: string; currency_code?: string };

let cache: { key: string; at: number; promise: Promise<GateAnswer> } | null = null;

export function loadPosPrintGate(key: string): Promise<GateAnswer> {
  const now = Date.now();
  if (cache && cache.key === key && now - cache.at < GATE_TTL_MS) return cache.promise;
  const promise = Promise.all([
    api<TenantMe>("/tenant/me/"),
    api<Pick<PrintSettings, "print_bill_on_close" | "print_kot_on_send">>("/print-jobs/settings/"),
  ]).then(([me, settings]) => {
    rememberTenantLocale(me);
    const printers = hasPlanFeature(me.features, "hardware.print");
    const kot = settings.print_kot_on_send === true;
    const bill = settings.print_bill_on_close === true;
    return { printer: printers && (kot || bill), kot: printers && kot };
  });
  const entry = { key, at: now, promise };
  cache = entry;
  // A failed check (offline, 5xx) is not remembered: the next mount / reconnect asks again.
  promise.catch(() => {
    if (cache === entry) cache = null;
  });
  return promise;
}

/** Test hook. */
export function resetPosPrintGate(): void {
  cache = null;
}

/** "checking" until known (and while the check fails), then "on" / "off" for `scope`. */
export function usePosPrintGate(scope: PosPrintGateScope): PosPrintGate {
  const session = usePosSession();
  const online = useOnline();
  const key = session.ready && session.token ? `${session.slug || ""}:${session.token}` : "";
  const [result, setResult] = useState<{ key: string; answer: GateAnswer } | null>(null);

  useEffect(() => {
    if (!key || !online) return;
    let cancelled = false;
    loadPosPrintGate(key)
      .then((answer) => {
        if (!cancelled) setResult({ key, answer });
      })
      .catch(() => {
        /* unknown → stay hidden; retried on reconnect or next mount */
      });
    return () => {
      cancelled = true;
    };
  }, [key, online]);

  if (!key || !result || result.key !== key) return "checking";
  return result.answer[scope] ? "on" : "off";
}
