/**
 * Late kitchen tickets (service-speed.md § 4): a card is **due** once a send has been in the
 * kitchen longer than the slowest normal time of its cooked lines not ready yet, and **late**
 * 5 minutes after that. Lines with cooking time off (or no normal time) never make a card due /
 * late. Pure, so the board just re-renders it on a 30 s tick.
 */
import type { OrderLine } from "./types";

export const LATE_GRACE_MIN = 5;

export type TicketTiming = {
  /** Minutes since the oldest send that still has a line not ready; null when nothing waits. */
  ageMin: number | null;
  state: "ok" | "due" | "late";
  /** Minutes past the normal time (due / late); 0 when ok. */
  overMin: number;
};

const WAITING = new Set(["pending", "preparing"]);

/** "12 min", "1 h 5 min". */
export function kitchenAgeText(min: number): string {
  if (min < 60) return `${min} min`;
  return `${Math.floor(min / 60)} h ${min % 60} min`;
}

export function ticketTiming(lines: readonly OrderLine[], now: number): TicketTiming {
  // Lines already in the kitchen and not ready yet, grouped by their send.
  const sends = new Map<string, OrderLine[]>();
  for (const line of lines) {
    if (!line.sent_at || !WAITING.has(line.status)) continue;
    const list = sends.get(line.sent_at) ?? [];
    list.push(line);
    sends.set(line.sent_at, list);
  }
  if (sends.size === 0) return { ageMin: null, state: "ok", overMin: 0 };

  let oldest = Infinity;
  let overMs = -Infinity;
  for (const [sentAt, group] of sends) {
    const sent = Date.parse(sentAt);
    if (!Number.isFinite(sent)) continue;
    oldest = Math.min(oldest, sent);
    const normals = group.map((l) => l.normal_minutes).filter((n): n is number => typeof n === "number" && n > 0);
    if (normals.length === 0) continue;
    const dueAt = sent + Math.max(...normals) * 60_000;
    overMs = Math.max(overMs, now - dueAt);
  }
  const ageMin = Number.isFinite(oldest) ? Math.max(0, Math.floor((now - oldest) / 60_000)) : null;
  if (overMs <= 0 || !Number.isFinite(overMs)) return { ageMin, state: "ok", overMin: 0 };
  const overMin = Math.floor(overMs / 60_000);
  return { ageMin, state: overMs > LATE_GRACE_MIN * 60_000 ? "late" : "due", overMin };
}
