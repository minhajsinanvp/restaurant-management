"use client";

import { useEffect, useMemo, useState } from "react";

import { hasPlanFeature } from "@/lib/planGates";
import type { PrintSettings } from "@/lib/printing";
import { ensureShopFeatures, featuresScope, resetShopFeatures } from "@/lib/shopFeatures";
import { tenantSlugFromHost } from "@/lib/tenantHost";
import { useOnline } from "@/lib/ui/useOnline";

import { api } from "./api";
import { getSession } from "./session";
import { fetchPosTenantMe, usePosFeatures } from "./usePosFeatures";
import { usePosSession } from "./usePosSession";

/**
 * POS print status gate (print-jobs.md § POS print status). Both need the shop's Printers
 * module (`hardware.print`):
 * - `"printer"` (header pill): on when the server prints anything by itself —
 *   `print_bill_on_close` or `print_kot_on_send` (a bills-only counter still sees its printer).
 * - `"kot"` (ticket KOT strip): on only when `print_kot_on_send` is true.
 *
 * The switches come from the shared features store (lib/shopFeatures.ts); `/print-jobs/settings/`
 * (a shared read that stays open with Printers off) is fetched once per session — only while
 * Printers is on — and shared by every component on the page and across floor ↔ ticket
 * navigation, re-checked after `GATE_TTL_MS`. The same answer also says whether the shop has
 * tables and a kitchen (`usePosShopShape`, pos.md § Counter ticket).
 */

export type PosPrintGate = "checking" | "on" | "off";

export type PosPrintGateScope = "printer" | "kot";

/** `tables.floor` on · kitchen in use: KDS or KOT printing (server `quick_sale.kitchen_in_use`). */
export type PosShopShape = { tables: boolean; kitchen: boolean };

type GateAnswer = Record<PosPrintGateScope, boolean> & { shape: PosShopShape };

type PrintToggles = Pick<PrintSettings, "print_bill_on_close" | "print_kot_on_send">;

const GATE_TTL_MS = 5 * 60_000;

/**
 * Whether tickets go to a kitchen: the kitchen screen, or KOTs printed on send — and a KOT only
 * prints while Printers is on (`print_kot_on_send` is kept but does nothing with it off).
 */
export function kitchenInUse(opts: { kds: boolean; printers: boolean; kotOnSend: boolean }): boolean {
  return opts.kds || (opts.printers && opts.kotOnSend);
}

/** The gate answer from the shop's switches and its print toggles (null = not asked: Printers off). */
export function printGateAnswer(features: readonly string[], toggles: PrintToggles | null): GateAnswer {
  const printers = hasPlanFeature(features, "hardware.print");
  const kot = printers && toggles?.print_kot_on_send === true;
  const bill = printers && toggles?.print_bill_on_close === true;
  return {
    printer: kot || bill,
    kot,
    shape: {
      tables: hasPlanFeature(features, "tables.floor"),
      kitchen: kitchenInUse({
        kds: hasPlanFeature(features, "orders.kds"),
        printers,
        kotOnSend: toggles?.print_kot_on_send === true,
      }),
    },
  };
}

let settingsCache: { key: string; at: number; promise: Promise<PrintToggles> } | null = null;

function loadPrintToggles(key: string): Promise<PrintToggles> {
  const now = Date.now();
  if (settingsCache && settingsCache.key === key && now - settingsCache.at < GATE_TTL_MS) {
    return settingsCache.promise;
  }
  const promise = api<PrintToggles>("/print-jobs/settings/");
  const entry = { key, at: now, promise };
  settingsCache = entry;
  // A failed check (offline, 5xx) is not remembered: the next mount / reconnect asks again.
  promise.catch(() => {
    if (settingsCache === entry) settingsCache = null;
  });
  return promise;
}

/**
 * The gate for the signed-in POS session (`key` = its cache key). Rejects when neither the
 * switches nor (with Printers on) the print settings can be read.
 */
export async function loadPosPrintGate(key: string): Promise<GateAnswer> {
  const s = getSession();
  const slug = s.slug || tenantSlugFromHost() || "";
  const scope = featuresScope("pos", slug, s.token) ?? `pos:${key}`;
  const features = await ensureShopFeatures(scope, slug, fetchPosTenantMe);
  if (!features) throw new Error("features unknown");
  const toggles = hasPlanFeature(features, "hardware.print") ? await loadPrintToggles(key) : null;
  return printGateAnswer(features, toggles);
}

/** Test hook: forget the print settings and the shared switches. */
export function resetPosPrintGate(): void {
  settingsCache = null;
  resetShopFeatures();
}

/** "checking" until known (and while the check fails), then "on" / "off" for `scope`. */
export function usePosPrintGate(scope: PosPrintGateScope): PosPrintGate {
  const answer = useGateAnswer();
  if (!answer) return "checking";
  return answer[scope] ? "on" : "off";
}

/** Tables / kitchen for the signed-in shop; null until known (callers then show everything). */
export function usePosShopShape(): PosShopShape | null {
  return useGateAnswer()?.shape ?? null;
}

function useGateAnswer(): GateAnswer | null {
  const session = usePosSession();
  const online = useOnline();
  const shop = usePosFeatures();
  const key = session.ready && session.token ? `${session.slug || ""}:${session.token}` : "";
  const features = shop.features;
  const printers = shop.has("hardware.print");
  const [toggles, setToggles] = useState<{ key: string; value: PrintToggles } | null>(null);

  useEffect(() => {
    if (!key || !online || !printers) return;
    let cancelled = false;
    loadPrintToggles(key)
      .then((value) => {
        if (!cancelled) setToggles({ key, value });
      })
      .catch(() => {
        /* unknown → stay hidden; retried on reconnect or next mount */
      });
    return () => {
      cancelled = true;
    };
  }, [key, online, printers]);

  const value = toggles && toggles.key === key ? toggles.value : null;
  return useMemo(() => {
    if (!key || !features) return null;
    if (!printers) return printGateAnswer(features, null);
    return value ? printGateAnswer(features, value) : null;
  }, [key, features, printers, value]);
}
