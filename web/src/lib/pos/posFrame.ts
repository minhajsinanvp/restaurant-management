"use client";

/**
 * What the POS top bar needs to know about the shop (quick-bill.md § Top bar): its name, the
 * plan modules (tables, bills, day close) and whether waiters may bill. `/tenant/me/` and
 * `/tenant/settings/` are asked once per sign-in and shared by every page (re-checked after
 * `FRAME_TTL_MS`); the last answer is kept on the device so an offline reload still draws the
 * same tabs.
 */
import { useEffect, useState } from "react";

import { useOnline } from "@/lib/ui/useOnline";

import { api } from "./api";
import { usePosSession } from "./usePosSession";

export type PosFrame = {
  /** Plan features; null = not known (callers then show everything, as before). */
  features: string[] | null;
  shopName: string | null;
  waitersCanBill: boolean;
};

const FRAME_TTL_MS = 5 * 60_000;
const STORE_KEY = "meelmate.pos.frame";

let cache: { key: string; at: number; promise: Promise<PosFrame> } | null = null;

function readStored(key: string): PosFrame | null {
  try {
    const raw = window.localStorage.getItem(STORE_KEY);
    if (!raw) return null;
    const v = JSON.parse(raw) as { key?: string; frame?: PosFrame };
    return v.key === key && v.frame ? v.frame : null;
  } catch {
    return null;
  }
}

function writeStored(key: string, frame: PosFrame) {
  try {
    window.localStorage.setItem(STORE_KEY, JSON.stringify({ key, frame }));
  } catch {
    /* convenience only */
  }
}

function loadPosFrame(key: string): Promise<PosFrame> {
  const now = Date.now();
  if (cache && cache.key === key && now - cache.at < FRAME_TTL_MS) return cache.promise;
  const promise = Promise.all([
    api<{ features?: string[] }>("/tenant/me/").catch(() => null),
    api<{ name?: string; waiters_can_bill?: boolean }>("/tenant/settings/").catch(() => null),
  ]).then(([me, prefs]) => {
    if (!me && !prefs) throw new Error("offline");
    const frame: PosFrame = {
      features: me?.features ?? null,
      shopName: prefs?.name || null,
      waitersCanBill: prefs?.waiters_can_bill !== false,
    };
    writeStored(key, frame);
    return frame;
  });
  const entry = { key, at: now, promise };
  cache = entry;
  promise.catch(() => {
    if (cache === entry) cache = null;
  });
  return promise;
}

/** The shop's frame for the signed-in user; null until known (stored copy first). */
export function usePosFrame(): PosFrame | null {
  const session = usePosSession();
  const online = useOnline();
  const key = session.ready && session.token ? `${session.slug || ""}:${session.user?.id ?? ""}` : "";
  const [result, setResult] = useState<{ key: string; frame: PosFrame } | null>(null);

  useEffect(() => {
    if (!key) return;
    const stored = readStored(key);
    if (stored) setResult((prev) => (prev?.key === key ? prev : { key, frame: stored }));
    if (!online) return;
    let cancelled = false;
    loadPosFrame(key)
      .then((frame) => {
        if (!cancelled) setResult({ key, frame });
      })
      .catch(() => {
        /* keep the stored copy; asked again on reconnect or the next page */
      });
    return () => {
      cancelled = true;
    };
  }, [key, online]);

  if (!key || !result || result.key !== key) return null;
  return result.frame;
}

/** Test hook. */
export function resetPosFrame(): void {
  cache = null;
}
