"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Chime, readMuted, writeMuted, type ChimeKind } from "./chime";
import { diffKitchenQueue, type KitchenOrderLike, type KitchenSeen } from "./kitchenAlerts";

/** How long a new ticket / ADD-ON line stays highlighted on the board. */
export const KDS_FLASH_MS = 8000;
/** Never chime more often than this, however many polls bring news. */
export const KDS_CHIME_GAP_MS = 2500;

/**
 * KDS alerts: chime (Web Audio) + visual flash + screen-reader announcement for new
 * tickets and ADD-ON lines. Call `process(orders, label)` after every successful poll.
 * The first poll only seeds what is already on the board (no alert storm on load).
 * Sound unlocks on the first tap/key anywhere on the page (autoplay policy); mute is
 * remembered per device.
 */
export function useKitchenAlerts() {
  const chimeRef = useRef<Chime | null>(null);
  const seenRef = useRef<KitchenSeen | null>(null);
  const lastChimeAt = useRef(0);
  const mutedRef = useRef(false);
  const [muted, setMuted] = useState(false);
  const [supported, setSupported] = useState(true);
  const [soundReady, setSoundReady] = useState(false);
  const [flash, setFlash] = useState<ReadonlyMap<string, number>>(new Map());
  const [announcement, setAnnouncement] = useState("");

  useEffect(() => {
    const chime = new Chime();
    chimeRef.current = chime;
    setSupported(chime.supported);
    const m = readMuted();
    mutedRef.current = m;
    setMuted(m);

    let done = false;
    const unlock = () => {
      if (done) return;
      void chime.unlock().then((ok) => {
        if (!ok || done) return;
        done = true;
        setSoundReady(true);
        window.removeEventListener("pointerdown", unlock, true);
        window.removeEventListener("keydown", unlock, true);
      });
    };
    window.addEventListener("pointerdown", unlock, true);
    window.addEventListener("keydown", unlock, true);
    return () => {
      done = true;
      window.removeEventListener("pointerdown", unlock, true);
      window.removeEventListener("keydown", unlock, true);
      chime.close();
      chimeRef.current = null;
    };
  }, []);

  // Drop highlights once they expire.
  useEffect(() => {
    if (flash.size === 0) return;
    const soonest = Math.min(...flash.values());
    const t = window.setTimeout(
      () => {
        const now = Date.now();
        setFlash((prev) => {
          const next = new Map<string, number>();
          for (const [id, until] of prev) if (until > now) next.set(id, until);
          return next;
        });
      },
      Math.max(0, soonest - Date.now()) + 50,
    );
    return () => window.clearTimeout(t);
  }, [flash]);

  const ring = useCallback((kind: ChimeKind): boolean => {
    if (mutedRef.current) return false;
    const now = Date.now();
    if (now - lastChimeAt.current < KDS_CHIME_GAP_MS) return false;
    const played = chimeRef.current?.play(kind) ?? false;
    if (played) lastChimeAt.current = now;
    return played;
  }, []);

  const process = useCallback(
    (orders: KitchenOrderLike[], label: (orderId: string) => string) => {
      const diff = diffKitchenQueue(seenRef.current, orders);
      seenRef.current = diff.seen;
      if (diff.newTickets.length === 0 && diff.addonLines.length === 0) return;

      const until = Date.now() + KDS_FLASH_MS;
      setFlash((prev) => {
        const next = new Map(prev);
        for (const id of diff.newTickets) next.set(id, until);
        for (const id of diff.addonLines) next.set(id, until);
        return next;
      });

      const addonOrders = new Set<string>();
      for (const o of orders) {
        if (o.lines.some((l) => diff.addonLines.includes(l.id))) addonOrders.add(o.id);
      }
      const parts = [
        ...diff.newTickets.map((id) => `New ticket ${label(id)}`),
        ...[...addonOrders].map((id) => `Add-on for ${label(id)}`),
      ];
      setAnnouncement(parts.join(". "));
      ring(diff.newTickets.length > 0 ? "ticket" : "addon");
    },
    [ring],
  );

  const toggleMute = useCallback(() => {
    const next = !mutedRef.current;
    mutedRef.current = next;
    setMuted(next);
    writeMuted(next);
  }, []);

  /** From a button tap: unlock audio and play a sample so the kitchen hears it works. */
  const testSound = useCallback(async () => {
    const chime = chimeRef.current;
    if (!chime) return;
    const ok = await chime.unlock();
    setSoundReady(ok);
    if (ok) chime.play("ticket");
  }, []);

  const isFlashing = useCallback((id: string) => flash.has(id), [flash]);

  return { muted, toggleMute, supported, soundReady, testSound, process, isFlashing, announcement };
}
