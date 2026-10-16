/**
 * Kitchen line flow for the KDS UI (mirrors backend `orders.services.set_line_status`).
 * Kitchen staff only ever move a line forward; owner/manager may recall one step
 * (never back to `pending`, which would re-fire the KOT). See docs/v2/types/kds.md.
 */

export const KDS_FLOW = ["pending", "preparing", "ready", "served"] as const;

/** Next status for the bump button, or null when the kitchen has nothing to do. */
export function nextKdsStatus(status: string): string | null {
  // `pending` = added on the POS but not fired yet: no KOT printed, so no bump.
  if (status === "preparing") return "ready";
  if (status === "ready") return "served";
  return null;
}

/** One step back (owner/manager recall), or null when a recall isn't allowed. */
export function recallKdsStatus(status: string): string | null {
  if (status === "served") return "ready";
  if (status === "ready") return "preparing";
  return null;
}

export function bumpLabel(status: string): string {
  if (status === "preparing") return "Mark ready";
  if (status === "ready") return "Mark served";
  return status;
}

export function kdsStatusLabel(status: string): string {
  if (status === "pending") return "not fired";
  return status.replace(/_/g, " ");
}
