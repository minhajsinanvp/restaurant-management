"use client";

import { kitchenAgeText, ticketTiming } from "@/lib/kds/timing";
import type { Order, OrderLine } from "@/lib/kds/types";
import { lineModifierNames } from "@/lib/lineModifiers";
import { shownToken } from "@/lib/pos/tokens";
import { kdsStatusLabel, nextKdsStatus, recallKdsStatus } from "@/lib/ui/kdsFlow";

/**
 * One kitchen ticket card. Lines only offer forward bumps; managers also get Recall.
 * Modifiers sit under the dish, one per row, big enough to read across the kitchen; the
 * kitchen note (kitchen-notes.md) follows in its own italic callout with a note icon, so it
 * never reads as another modifier.
 */
export function KdsTicket({
  order,
  lines,
  isNew,
  isAddon,
  busyLine,
  disabled,
  canRecall,
  bumpLabel,
  onBump,
  onRecall,
  now = Date.now(),
}: {
  order: Order;
  lines: OrderLine[];
  isNew: boolean;
  isAddon: (line: OrderLine) => boolean;
  busyLine: string | null;
  disabled: boolean;
  canRecall: boolean;
  bumpLabel: (status: string) => string;
  onBump: (line: OrderLine) => void;
  onRecall: (line: OrderLine) => void;
  /** The board's clock (ticks every 30 s) for the age and the due / late colour. */
  now?: number;
}) {
  const headingId = `kds-ticket-${order.id}`;
  // service-speed.md § 4: amber once past the dish's normal time, red 5 min after.
  const timing = ticketTiming(lines, now);
  // Takeaway token (takeaway-tokens.md § Kitchen): the number is the card title, order number second.
  const token = shownToken(order);
  return (
    <article
      className={`ticket${isNew ? " is-new" : ""}${timing.state !== "ok" ? ` is-${timing.state}` : ""}`}
      aria-labelledby={headingId}
    >
      {token !== null ? (
        <div className="ticket-head ticket-head--token">
          <h2 className="token" id={headingId}>
            <span className="token-label">Token</span> <span className="token-num">{token}</span>
          </h2>
          <div className="ticket-head__meta">
            <span className="num-secondary">{order.number}</span>
            <span className="table">{order.table_label || "Takeaway"}</span>
          </div>
        </div>
      ) : (
        <div className="ticket-head">
          <h2 className="num" id={headingId}>
            {order.number}
          </h2>
          <span className="table">{order.table_label || "—"}</span>
        </div>
      )}
      <div className="ticket-sub">
        {isNew ? <span className="kds-badge is-new">New</span> : null}
        {timing.state === "late" ? (
          <span className="kds-badge is-late">Late {timing.overMin} min</span>
        ) : timing.state === "due" ? (
          <span className="kds-badge is-due">Due</span>
        ) : null}
        {/* A pay-first bill can close before the food is ready; keep the ticket. */}
        <span className="muted">{order.status === "billed" ? "paid" : order.status.replace("_", " ")}</span>
        {timing.ageMin !== null ? (
          <span className={`kds-age is-${timing.state}`} title="Time in the kitchen">
            {kitchenAgeText(timing.ageMin)}
          </span>
        ) : null}
      </div>
      {lines.map((line) => {
        const nxt = nextKdsStatus(line.status);
        const back = canRecall && line.status === "ready" ? recallKdsStatus(line.status) : null;
        const addon = isAddon(line);
        const busy = busyLine === line.id;
        const mods = lineModifierNames(line.modifiers);
        const withMods = `${line.name_snapshot}${mods.length ? ` (${mods.join(", ")})` : ""}`;
        return (
          <div
            key={line.id}
            className={`line${addon ? " is-addon" : ""}${line.status === "pending" ? " is-pending" : ""}`}
          >
            <div className="line-row">
              <span className="qty">
                {addon ? <span className="kds-badge is-addon">Add-on</span> : null}
                {Number(line.quantity)}× {line.name_snapshot}
              </span>
              <span className={`line-status is-${line.status}`}>{kdsStatusLabel(line.status)}</span>
            </div>
            {mods.length ? (
              <ul className="mods" aria-label={`Modifiers for ${line.name_snapshot}`}>
                {mods.map((m, i) => (
                  <li key={`${m}-${i}`}>+ {m}</li>
                ))}
              </ul>
            ) : null}
            {line.kitchen_note?.trim() ? (
              <div className="note">
                <svg
                  className="note-mark"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                  focusable="false"
                >
                  <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                  <line x1="8" y1="9" x2="16" y2="9" />
                  <line x1="8" y1="13" x2="13" y2="13" />
                </svg>
                <span>
                  <span className="sr-only">Kitchen note: </span>
                  {line.kitchen_note.trim()}
                </span>
              </div>
            ) : null}
            {nxt || back ? (
              <div className="line-actions">
                {back ? (
                  <button
                    type="button"
                    className="bump bump-recall"
                    disabled={busy || disabled}
                    onClick={() => onRecall(line)}
                    aria-label={`Recall ${withMods} to preparing`}
                  >
                    Recall
                  </button>
                ) : null}
                {nxt ? (
                  <button
                    type="button"
                    className={`bump ${line.status === "ready" ? "bump-ready" : "bump-prep"}`}
                    disabled={busy || disabled}
                    onClick={() => onBump(line)}
                    aria-label={`${bumpLabel(line.status)}: ${Number(line.quantity)}× ${withMods}`}
                  >
                    {busy ? "Saving…" : bumpLabel(line.status)}
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
        );
      })}
    </article>
  );
}
