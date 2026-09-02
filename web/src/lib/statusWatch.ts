/** Diff statuses; return ids newly waiting for pickup (SENT/READY). */
export function newlyPickupIds(
  prev: Record<string, string>,
  next: { id: string; status: string }[],
): { nextMap: Record<string, string>; pickupIds: string[] } {
  const nextMap: Record<string, string> = {};
  const pickupIds: string[] = [];
  const hadPrev = Object.keys(prev).length > 0;
  const waiting = (s: string) => s === "SENT" || s === "READY";

  for (const o of next) {
    nextMap[o.id] = o.status;
    if (!hadPrev) continue;
    if (waiting(o.status) && !waiting(prev[o.id] ?? "")) {
      pickupIds.push(o.id);
    }
  }

  return { nextMap, pickupIds };
}
